"""Offline checks for long-form reports, including cancellation in the middle of a pass."""

import asyncio
import json
from contextlib import aclosing
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import anyio
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import FunctionModel

from assistant.research import research
from assistant.research_deep import (Conclusion, Outline, Section, _checked, _compares_sources,
                                     _comparison_evidence, _evidence, _headings, _passages, _size, writing_pool)
from assistant.research_report import select_passages
from assistant.research_sources import Evidence, ResearchRequest
from assistant.web_lookup import WebSource


TOPIC = "Compare Ferries and Trains for commuters."
TARGETS = [("Ferries", ""), ("Trains", "")]
FERRY = WebSource(title="Ferries", url="https://harbor.example/",
                  text="Ferries sail from the central harbor every morning. "
                       "Ferries provide bicycle storage on the lower deck. "
                       "Ferries run hourly across the bay at weekends. "
                       "Ferries carry up to 40 passengers per trip. "
                       "Ferries do not accept advance reservations. "
                       "Ferries stop operating during winter storms.")
RAIL = WebSource(title="Trains", url="https://track.example/",
                 text="Trains leave from the downtown station at noon. "
                      "Trains offer a quiet carriage for commuters. "
                      "Trains run daily between the city and suburbs. "
                      "Trains provide reserved seating for families. "
                      "Trains sell tickets at the platform entrance. "
                      "Trains use the underground tunnel during storms.")
CARDS = select_passages(TOPIC, [Evidence(**s.model_dump(), read=True) for s in (FERRY, RAIL)])
PLAN = {"summary": "Ferries run hourly at weekends but trains run daily. [1][2]",
        "sections": ["Harbor departures", "Bicycle storage", "Reserved seating", "Winter storms"]}
BODY = [
    "Ferries sail from the central harbor every morning. [1]",
    "Ferries provide bicycle storage on the lower deck. [1]",
    "Trains provide reserved seating for families. [2]",
    "Trains use the underground tunnel during storms. [2]",
]
END = {"comparison": "Ferries do not accept advance reservations. [1] Trains provide reserved seating. [2]",
       "question": "What are the ticket prices for commuters? [1][2]"}


