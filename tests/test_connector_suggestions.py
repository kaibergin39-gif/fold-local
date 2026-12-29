"""Proposals stay editable and carry neither document text nor execution permission."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from fastapi import FastAPI
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from assistant import connectors


class Suggestions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(connectors.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), trust_env=False, base_url="http://127.0.0.1",
        ))

    async def hint(self, text, **kwargs):
        return await self.client.post("/api/connectors/draft", json={
            "text": text, "today": "2027-12-29", "automatic": True, **kwargs,
        })

    async def test_date_defaults_use_selected_day_without_model(self):
        for text, tool, fields in [
            ("Count weekdays in March 2027", "count_weekdays", {"start": "2027-03-01", "end": "2027-03-31"}),
            ("How many working days are there next month?", "count_weekdays",
             {"start": "2028-01-01", "end": "2028-01-31"}),
            ("Count weekdays in February 2028", "count_weekdays", {"start": "2028-02-01", "end": "2028-02-29"}),
            ("How many weekdays from 2027-01-08 to 2027-01-11?", "count_weekdays",
             {"start": "2027-01-08", "end": "2027-01-11"}),
            ("Add five business days to Friday, 8 January 2027", "shift_deadline", {"start": "2027-01-08", "days": 5}),
            ("What is 4 weekdays before tomorrow?", "shift_deadline", {"start": "2027-12-30", "days": -4}),
            ("Subtract 7 workdays from Jan 12th, 2028", "shift_deadline", {"start": "2028-01-12", "days": -7}),
        ]:
            with self.subTest(text=text):
                result = await self.hint(text)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["tool"], tool)
                self.assertEqual({key: result.json()[key] for key in fields}, fields)

    async def test_each_local_tool_can_be_selected_while_model_is_offline(self):
        with patch.object(connectors, "invoke") as worker:
            for text, tool, fields in [
                ("Profile this CSV", "summarize_csv", {}),
                ("Find “Office Space” in the document", "find_passages", {"phrase": "Office Space"}),
                ("Find all mentions of early payment in this contract", "find_passages", {"phrase": "early payment"}),
                ("Find “Payable” across these files", "find_project_passages", {"phrase": "Payable"}),
                ("Summarise the spreadsheet", "profile_sheet", {}),
                ('Sum "Net price" by Vendor in my Excel workbook', "group_sheet",
                 {"key": "Vendor", "value": "Net price"}),
                ("Compare two spreadsheets by SKU, show change in Cost", "compare_sheets",
                 {"key": "SKU", "value": "Cost"}),
                ("What changed in these two agreements?", "compare_documents", {}),
                ("Extract text from this scanned receipt", "read_scan", {}),
                ("Summarize this .eml", "mail_summary", {}),
                ("Find gaps in this .ics calendar tomorrow", "calendar_gaps", {"start": "2027-12-30"}),
                ("Find a shared meeting time between London and New York on 18 March 2027", "overlap_hours",
                 {"source_zone": "Europe/London", "target_zone": "America/New_York", "start": "2027-03-18"}),
            ]:
                with self.subTest(text=text):
                    response = await self.hint(text)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["tool"], tool)
                    for key, value in fields.items():
                        self.assertEqual(response.json()[key], value)
            worker.assert_not_called()
            self.assertFalse(hasattr(self.app.state, "connector_tabs"))

    async def test_low_confidence_or_invalid_chat_message_does_not_trigger_a_tool_or_model(self):
        for message in (
            "Summarize my inbox", "What is a spreadsheet?", "Compare two cold brew recipes",
            "How can I compare documents?", "Don't compare the sheets", "Move the deadline",
            "Can Fold compare sheets?", "What is OCR?", "My order takes four business days.",
            "Add 50000 business days to today", "Add 5 weekdays to 2026-02-29",
            "Count weekdays between 2027-01-09 and 2027-01-01", "When did this project start?",
        ):
            with self.subTest(message=message):
                self.assertIsNone((await self.hint(message)).json())
        self.assertEqual((await self.hint("Check this", text_file="private")).status_code, 422)
        self.assertEqual((await self.hint("Check this", today="2026-02-30")).status_code, 422)
        self.assertEqual((await self.hint("Check this", automatic="yes")).status_code, 422)

    async def test_only_explicit_suggestions_may_use_local_agent(self):
        prompts = []

        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            prompts.append(messages[0].parts[0].content)
            return ModelResponse(parts=[ToolCallPart("suggest_tool", {"tool": "compare_documents"})])

        state = self.app.state
        state.agent = Agent(FunctionModel(respond))
        state.slot, state.model = asyncio.Lock(), SimpleNamespace(state="ready")
        prompt = "Show how our wording evolved."
        with patch.object(connectors, "invoke") as worker:
            self.assertIsNone((await self.hint(prompt)).json())
            self.assertFalse(prompts)
            result = await self.hint(prompt, automatic=False)
            self.assertEqual(result.json()["tool"], "compare_documents")
            self.assertEqual(prompts, [prompt])
            worker.assert_not_called()
