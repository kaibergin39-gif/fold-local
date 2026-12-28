"""Exercise the synthesis loop and its validation using only in-memory evidence."""

import asyncio
import json
import unittest
from unittest.mock import patch

from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import FunctionModel

from assistant.passages import select_excerpt
from assistant.research_report import select_passages, write_report
from assistant.research_sources import Evidence


TOPIC = "How do weekday and weekend ferry services compare?"
SOURCES = [
    Evidence(url="https://guide.example/hours", title="Travel guide", text="Weekend ferries start at 9."),
    Evidence(url="https://city.example/ferry", title="Timetable", text="Weekday ferries start at 7.", read=True),
]


def claim(text, *ids):
    return {"text": text, "ids": list(ids)}


def draft():
    return {
        "answer": claim("Weekday ferries start earlier.", 2),
        "findings": [claim("Weekday service starts at 7.", 2), claim("Weekend ferries start at 9.", 1)],
        "comparison": claim("Weekend ferries start later than weekday ferries.", 1, 2),
        "gap": claim("What about holiday hours?", 2),
    }


class PassageTests(unittest.TestCase):
    def test_long_article_retains_lead_and_late_named_phrase(self):
        lead = "The biography introduces its subject."
        early = "".join(f"In chapter {i}, a note describes the machine in detail. " for i in range(1600))
        target = "In Note G, the final paragraph describes a calculation with Bernoulli numbers."
        text = lead + "\n\n" + early + target + "\n" + early[:15000]
        self.assertGreater(len(text), 90000)
        question = "Given the biography and the machine, please tell me what was included in Note G?"
        excerpt = select_excerpt(question, text, 8000, keep_lead=True)
        self.assertTrue(excerpt.startswith(lead))
        self.assertIn(target, excerpt)
        self.assertLessEqual(len(json.dumps(excerpt, ensure_ascii=False).encode()) - 2, 8000)

    def test_summary_samples_more_than_the_first_section(self):
        text = "".join(f"Section {i} examines a different aspect of the subject. " for i in range(150))
        excerpt = select_excerpt("Please summarize this article in detail.", text, 1400)
        self.assertIn("Section 0 ", excerpt)
        self.assertIn("Section 149 ", excerpt)
        self.assertIn(" … ", excerpt)

    def test_non_english_queries_and_escaped_json_are_bounded(self):
        target = "鉄道の運行時間は午後九時までです。"
        filler = "".join(f'調査データ情報。区間「{i}」"見出し"。' for i in range(1000))
        selected = select_excerpt("鉄道の運行時間は？", filler + target + filler, 1750, keep_lead=True)
        self.assertIn(target, selected)
        self.assertLessEqual(len(json.dumps(selected, ensure_ascii=False).encode()) - 2, 1750)
        self.assertEqual(select_excerpt("unrelated", "One short passage.", 200), "One short passage.")
        self.assertEqual(select_excerpt("", "Anything", 0), "")

    def test_short_sources_leave_room_for_the_entire_article(self):
        source = Evidence(url="https://guide.example/hours", title="Timetable", read=True,
                          text="".join(f"Ferry {i} serves the island. " for i in range(225)))
        selected = select_passages(TOPIC, [source, SOURCES[0]])
        self.assertGreater(len(selected[1]["excerpt"]), 6000)
        self.assertEqual(selected[1]["excerpt"], source.text.strip())
        self.assertEqual(selected[2]["excerpt"], SOURCES[0].text)


class ReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(override_allow_model_requests(False))
        self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected worker")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.calls = []

    async def report(self, *outputs, sources=SOURCES):
        async def untrusted_action():
            raise AssertionError("The synthesizer must never invoke ordinary tools")

        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            self.assertFalse(info.allow_text_output)
            self.assertEqual(len(info.output_tools), 1)
            self.assertIn("untrusted data", info.instructions)
            self.assertIn("submit_report", info.instructions)
            self.assertEqual(info.model_settings["extra_body"]["reasoning_effort"], "none")
            self.calls.append(messages)
            self.assertLessEqual(len(self.calls), 2)
            payload = outputs[min(len(self.calls), len(outputs)) - 1]
            if isinstance(payload, BaseException):
                raise payload
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

        agent = Agent(FunctionModel(respond), tools=[untrusted_action])
        return await write_report(agent, TOPIC, sources)

    async def test_report_preserves_source_numbering_and_marks_snippets(self):
        answer = await self.report(draft())
        self.assertEqual(len(self.calls), 1)
        prompt = json.loads(self.calls[0][0].parts[0].content)
        self.assertEqual(prompt["question"], TOPIC)
        self.assertEqual([s["id"] for s in prompt["evidence"]], [2, 1])
        self.assertEqual([s["kind"] for s in prompt["evidence"]], ["page excerpt", "search snippet"])
        self.assertIn("Weekday service starts at 7. [2]", answer)
        self.assertIn("Weekend ferries start later than weekday ferries. [1] [2]", answer)
        self.assertIn("What about holiday hours? [2]", answer)
        self.assertIn("search snippets", answer)
        self.assertNotIn("https:", answer)
        self.assertNotIn("## Sources", answer)

    async def test_compact_output_is_checked_like_explicit_claims(self):
        simple = {
            "answer": "Weekday ferries start earlier. [2]",
            "findings": ["Weekday service starts at 7 [2].", "Weekend ferries start at 9. [1]"],
            "comparison": "Weekend ferries start later than weekday ferries. [1][2]",
            "gap": "What about holiday hours? [2]",
        }
        rendered = await self.report(simple)
        self.assertIn("Weekday service starts at 7. [2]", rendered)
        self.assertIn("later than weekday ferries. [1] [2]", rendered)
        for field, value in (("answer", "Weekend ferries start at 9. [2]"),
                             ("answer", "Weekend ferries start at 9. [6]"),
                             ("answer", "Weekend ferries start at 9."),
                             ("comparison", "Weekend ferries start later than weekday ferries. [1]")):
            with self.subTest(field=field, value=value):
                self.calls.clear()
                corrected = await self.report({**simple, field: value}, simple)
                self.assertEqual(len(self.calls), 2)
                self.assertEqual(rendered, corrected)

    async def test_invalid_claims_get_one_correction_before_an_extractive_fallback(self):
        invalid = dict(draft(), answer=claim("Ferries start at 11.", 1))
        answer = await self.report(invalid, draft())
        self.assertEqual(len(self.calls), 2)
        self.assertIn("Weekday service starts at 7. [2]", answer)
        self.assertNotIn("11", answer)

    async def test_two_sentences_retain_their_own_source_ids(self):
        correct = dict(draft(), answer="Weekday ferries start at 7. [2] Weekend ferries start at 9. [1]")
        swapped = dict(draft(), answer="Weekday ferries start at 7. [1] Weekend ferries start at 9. [2]")
        result = await self.report(swapped, correct)
        self.assertEqual(len(self.calls), 2)
        self.assertIn(correct["answer"], result)
        self.assertNotIn(swapped["answer"], result)

    async def test_isolated_unsupported_finding_is_omitted_without_a_full_rewrite(self):
        data = draft()
        data["findings"].insert(1, claim("A direct ferry arrives at 11.", 1))
        answer = await self.report(data)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("11", answer)
        self.assertIn("omitted", answer)
        self.assertIn("Weekday service starts at 7. [2]", answer)
        self.assertIn("Weekend ferries start at 9. [1]", answer)

    async def test_rejects_an_unsupported_sentence_after_a_valid_one(self):
        payload = dict(draft(), answer=claim("Ferries start at 7. Airport taxis are free for residents.", 2))
        answer = await self.report(payload, draft())
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("Airport", answer)
        self.assertIn("Weekday ferries start earlier.", answer)

    async def test_no_repetition_across_answer_and_findings(self):
        payload = draft()
        payload["findings"].extend([payload["answer"], claim("Weekend ferries start at 9", 1)])
        answer = await self.report(payload)
        self.assertEqual(answer.count("Weekday ferries start earlier"), 1)
        self.assertEqual(answer.count("Weekend ferries start at 9"), 1)
        self.assertIn("How the sources compare", answer)

    async def test_invented_or_missing_references_and_vague_comparisons_fail_closed(self):
        for field, value in (
            ("answer", claim("Weekday ferries.", 3)),
            ("answer", claim("Weekday ferries.", 0)),
            ("answer", claim("Weekday ferries.", True)),
            ("findings", [claim("Weekend ferries.")]),
            ("findings", [claim("Airport gates close.", 2)]),
            ("findings", [claim("Weekend holiday hours.", 1, 2)]),
            ("comparison", claim("Weekend ferries.", 1, 1)),
            ("comparison", claim("Both sources agree.", 1, 2)),
            ("comparison", None),
        ):
            with self.subTest(field=field, value=value):
                self.calls.clear()
                answer = await self.report({**draft(), field: value})
                self.assertEqual(len(self.calls), 2)
                self.assertIn("Evidence digest", answer)
                self.assertIn("Weekday ferries start at 7. [2]", answer)
                self.assertNotIn("[3]", answer)
                self.assertNotIn("Airport gates", answer)

    async def test_markup_links_and_inline_citations_are_not_trusted(self):
        payload = draft()
        payload["answer"] = claim("Weekday ferries [44] [evil](https://bad.example/)\n## Extra <b>text</b>.", 2)
        answer = await self.report(payload)
        for marker in ("[44]", "bad.example", "## Extra", "<b>", "[evil]"):
            self.assertNotIn(marker, answer)
        self.assertIn("[2]", answer)

    async def test_one_source_never_implies_multiple_sites(self):
        report = {"answer": claim("Weekend ferries start at 9.", 1),
                  "findings": [claim("Weekend service starts at 9.", 1)],
                  "gap": claim("When do weekday ferries start?", 1)}
        answer = await self.report(report, sources=SOURCES[:1])
        self.assertIn("one website", answer)
        self.assertIn("search snippets", answer)
        self.assertNotIn("sources compare", answer)

    async def test_package_names_survive_as_inert_inline_code(self):
        source = Evidence(url="https://tools.example/docs", title="Libraries", read=True,
                          text="Packages include mlx.nn and mlx.optimizers.")
        payload = {"answer": claim("Packages include mlx.nn and mlx.optimizers.", 1),
                   "findings": [claim("Packages include mlx.nn.", 1)],
                   "gap": claim("Which packages are missing?", 1)}
        result = await self.report(payload, sources=[source])
        self.assertIn("Packages include `mlx.nn` and `mlx.optimizers`. [1]", result)

    async def test_factual_signs_survive_markdown_cleaning(self):
        source = Evidence(url="https://city.example/ferry", title="Capacity", read=True,
                          text="Ferry capacity changed by -10% while ridership rose by < 5%.")
        payload = {"answer": claim("-10% was the ferry capacity change.", 1),
                   "findings": [claim("Ferry ridership rose by < 5%.", 1)],
                   "gap": claim("What does that mean for fares?", 1)}
        answer = await self.report(payload, sources=[source])
        self.assertIn("-10% was the ferry capacity change.", answer)
        self.assertIn(r"\< 5%.", answer)

    async def test_context_prioritizes_read_pages_and_relevant_passages(self):
        sources = [Evidence(url=f"https://guide.example/{i}", title="Generic", text="Extras " * 100)
                   for i in range(12)]
        sources.extend([
            Evidence(url="https://city.example/timetable", title="Schedule", read=True,
                     text="Other details. " * 480 + "Weekend ferry services changed in July."),
            Evidence(url="https://second.example/a", title="Timetable", text="Ferry service hours."),
        ])
        await self.report({}, sources=sources)
        prompt = self.calls[0][0].parts[0].content
        cards = json.loads(prompt)["evidence"]
        self.assertLessEqual(len(cards), 10)
        self.assertLess(len(prompt.encode()), 22_000)
        self.assertEqual(cards[0]["id"], 13)
        self.assertIn("changed in July", cards[0]["excerpt"])
        self.assertIn(14, [card["id"] for card in cards])

    async def test_model_failure_returns_safe_excerpts_without_forwarding_error_details(self):
        source = Evidence(url="https://example.org/", title="Report",
                          text="Ferry prices. [70] <img src=x> https://bad.example/ **bold**")
        answer = await self.report(ModelHTTPError(500, "local", body="PRIVATE"), sources=[source])
        self.assertIn("Evidence digest", answer)
        self.assertIn("Ferry prices.", answer)
        self.assertIn("[1]", answer)
        for marker in ("PRIVATE", "bad.example", "[70]", "<img", "**bold**"):
            self.assertNotIn(marker, answer)

    async def test_multibyte_text_cannot_overrun_the_local_context(self):
        sources = [Evidence(url=f"https://example.org/{i}", title="資料" * 100,
                            text="渡輪" * 3900, read=True) for i in range(10)]
        await self.report({}, sources=sources)
        prompt = self.calls[0][0].parts[0].content
        self.assertLess(len(prompt.encode()), 22_000)
        self.assertTrue(all(c["excerpt"] for c in json.loads(prompt)["evidence"]))

    async def test_cancellation_propagates(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.report(asyncio.CancelledError())


class ComparisonDigestTests(unittest.TestCase):
    def test_digest_preserves_subjects_sources_and_limitations(self):
        from assistant.research_report import _digest
        cards = select_passages(TOPIC, SOURCES)
        result = _digest(TOPIC, cards, [("Weekday", ""), ("Weekend", "")])
        self.assertIn("### How the sources compare", result)
        self.assertIn("| Weekday | Weekday ferries start at 7. [2] | Page excerpt |", result)
        self.assertIn("| Weekend | Weekend ferries start at 9. [1] | Search snippet |", result)
        self.assertIn("### What remains uncertain", result)
        self.assertIn("Only search snippets were available for [1]", result)
        self.assertNotIn("start later", result)
        missing = _digest(TOPIC, {2:cards[2]}, [("Weekday", ""), ("Weekend", "")])
        self.assertIn("No directly attributable passage was found for Weekend", missing)
        self.assertNotIn("[1]", missing)


class SynthesisBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_real_correction_can_extend_the_writing_deadline(self):
        requests, extensions = [], []
        correcting = asyncio.Event()

        async def respond(messages, info):
            self.assertEqual(correcting.is_set(), bool(requests))
            requests.append(messages)
            content = draft()
            if len(requests) == 1:
                content["answer"] = claim("Weekday ferries start at 4.", 2)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, content)])

        reschedule = asyncio.Timeout.reschedule

        def watch(timer, when):
            if timer.when() is not None and when is not None and when > timer.when():
                extensions.append(when - timer.when())
            reschedule(timer, when)

        with (override_allow_model_requests(False),
              patch("assistant.research_report.SYNTHESIS_SECONDS", 5),
              patch("assistant.research_report.MAX_EXTENSION_SECONDS", 2),
              patch.object(asyncio.Timeout, "reschedule", watch)):
            text = await write_report(Agent(FunctionModel(respond)), TOPIC, SOURCES, correcting=correcting)
        self.assertIn("Weekday ferries start earlier.", text)
        self.assertEqual(len(requests), 2)
        self.assertEqual(extensions, [2])

    async def test_timeout_keeps_a_cited_comparison_and_ends_the_model_call(self):
        import asyncio
        from contextlib import nullcontext
        from unittest.mock import patch
        stopped = asyncio.Event()

        class SlowModel:
            def override(self, **kw):
                return nullcontext()

            async def run(self, *args, **kw):
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        with patch("assistant.research_report.SYNTHESIS_SECONDS", .02):
            answer = await write_report(SlowModel(), TOPIC, SOURCES, targets=[("Weekday", ""), ("Weekend", "")])
        self.assertTrue(stopped.is_set())
        self.assertIn("too long", answer)
        self.assertIn("Weekday ferries start at 7. [2]", answer)
        self.assertIn("Weekend ferries start at 9. [1]", answer)
        self.assertIn("What remains uncertain", answer)