class DeepEvidenceTests(TestCase):
    def test_comparison_keeps_the_most_relevant_page_per_site_and_its_original_id(self):
        pages = {
            1: {"site": "rail.example", "excerpt": "A long overview of several different ticket types."},
            3: {"site": "rail.example", "excerpt": "Winter timetables for the regional trains."},
            4: {"site": "harbor.example", "excerpt": "Winter ferry timetables."},
            6: {"site": "rail.example", "excerpt": "Ticket refunds and exchanges."},
        }
        selected = _comparison_evidence("Winter timetables", pages, [])
        self.assertEqual(selected, {3: pages[3], 4: pages[4]})
        self.assertEqual(_comparison_evidence(TOPIC, pages, TARGETS), pages)
        del pages[4]
        self.assertEqual(_comparison_evidence("Winter timetables", pages, []), pages)

    def test_comparisons_use_different_sites_when_available(self):
        pages = {1: {"site": "rail.example"}, 2: {"site": "rail.example"}}
        self.assertTrue(_compares_sources("Two pages from the same operator. [1] [2]", pages))
        pages[3] = {"site": "harbor.example"}
        self.assertFalse(_compares_sources("Only the rail operator. [1] [2]", pages))
        self.assertTrue(_compares_sources("Both operators. [1] [3]", pages))
        self.assertFalse(_compares_sources("Invented reference. [1] [9]", pages))

    def test_structured_sources_are_required_on_every_field(self):
        paragraph = {"text": "Trains offer a quiet carriage for commuters.", "ids": [2]}
        valid = Section(paragraphs=[paragraph])
        self.assertEqual(_checked(valid.paragraphs, CARDS, []), [paragraph["text"] + " [2]"])
        for item in ({"text": BODY[0]}, {"text": BODY[1], "ids": []}, {"text": BODY[1], "ids": [True]},
                     {"text": "Trains run daily.", "ids": ["2"]}, "Ferries run hourly."):
            with self.subTest(item=item), self.assertRaises(ValidationError):
                Section(paragraphs=[item])
            with self.assertRaises(ValidationError):
                Outline(sections=PLAN["sections"], summary=item)
            with self.assertRaises(ValidationError):
                Conclusion(comparison=paragraph, question=item)

    def test_selected_sentences_stay_inside_the_original_card_and_byte_budget(self):
        cards = {i: {**card, "excerpt": card["excerpt"] + " " + " ".join(
            f"Ferries serve terminal {n} near the local library." for n in range(75))}
            for i, card in CARDS.items()}
        selected, used = _evidence(TOPIC, cards, _passages(cards), TARGETS, "Bicycle storage")
        self.assertIn("bicycle storage", selected[1]["excerpt"])
        self.assertLessEqual(_size(list(selected.values())), 3800)
        self.assertTrue(used)
        for i, card in selected.items():
            for passage in card["excerpt"].split(" … "):
                self.assertIn(passage, cards[i]["excerpt"])

    def test_fresh_evidence_and_global_ids(self):
        long = " ".join(f"Ferries serve terminal {i} near the local library." for i in range(180))
        cards = {6: {**CARDS[1], "id": 6, "excerpt": long}}
        rows = _passages(cards)
        _, first = _evidence(TOPIC, cards, rows, [])
        selected, second = _evidence(TOPIC, cards, rows, [], seen=first)
        self.assertEqual(list(selected), [6])
        self.assertTrue(first - second)
        self.assertTrue(second - first)
        self.assertFalse(_checked(["Ferries serve terminal 10. [1]"], selected, []))

    def test_each_segment_is_checked_against_its_own_number_and_negations(self):
        self.assertEqual(_checked([BODY[0], "Ferries accept advance reservations. [1]",
                                   "Ferries carry 41 passengers. [1]",
                                   "Ferries carry 40 passengers. [2] Trains run daily. [1]",
                                   "Ferries carry 40 passengers. [1] Uncited addition.",
                                   "Trains run daily. [0]", "Trains run daily. [999999]",
                                   BODY[0], BODY[1]], CARDS, []), BODY[:2])
        self.assertEqual(_checked(["Ferries run hourly. [1]"], CARDS, [("Ferries", "hourly")]), [])

    def test_headings_cannot_inject_links_or_change_report_structure(self):
        titles = ["Executive summary", "Sources", "Platform [91]", "Trains www.example.org",
                  "Ferries https://bad.example", "Trains\n### Heading", "Ferries 2190",
                  "Reserved seating", "reserved seating", "Winter storms", "Bicycle storage"]
        self.assertEqual(_headings(titles, CARDS), ["Reserved seating", "Winter storms", "Bicycle storage"])

    def test_joint_citations_do_not_license_a_number_for_the_wrong_subject(self):
        swapped = ["Trains run hourly across the bay at weekends. [1]",
                   "Ferries carry up to 40 passengers per trip. Trains also carry up to 40 passengers. [1][2]"]
        self.assertEqual(_checked(swapped, CARDS, [], targets=TARGETS), [])
        self.assertEqual(_checked(["Ferries are free. How far do they go? [1]"], CARDS, [], gap=True), [])

    def test_isolate_supported_sentences_without_borrowing_ids(self):
        line = "Ferries sail from the central harbor every morning. Ferries carry up to 999 people per trip."
        self.assertEqual(_checked([line + " [1]"], CARDS, [], targets=TARGETS), [BODY[0]])
        self.assertEqual(_checked([line + " [2]"], CARDS, [], targets=TARGETS), [])
        self.assertEqual(_checked([line + " [1][9]"], CARDS, [], targets=TARGETS), [])
        denied = "Ferries accept advance reservations. They sail from the central harbor every morning. [1]"
        self.assertEqual(_checked([denied], CARDS, [], targets=TARGETS), [])

    def test_coverage_excludes_snippets_and_unrelated_pages_when_full_pages_exist(self):
        cards = {**CARDS, 2: {**CARDS[2], "kind": "search snippet"},
                 3: {**CARDS[1], "title": "Art", "excerpt": "Paintings of forests and mountains are on sale."}}
        self.assertEqual(list(writing_pool(TOPIC, cards, TARGETS)), [1])

    def test_passing_mentions_do_not_crowd_out_the_other_subject(self):
        cards = {i: {**CARDS[1], "id": i, "site": f"bay{i}.example",
                     "excerpt": f"Ferries serve dock {i} and are a direct alternative to Trains for commuters. "
                                + FERRY.text} for i in range(1, 7)}
        cards[7] = {**CARDS[2], "id": 7}
        selected, _ = _evidence(TOPIC, cards, _passages(cards), TARGETS)
        self.assertIn(7, selected)
        self.assertIn("Trains", selected[7]["excerpt"])
        self.assertTrue(any("Ferries" in c["excerpt"] for c in selected.values()))

    def test_mechanism_keeps_steps_that_do_not_repeat_the_topic(self):
        steps = ("Mechanical clocks work by releasing stored energy. "
                 "A spring slowly unwinds through a train of gears. "
                 "An escapement releases the teeth at regular intervals. "
                 "The hands move as the wheels turn.")
        competing = " ".join(f"Mechanical clocks can be purchased for a collection in shop {n}."
                             for n in range(90))
        cards = {1: {**CARDS[1], "title": "Clock history", "excerpt": competing + " " + steps}}
        selected, _ = _evidence("How do mechanical clocks work?", cards, _passages(cards), [],
                                "Mechanism and operation")
        self.assertIn(steps, selected[1]["excerpt"])


class DeepResearchTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(override_allow_model_requests(False))
        self.enterContext(patch("assistant.research_sources._pace_search"))
        self.lookups = self.enterContext(patch("assistant.research_sources.run_lookup"))
        self.lookups.side_effect = lambda request: [FERRY if request.value in ("Ferries", FERRY.url) else RAIL]
        self.job = ResearchRequest(topic=TOPIC, mode="deep", searches=2, pages=2, approved=True)
        self.calls = []
        self.overrides = {}

        async def untrusted_action():
            raise AssertionError("web content must never trigger tools")

        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            self.assertFalse(info.allow_text_output)
            self.assertEqual(len(info.output_tools), 1)
            self.assertIn("untrusted data", info.instructions)
            self.assertNotIn("CHAT SECRET", info.instructions)
            self.assertEqual(len(messages), 1)
            data = json.loads(messages[0].parts[0].content)
            self.assertNotIn("history", data)
            self.assertIn("evidence", data)
            name = info.output_tools[0].name
            self.calls.append((name, data))
            if len(self.calls) in self.overrides:
                output = self.overrides[len(self.calls)]
                if callable(output):
                    output = await output()
                if isinstance(output, BaseException):
                    raise output
            elif name == "write_outline":
                output = PLAN
            elif name == "write_section":
                output = {"paragraphs": [BODY[PLAN["sections"].index(data["heading"])]]}
            else:
                self.assertEqual(name, "write_conclusion")
                output = END
            # With no page reads, citation numbering follows the ranker.
            if data["evidence"][0]["site"] == "track.example":
                output = json.loads(json.dumps(output).replace("[1]", "[F]").replace("[2]", "[1]")
                                    .replace("[F]", "[2]"))
            return ModelResponse(parts=[ToolCallPart(name, output)])

        self.agent = Agent(FunctionModel(respond), instructions="CHAT SECRET", tools=[untrusted_action])

    async def collect(self):
        self.events = [json.loads(chunk) async for chunk in research(self.agent, self.job)]
        self.assertEqual(self.events[-1], {"done": True})
        return "".join(e.get("text", "") for e in self.events)

    async def test_complete_ordered_stream_freezes_sources_and_checks_each_section(self):
        result = await self.collect()
        self.assertTrue(result.startswith("### Executive summary"))
        self.assertIn("### How the sources compare", result)
        self.assertIn("### What remains uncertain", result)
        self.assertIn("Only a shorter report", result)
        self.assertEqual(len([e for e in self.events if "sources" in e]), 1)
        self.assertEqual(len([e for e in self.events if "text" in e]), 6)
        self.assertEqual(self.lookups.await_count, 4)
        self.assertEqual([s["url"] for e in self.events for s in e.get("sources", [])], [FERRY.url, RAIL.url])
        for i, line in enumerate(BODY):
            self.assertIn("### " + PLAN["sections"][i] + "\n\n" + line, result)
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(all(e["usage"] == {"searches": 2, "pages": 2} for e in self.events[
            next(i for i, e in enumerate(self.events) if "sources" in e):] if "usage" in e))

    async def test_bad_section_is_repaired_alone_without_spending_more_web_budget(self):
        self.overrides[3] = {"paragraphs": ["Ferries hold 500 passengers. [1]"]}
        result = await self.collect()
        self.assertEqual(len(self.calls), 7)
        self.assertEqual(self.calls[2], self.calls[3])
        self.assertNotIn("500", result)
        self.assertEqual(result.count(BODY[0]), 1)
        self.assertIn(BODY[1], result)
        self.assertEqual(self.lookups.await_count, 4)

    async def test_repeated_evidence_and_unhelpful_open_questions(self):
        repeat = TOPIC.rstrip(".") + "? [1][2]"
        self.overrides = {6: {**END, "question": repeat}, 7: {**END, "comparison": "Unsupported. [9]"}}
        result = await self.collect()
        self.assertNotIn(repeat, result)
        self.assertIn(END["question"].split("?")[0], result)
        self.assertIn("### How the sources compare", result)
        self.assertEqual(self.calls[2][1]["already_covered"], PLAN["sections"][:1])
        self.assertEqual(self.calls[-1][1]["sections"], PLAN["sections"])
        self.assertEqual(self.lookups.await_count, 4)

    async def test_failed_section_is_marked_and_other_sections_survive(self):
        self.overrides = {3: ModelHTTPError(500, "local", "private"), 4: {"paragraphs": ["Bogus. [9]"]}}
        result = await self.collect()
        self.assertIn(BODY[0], result)
        self.assertNotIn(BODY[1], result)
        self.assertIn(BODY[3], result)
        self.assertIn("### Research limits", result)
        self.assertNotIn("private", result)
        self.assertNotIn("Bogus", result)

    async def test_per_pass_deadline_and_cleanup(self):
        cancelled = asyncio.Event()

        async def stall():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.overrides = {2: stall}
        with patch("assistant.research_deep.PASS_SECONDS", .15), patch("assistant.research_deep.HEARTBEAT_SECONDS", .03):
            result = await self.collect()
        self.assertTrue(cancelled.is_set())
        self.assertIn({}, self.events)
        self.assertIn(BODY[0], result)
        self.assertIn(BODY[-1], result)
        self.assertNotIn("could not finish", result)

    async def test_disconnect_at_heartbeat_cancels_the_model_no_more_passes(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def stall():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.overrides = {3: stall}
        output = ""
        with patch("assistant.research_deep.HEARTBEAT_SECONDS", .02):
            async with aclosing(research(self.agent, self.job)) as events:
                async for part in events:
                    event = json.loads(part)
                    output += event.get("text", "")
                    if not event and started.is_set():
                        break
        self.assertTrue(stopped.is_set())
        self.assertIn(BODY[0], output)
        self.assertEqual(len(self.calls), 3)

    async def test_server_disconnect_waits_for_async_cleanup(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def stall():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(.02)
                stopped.set()

        # Test the device wrapper boundary. Pydantic AI separately cancels
        # its internal graph tasks when the outer agent.run() is cancelled.
        original = self.agent.run

        async def run(*args, **kwargs):
            if self.calls:
                await stall()
            return await original(*args, **kwargs)

        with patch.object(self.agent, "run", run):
            async with anyio.create_task_group() as group:
                group.start_soon(self.collect)
                await asyncio.wait_for(started.wait(), 2)
                group.cancel_scope.cancel()
        self.assertTrue(stopped.is_set())
        self.assertEqual(len(self.calls), 1)

    async def test_all_invalid_outputs_have_a_finite_budget_and_return_source_notes(self):
        self.overrides = {i: {} for i in range(1, 15)}
        result = await self.collect()
        self.assertIn("## Evidence digest", result)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.lookups.await_count, 4)

    async def test_snippets_only_limit_depth_and_are_disclosed(self):
        self.job = self.job.model_copy(update={"pages": 0})
        result = await self.collect()
        self.assertIn("### Research limits", result)
        self.assertIn("Only search snippets", result)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.lookups.await_count, 2)
