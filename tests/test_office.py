"""Exercise the actual Pydantic AI loop with in-memory replies only."""

import json
import unittest
from types import SimpleNamespace

from pydantic import ValidationError
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import DeltaThinkingPart, DeltaToolCall, FunctionModel

from assistant.agent import Chat, complete
from assistant.office import Action, attachment_stats, calculate, search_attachment


USER = {"role": "user", "text": "Please review this."}
QUOTE = "Anika will email the floor plan by Tuesday."
FILE = {"name": "meeting.txt", "text": QUOTE}


class ToolTests(unittest.TestCase):
    def test_arithmetic_has_decimal_precision_and_standard_precedence(self):
        for expression, expected in {
            "0.1 + 0.2": "0.3", "17.5% × 248": "43.4", "(-2 + .75) / 5": "-0.25",
            "10-3*2": "4", "120 ÷ 3 / 2": "20", "25 * (1 + 10%)": "27.5",
        }.items():
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), expected)

    def test_arithmetic_is_bounded_and_rejects_non_arithmetic(self):
        for value in ("", "(", "1.2.3", "2 4", "0/0", "7/0", "1e9", "2**50", "5%2",
                      "1" * 170, "9" * 33, "open('test')", "max(1,2)", "2+[]", "3 + nan"):
            with self.subTest(expression=value), self.assertRaises(ModelRetry):
                calculate(value)

    def test_attachment_uses_only_input_and_literal_search_is_bounded(self):
        text = "Café déjà\n \n.* x\n"
        self.assertEqual(attachment_stats(SimpleNamespace(deps=text)), {
            "words": 4, "characters_including_spaces": len(text), "nonempty_lines": 2,
        })
        ctx = SimpleNamespace(deps=text * 1000)
        result = search_attachment(ctx, ".*")
        self.assertEqual(result["matches"], 1000)
        self.assertEqual(len(result["excerpts"]), 4)
        self.assertTrue(all(len(item) <= 182 for item in result["excerpts"]))
        self.assertEqual(search_attachment(ctx, "CAFÉ")["matches"], 1000)

    def test_unverified_fields_are_not_attributed_to_the_source(self):
        item = Action(task="Email the plan", owner="Anik", due="Thursday", source=QUOTE)
        self.assertEqual(item.checked([QUOTE]), {
            "task": item.task, "owner": None, "due": None, "source": QUOTE,
        })
        self.assertIsNone(item.checked(["Some unrelated document."])["source"])
        with self.assertRaises(ValidationError):
            Chat(messages=[USER], mode="image")


def call(name, **args):
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args))}


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def packets(self, chat, *, stream=None, extract=None):
        with override_allow_model_requests(False):
            agent = Agent(FunctionModel(function=extract, stream_function=stream), deps_type=str)
            return [json.loads(chunk) async for chunk in complete(agent, chat)]

    async def test_real_tool_round_trip_returns_only_progress_and_final_text(self):
        async def respond(messages, info):
            self.assertEqual({tool.name for tool in info.function_tools},
                             {"calculate", "prepare_image", "prepare_web_lookup"})
            if len(messages) == 1:
                yield call("calculate", expression="17.5%*248")
            else:
                tool = messages[-1].parts[0]
                self.assertIsInstance(tool, ToolReturnPart)
                self.assertEqual(tool.content, "43.4")
                yield {0: DeltaThinkingPart(content="internal")}
                yield "The answer is "
                yield "43.4."

        result = await self.packets(Chat(messages=[USER]), stream=respond)
        self.assertEqual(result[0]["progress"]["label"], "Calculating")
        self.assertNotIn("17.5", str(result))
        self.assertEqual(result[1:], [{"text": "The answer is "}, {"text": "43.4."}, {"done": True}])

    async def test_only_most_recent_attachment_is_used_by_tools(self):
        async def respond(messages, info):
            if len(messages) == 3:
                yield call("search_attachment", phrase="Anika")
            else:
                self.assertEqual(messages[-1].parts[0].content, {"matches": 1, "excerpts": [QUOTE]})
                yield "One mention."

        data = Chat(messages=[
            {**USER, "file": {**FILE, "text": "Earlier file."}},
            {"role": "assistant", "text": "Done."}, {**USER, "file": FILE},
        ])
        packets = await self.packets(data, stream=respond)
        self.assertIn("progress", packets[0])
        self.assertNotIn(QUOTE, str(packets))

    async def test_image_prompt_is_validated_and_proposed_for_review(self):
        async def respond(messages, info):
            if len(messages) == 1:
                yield call("prepare_image", prompt="x" * 1201)
            elif len(messages) == 3:
                yield call("prepare_image", prompt="  Amber vase on a marble plinth.  ")
            else:
                yield "Please review the prompt."

        result = await self.packets(Chat(messages=[{"role": "user", "text": "Draw a vase."}]), stream=respond)
        self.assertEqual([p["proposal"] for p in result if "proposal" in p], ["Amber vase on a marble plinth."])
        self.assertEqual(result[-1], {"done": True})

    async def test_repeated_calls_stop_at_the_request_budget(self):
        calls = 0

        async def respond(messages, info):
            nonlocal calls
            calls += 1
            yield call("calculate", expression="1+1")

        result = await self.packets(Chat(messages=[USER]), stream=respond)
        self.assertEqual(calls, 4)
        self.assertIn("step limit", result[-1]["error"])

    async def test_structured_action_extraction_with_a_bounded_retry(self):
        prior = "Anika will order lunch by Thursday."
        valid = {"task": "Email the plan", "owner": "Anika", "due": "Tuesday", "source": QUOTE}
        invalid = {"task": "Order lunch", "owner": "Anika", "due": "Thursday", "source": prior}

        async def extract(messages, info):
            self.assertEqual(info.function_tools, [])
            self.assertFalse(info.allow_text_output)
            actions = [{}] if len(messages) == 3 else [valid, invalid]
            return ModelResponse(parts=[ToolCallPart("record_actions", {"actions": actions})])

        chat = Chat(mode="actions", messages=[
            USER, {"role": "assistant", "text": prior}, {**USER, "file": FILE},
        ])
        result = await self.packets(chat, extract=extract)
        self.assertEqual(result[-2], {"actions": [
            valid, {"task": "Order lunch", "owner": None, "due": None, "source": None},
        ]})
        self.assertEqual(result[-1], {"done": True})
        self.assertFalse(any("text" in packet for packet in result))

    async def test_empty_actions_have_a_text_fallback(self):
        async def extract(messages, info):
            return ModelResponse(parts=[ToolCallPart("record_actions", {"actions": []})])

        packets = await self.packets(Chat(mode="actions", messages=[USER]), extract=extract)
        self.assertIn("text", packets[-2])
        self.assertEqual(packets[-1], {"done": True})
