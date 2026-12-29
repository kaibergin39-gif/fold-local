"""Check web approval, evidence, local synthesis and follow-ups without external I/O."""

import json
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from assistant.agent import Chat, complete
from assistant.web_fetch import WebError
from assistant.web_lookup import MAX_PAGE_TEXT, WebRequest, WebSource


SEARCH = {"kind": "search", "value": "Café hours & directions"}
PAGE = {"kind": "page", "value": "https://example.org/hours?season=winter"}
HISTORY = [
    {"role": "user", "text": "Private earlier question."},
    {"role": "assistant", "text": "Private earlier answer."},
    {"role": "user", "text": "Compare these private notes with the published opening hours.",
     "file": {"name": "Private.txt", "text": "Private staff schedule."}},
]
USER = {"role": "user", "text": "Look up the opening hours."}
SOURCE = WebSource(url=PAGE["value"], title="Opening hours", text="Open daily at 9. The café opened in 1987.")


def call(name, **args):
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args))}


class WebAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(override_allow_model_requests(False))
        self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected worker")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.lookup = self.enterContext(patch("assistant.web_tools.run_lookup", return_value=[SOURCE]))

    async def packets(self, chat, respond):
        agent = Agent(FunctionModel(stream_function=respond), deps_type=str)
        return [json.loads(chunk) async for chunk in complete(agent, chat)]

    async def test_default_chat_only_has_a_proposal_tool_for_web(self):
        async def respond(messages, info):
            names = {t.name for t in info.function_tools}
            self.assertIn("prepare_web_lookup", names)
            self.assertTrue(names.isdisjoint({"search_web", "read_web_page"}))
            yield "Local answer."

        result = await self.packets(Chat(messages=HISTORY), respond)
        self.assertEqual(result, [{"text": "Local answer."}, {"done": True}])
        self.lookup.assert_not_called()

    async def test_suggested_query_or_url_requires_review_and_never_runs(self):
        for job in (SEARCH, PAGE):
            with self.subTest(kind=job["kind"]):
                async def respond(messages, info):
                    if len(messages) == 1:
                        yield call("prepare_web_lookup", value="https://127.0.0.1/")
                    elif len(messages) == 3:
                        yield call("prepare_web_lookup", value=job["value"])
                    else:
                        yield "Review this request before sending."

                result = await self.packets(Chat(messages=[USER]), respond)
                self.assertEqual([p["webProposal"] for p in result if "webProposal" in p], [job["value"]])
                self.assertEqual(result[-1], {"done": True})
                self.assertFalse(any("sources" in p for p in result))
                self.lookup.assert_not_called()

    def test_approval_is_a_typed_chat_only_field(self):
        for web in (
            True, {}, {"kind": "other", "value": "hours"}, {**SEARCH, "extra": "private text"},
            {"kind": "search", "value": " "}, {"kind": "search", "value": "x" * 301},
            {"kind": "search", "value": "two\nlines"}, {"kind": "search", "value": PAGE["value"]},
            {"kind": "page", "value": "http://example.org"}, {"kind": "page", "value": "https://localhost/"},
        ):
            with self.subTest(web=web), self.assertRaises(ValidationError):
                Chat(messages=[USER], web=web)
        with self.assertRaises(ValidationError):
            Chat(messages=[USER], mode="actions", web=SEARCH)
        self.lookup.assert_not_called()

    async def web_packets(self, chat, *replies):
        """Use the real non-streaming Pydantic AI run. Fail on any extra model round."""
        self.calls = []

        async def untrusted_action():
            raise AssertionError("Synthesis must disable tools registered on the agent")

        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            self.assertFalse(info.output_tools)
            self.assertTrue(info.allow_text_output)
            if chat.web and chat.web.browser == "static":
                self.lookup.assert_awaited_once_with(chat.web)
            self.assertLess(len(self.calls), len(replies))
            reply = replies[len(self.calls)]
            self.calls.append((messages, info))
            return reply if isinstance(reply, ModelResponse) else ModelResponse(parts=[TextPart(reply)])

        agent = Agent(FunctionModel(respond), deps_type=str, tools=[untrusted_action])
        return [json.loads(chunk) async for chunk in complete(agent, chat)]

    def evidence(self, call=0):
        messages, _ = self.calls[call]
        part = messages[-1].parts[0]
        self.assertIsInstance(part, UserPromptPart)
        return json.loads(part.content.split("\n", 1)[1].split("\n\nUser request\n", 1)[0])

    async def test_only_the_approved_input_reaches_the_worker_and_sources_precede_answer(self):
        for job in (SEARCH, PAGE):
            with self.subTest(kind=job["kind"]):
                self.lookup.reset_mock()
                chat = Chat(messages=HISTORY, web=job)
                packets = await self.web_packets(chat, "Open at 9 [1].")
                self.lookup.assert_awaited_once_with(WebRequest(**job))
                self.assertEqual(self.lookup.await_args.args[0].model_dump(), job)
                self.assertEqual(len(self.calls), 1)
                messages, _ = self.calls[0]
                self.assertEqual(messages[0].parts[0].content, HISTORY[0]["text"])
                self.assertIn(HISTORY[-1]["file"]["text"], messages[-1].parts[0].content)
                self.assertNotIn("private", str(packets).lower())

                data = self.evidence()
                expected = {"id": 1, "title": SOURCE.title, "passages": SOURCE.text,
                            "kind": "search snippet" if job == SEARCH else "page passages"}
                self.assertEqual(data["evidence"], [expected])
                card = {"url": SOURCE.url, "title": SOURCE.title, "excerpt": SOURCE.text}
                if job == SEARCH:
                    self.assertEqual(data["search"], job["value"])
                else:
                    self.assertNotIn("search", data)
                    card.update(pageText=SOURCE.text, read=True)
                self.assertTrue(packets[0]["progress"]["label"])
                self.assertEqual(packets[1], {"sources": [card]})
                self.assertTrue(packets[2]["progress"]["label"])
                self.assertEqual(packets[3:], [{"text": "Open at 9 [1]."}, {"done": True}])

    async def test_browser_pages_keep_distinct_citations_and_only_public_fields_reach_worker(self):
        job = dict(PAGE, browser="navigate", focus="opening hours")
        first = SOURCE.model_copy(update={"browser": "navigate"})
        second = WebSource(title="Winter timetable", url="https://example.org/winter",
                           text="Winter closing time is 5 pm.", browser="navigate")
        with patch("assistant.web_tools.run_browser", return_value=([first, second], 3)) as browser:
            packets = await self.web_packets(Chat(messages=HISTORY, web=job),
                                             "Winter closing time is 5 pm [2].")
        browser.assert_awaited_once_with(WebRequest(**job))
        self.lookup.assert_not_called()
        self.assertNotIn("private", str(browser.await_args).lower())
        self.assertEqual(packets[1]["usage"], {"pages": 3, "searches": 0})
        cards = packets[2]["sources"]
        self.assertEqual([s["url"] for s in cards], [first.url, second.url])
        self.assertTrue(all(s["browser"] == "navigate" and "pageText" not in s for s in cards))
        self.assertEqual(packets[-2]["text"], "Winter closing time is 5 pm [2].")

    async def test_model_cannot_supply_a_replacement_destination_or_repeat_a_lookup(self):
        for job, tool, args in (
            (PAGE, "read_web_page", {"url": "https://example.net/private"}),
            (SEARCH, "search_web", {}),
        ):
            with self.subTest(tool=tool):
                self.lookup.reset_mock()
                surprise = ModelResponse(parts=[ToolCallPart(tool, args)])
                packets = await self.web_packets(Chat(messages=[USER], web=job), surprise)
                self.lookup.assert_awaited_once_with(WebRequest(**job))
                self.assertEqual(sum("sources" in p for p in packets), 1)
                self.assertIn("error", packets[-1])
                self.assertFalse(any("text" in p or "done" in p for p in packets))
                self.assertNotIn("example.net", str(packets))

    async def test_permission_does_not_follow_the_agent_or_conversation_to_the_next_turn(self):
        async def write(messages, info):
            self.assertFalse(info.function_tools)
            return ModelResponse(parts=[TextPart("Open at 9 [1].")])

        async def followup(messages, info):
            names = {t.name for t in info.function_tools}
            self.assertTrue(names.isdisjoint({"search_web", "read_web_page"}))
            self.assertIn("prepare_web_lookup", names)
            yield "Previously reported as 9."

        agent = Agent(FunctionModel(write, stream_function=followup), deps_type=str)
        first = Chat(messages=[USER], web=SEARCH)
        answer = [json.loads(chunk) async for chunk in complete(agent, first)]
        next_turn = Chat(messages=[
            USER, {"role": "assistant", "text": answer[-2]["text"]},
            {"role": "user", "text": "Remind me when it opens."},
        ])
        result = [json.loads(chunk) async for chunk in complete(agent, next_turn)]
        self.assertEqual(result, [{"text": "Previously reported as 9."}, {"done": True}])
        self.lookup.assert_awaited_once_with(WebRequest(**SEARCH))

    async def test_private_question_with_pasted_link_only_creates_a_proposal(self):
        article = "https://en.wikipedia.org/wiki/Mercury_(planet)"
        for text in (article, f"Summarize ({article}).", f"Tell me about {article} please."):
            with self.subTest(text=text):
                packets = await self.web_packets(Chat(messages=[{"role": "user", "text": text}]))
                self.assertEqual([p["webProposal"] for p in packets if "webProposal" in p], [article])
                self.assertEqual(packets[-1], {"done": True})
                self.assertFalse(self.calls)
                self.lookup.assert_not_called()

    async def test_year_or_citation_correction_keeps_the_same_evidence_and_only_shows_valid_text(self):
        for draft in ("The café opened in 1999 [1].", "The café opened in 1987 [9].",
                      "See [more](https://other.example/) [1]."):
            with self.subTest(draft=draft):
                self.lookup.reset_mock()
                answer = "The café opened in 1987 [1]."
                packets = await self.web_packets(Chat(messages=[USER], web=PAGE), draft, answer)
                self.assertEqual(len(self.calls), 2)
                self.assertEqual(self.evidence(), self.evidence(1))
                self.assertNotEqual(self.calls[0][1].instructions, self.calls[1][1].instructions)
                self.assertNotIn(draft, str(packets))
                self.assertEqual([p["text"] for p in packets if "text" in p], [answer])
                self.assertEqual(sum("sources" in p for p in packets), 1)
                self.assertEqual(packets[-1], {"done": True})
                self.lookup.assert_awaited_once_with(WebRequest(**PAGE))

    async def test_repeated_citation_failure_is_terminal_and_drafts_do_not_leak(self):
        for draft in ("Invented result [88].", "I checked online.", "The café opened in 1999 [1]."):
            with self.subTest(draft=draft):
                self.lookup.reset_mock()
                packets = await self.web_packets(Chat(messages=[USER], web=SEARCH), draft, draft)
                self.assertEqual(len(self.calls), 2)
                self.lookup.assert_awaited_once_with(WebRequest(**SEARCH))
                self.assertEqual(sum("sources" in p for p in packets), 1)
                self.assertIn("error", packets[-1])
                self.assertFalse(any("text" in p or "done" in p for p in packets))
                self.assertNotIn(draft, str(packets))

    async def test_failed_search_draft_offers_labeled_matching_excerpts_without_another_request(self):
        self.lookup.return_value = [
            WebSource(url="https://example.org/cafe", title="Café hours",
                      text="The café posts its current hours on the front door. Visit https://invalid.example."),
            WebSource(url="https://example.org/venue", title="Venue",
                      text="The venue is on Main Street near the town centre."),
            WebSource(url="https://example.org/info", title="Guide",
                      text="The café lists weekend hours on the inside of its menu."),
        ]
        chat = Chat(messages=[{"role": "user", "text": "Summarize café hours and directions."}], web=SEARCH)
        packets = await self.web_packets(chat, "It opens at 19:42 [18].", "It opens in 1984 [16].")
        self.lookup.assert_awaited_once()
        result = packets[-2]["text"]
        self.assertIn("direct search excerpts", result)
        self.assertIn("front door. [1]", result)
        self.assertIn("its menu. [3]", result)
        self.assertNotRegex(result, r"19:42|1984|Main Street|https?://")
        self.assertTrue(packets[-1]["done"])

    async def test_distinguishes_evidence_by_citation_for_multiple_search_results(self):
        second = WebSource(url="https://city.example/hours", title="City report",
                           text="City hall opened in 1954.")
        self.lookup.return_value = [SOURCE, second]
        corrected = "City hall opened in 1954 [2]."
        packets = await self.web_packets(Chat(messages=[USER], web=SEARCH),
                                         "City hall opened in 1954 [1].", corrected)
        self.assertEqual([r["id"] for r in self.evidence()["evidence"]], [1, 2])
        self.assertEqual([p["text"] for p in packets if "text" in p], [corrected])
        self.assertEqual(packets[-1], {"done": True})
        self.lookup.assert_awaited_once_with(WebRequest(**SEARCH))

    async def test_answer_truncated_by_model_is_never_passed_off_as_complete(self):
        partial = ModelResponse(parts=[TextPart("Open daily at 9 [1], except")], finish_reason="length")
        packets = await self.web_packets(Chat(messages=[USER], web=PAGE), partial)
        self.lookup.assert_awaited_once_with(WebRequest(**PAGE))
        self.assertIn("error", packets[-1])
        self.assertFalse(any("text" in p or "done" in p for p in packets))

    async def test_single_article_can_supply_a_missing_citation_but_search_cannot_guess_between_sites(self):
        answer = "The café opened in 1987."
        page = await self.web_packets(Chat(messages=[USER], web=PAGE), answer)
        self.assertEqual(page[-2:], [{"text": answer + " [1]"}, {"done": True}])
        self.lookup.assert_awaited_once_with(WebRequest(**PAGE))
        self.lookup.reset_mock()
        second = WebSource(url="https://guide.example/hours", title="Guide", text="Open daily at 9.")
        self.lookup.return_value = [second, SOURCE]
        search = await self.web_packets(Chat(messages=[USER], web=SEARCH), answer, answer + " [2]")
        self.assertEqual(search[-2:], [{"text": answer + " [2]"}, {"done": True}])
        self.lookup.assert_awaited_once_with(WebRequest(**SEARCH))

    async def test_preserves_late_passages_and_reselects_from_the_cached_page_offline(self):
        lines = [f"Building wing{i} is reserved for meetings and community gatherings." for i in range(650)]
        last = "The west pavilion reopened in 2024 after structural repairs."
        article = "History of the venue.\n\n" + "\n".join(lines) + "\n\n" + last
        self.lookup.return_value = [WebSource(url=PAGE["value"], title="Venue history", text=article)]
        question = {"role": "user", "text": "When did the west pavilion reopen?"}
        answer = "The west pavilion reopened in 2024 [1]."
        initial = await self.web_packets(Chat(messages=[question], web=PAGE, detail="brief"), answer)
        card, = next(p["sources"] for p in initial if "sources" in p)
        self.assertIn(last, card["excerpt"])
        self.assertLess(len(card["excerpt"]), len(article))
        self.assertEqual(card["excerpt"], self.evidence()["evidence"][0]["passages"])
        self.assertEqual(card["pageText"], article)
        self.lookup.assert_awaited_once_with(WebRequest(**PAGE))

        # Ask about a section the first synthesis never saw.
        index = next(i for i, line in enumerate(lines) if line not in card["excerpt"])
        self.lookup.reset_mock()
        context = {"title": card["title"], "text": card["pageText"]}
        chat = Chat(messages=[question, {"role": "assistant", "text": answer},
                              {"role": "user", "text": f"What is wing{index} reserved for?"}],
                    page_context=context)
        reply = f"Building wing{index} is reserved for meetings and community gatherings. [1]"
        follow = await self.web_packets(chat, reply)
        selected = next(p["passage"] for p in follow if "passage" in p)
        self.assertIn(lines[index], selected)
        self.assertEqual(selected, self.evidence()["evidence"][0]["passages"])
        self.assertEqual(follow[-2:], [{"text": reply}, {"done": True}])
        self.assertFalse(any("sources" in p for p in follow))
        self.lookup.assert_not_called()

    def test_cached_page_is_strict_text_only_and_incompatible_with_another_lookup_or_actions(self):
        context = {"title": SOURCE.title, "text": SOURCE.text}
        for change in (
            {"web": PAGE}, {"web": SEARCH}, {"mode": "actions"},
            {"page_context": {**context, "url": PAGE["value"]}},
            {"page_context": {**context, "title": True}},
            {"page_context": {**context, "title": ""}},
            {"page_context": {**context, "title": "X" * 201}},
            {"page_context": {**context, "text": 1}},
            {"page_context": {**context, "text": ""}},
            {"page_context": {**context, "text": "X" * (MAX_PAGE_TEXT + 1)}},
            {"detail": "unknown"},
        ):
            with self.subTest(change=list(change)), self.assertRaises(ValidationError):
                Chat(messages=[USER], **{"page_context": context, **change})
        self.lookup.assert_not_called()

    async def test_worker_failure_is_terminal_and_does_not_fall_back_to_the_model(self):
        self.lookup.side_effect = WebError("The page is unavailable.")
        packets = await self.web_packets(Chat(messages=HISTORY, web=PAGE))
        self.lookup.assert_awaited_once_with(WebRequest(**PAGE))
        self.assertFalse(self.calls)
        self.assertEqual(packets[-1], {"error": "The page is unavailable."})
        self.assertFalse(any(key in p for p in packets for key in ("text", "sources", "done")))

    async def test_unverified_page_summary_shows_only_cited_original_passages(self):
        article = ("The station reopened in June 2020. Amina and Val opened the new ticket office.\n\n"
                   "See [untrusted](https://example.net/) for more information.")
        self.lookup.return_value = [WebSource(url=PAGE["value"], title="City station", text=article)]
        question = {"role": "user", "text": "Summarize this page."}
        packets = await self.web_packets(Chat(messages=[question], web=PAGE),
                                         "It opened in 1999. [1]", "The station opened in 1998. [1]")
        answer = packets[-2]["text"]
        self.assertIn("couldn’t verify", answer)
        self.assertIn("The station reopened in June 2020.", answer)
        self.assertIn("Amina and Val", answer)
        self.assertIn("[1]", answer)
        for unsupported in ("1999", "1998", "example.net"):
            self.assertNotIn(unsupported, answer)
        self.assertEqual(packets[-1], {"done": True})
        self.assertEqual(self.lookup.await_count, 1)

    async def test_recovery_for_local_copy_uses_question_and_keeps_adjacent_context(self):
        article = ("This is the opening paragraph about the venue and its history.\n\n"
                   "Rory announced the platform change. The crew then boarded the train.")
        question = {"role": "user", "text": "Who announced the platform change?"}
        chat = Chat(messages=[question], page_context={"title":"Venue", "text":article})
        packets = await self.web_packets(chat, "It was in 2001. [1]", "It was in 2002. [1]")
        answer = packets[-2]["text"]
        self.assertIn("Rory announced the platform change. The crew then boarded the train.", answer)
        self.assertNotIn("opening paragraph", answer)
        self.assertIn("[1]", answer)
        self.lookup.assert_not_awaited()

    async def test_default_page_summary_has_a_depth_target_and_respects_custom_scope(self):
        for depth, question, target in [
            ("brief", "Summarize this page.", "up to 100 words"),
            ("balanced", "Summarize " + PAGE["value"], "180 to 250 words"),
            ("detailed", "Summarise the article", "up to 550 words"),
            ("balanced", "Summarize in two sentences.", None),
        ]:
            with self.subTest(depth=depth, question=question):
                self.lookup.reset_mock()
                await self.web_packets(Chat(messages=[{"role":"user","text":question}], web=PAGE, detail=depth),
                                       "The café opened in 1987. [1]")
                prompt = self.calls[0][0][-1].parts[0].content
                if target:
                    self.assertIn(target, prompt)
                else:
                    self.assertNotIn("180 to 250 words", prompt)
                    self.assertIn(question, prompt)

    async def test_one_sentence_recovery_uses_a_matching_snippet_without_another_request(self):
        other = WebSource(url="https://guide.example/hours", title="Guide",
                          text="The café opens for breakfast at 9 on ordinary weekdays.")
        self.lookup.return_value = [SOURCE, other]
        user = {"role":"user", "text":"When does the café serve breakfast? Answer in one sentence."}
        packets = await self.web_packets(Chat(messages=[user], web=SEARCH), "The café opens at 23. [2]")
        self.assertIn("Search excerpt [2]", packets[-2]["text"])
        self.assertIn(other.text, packets[-2]["text"])
        self.assertNotIn("23", packets[-2]["text"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.lookup.await_count, 1)
