"""Small reproducible checks for the behaviors exercised by the live article test."""

import json
import unittest

from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from assistant.agent import Chat, complete
from assistant.passages import select_excerpt
from assistant.web_tools import PageContext, WebEvidence, check_answer, requested_link, supported_parts


class QualityTests(unittest.TestCase):
    def setUp(self):
        story = ("The crew remained for nineteen minutes on the platform. "
                 "The entire trip took two and a half hours. The last train departed at 10.")
        page = PageContext(title="Train report", text=story)
        self.evidence = WebEvidence([page], search=False, question="How long?", budget=1000)

    def test_numeric_forms_and_list_markers(self):
        reply = "1. The crew stayed for 19 minutes. [1]\n2. The trip took 2.5 hours. [1]"
        self.assertEqual(check_answer(reply, self.evidence), (reply, None))
        for bad in ["The crew stayed for 20 minutes. [1]", "The train left at 11. [1]",
                    "The trip took 2.7 hours. [1]"]:
            self.assertTrue(check_answer(bad, self.evidence)[1])

    def test_deduplicate_bullets_and_drop_unsupported_paragraphs(self):
        sentence = "The crew waited on the platform for 19 minutes. [1]"
        bullet = "- " + sentence
        self.assertEqual(check_answer(bullet + "\n" + bullet, self.evidence)[0], bullet)
        draft = sentence + "\n\nThe trip was cancelled in 1874. [1]"
        self.assertTrue(check_answer(draft, self.evidence)[1])
        partial = supported_parts(draft, self.evidence)
        self.assertIn(sentence, partial)
        self.assertNotIn("1874", partial)
        self.assertIn("left out", partial)
        self.assertFalse(supported_parts("The train left at 11. [1]", self.evidence))

    def test_missing_support_cannot_be_hidden_behind_an_earlier_citation(self):
        source = self.evidence.sources[0]
        second = PageContext(title="City", text="The platform is outside the city.")
        search = WebEvidence([source, second], search=True, question="Which platform?", budget=1000)
        draft = "The crew stayed for 19 minutes. [1]\n\nThe mayor approved relocation of the train depot."
        self.assertTrue(check_answer(draft, search)[1])

    def test_retains_reviewed_wikipedia_target_but_never_proposes_private_hosts(self):
        url = "https://en.wikipedia.org/wiki/Mercury_(planet)#History"
        self.assertEqual(requested_link(f"Please read [{url}]."), url)
        self.assertIsNone(requested_link("https://127.0.0.1/notes"))
        self.assertIsNone(requested_link("Summarize https://example.org and https://example.com"))

    def test_local_copy_must_have_actual_text_and_title(self):
        for title, text in [("  ", "text"), ("title", "   ")]:
            with self.assertRaises(ValidationError):
                PageContext(title=title, text=text)

    def test_summary_covers_more_than_one_intro_paragraph_and_specific_sections(self):
        intro = "".join(f"A key point in the introduction is explained in paragraph {i}. " for i in range(24))
        main = "".join(f"The rest of section {i} describes the journey. " for i in range(1600))
        heading = "\n\nCommemoration\n\n"
        named = "In 2011 the city unveiled a monument to the train."
        text = intro + main + heading + "A local account of the celebration. " * 22 + named + main[:16000]
        lead = select_excerpt("Summarize this page.", text, 8500, keep_lead=True)
        self.assertIn("paragraph 21", lead)
        chosen = select_excerpt("How was it commemorated? Give dates.", text, 8500, keep_lead=True)
        self.assertIn(named, chosen)


class DepthTests(unittest.IsolatedAsyncioTestCase):
    async def test_reply_depth_is_independent_of_reasoning(self):
        messages = [{"role": "user", "text": "How can I improve meetings?"}]
        with self.assertRaises(ValidationError):
            Chat(messages=messages, detail="unbounded")
        for depth, think, limit in [("brief", False, 3072), ("balanced", True, 4096), ("detailed", False, 4096)]:
            async def answer(history, info):
                self.assertEqual(info.model_settings["max_tokens"], limit)
                self.assertEqual(info.model_settings["extra_body"]["reasoning_effort"], "low" if think else "none")
                self.assertIn("Explicit user length", info.instructions)
                yield "A practical example."

            request = Chat(messages=messages, detail=depth, think=think)
            agent = Agent(FunctionModel(stream_function=answer))
            events = [json.loads(e) async for e in complete(agent, request)]
            self.assertTrue(events[-1]["done"])
