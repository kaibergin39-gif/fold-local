"""Offline exercises for MCP discovery, tool limits, permissions and privacy."""

import asyncio
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from fastapi import FastAPI
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from assistant import connectors
from assistant.mcp_office import count_weekdays, find_passages, shift_deadline, summarize_csv

TAB = "a" * 32
DEADLINE = {"tool": "shift_deadline", "start": "2027-01-08", "days": 1}
CSV = {"tool": "summarize_csv", "name": "Private.csv", "text": "Customer,Cost\nJane,1.10\nJo,2.50"}


class ToolsTests(unittest.TestCase):
    def test_deadlines_across_weekends(self):
        self.assertIn("2027-01-11", shift_deadline(date(2027, 1, 8), 1))
        self.assertIn("2027-01-08", shift_deadline(date(2027, 1, 11), -1))
        self.assertIn("2027-01-09", shift_deadline(date(2027, 1, 9), 0))
        self.assertIn("2 weekdays · 4 calendar days", count_weekdays(date(2027, 1, 8), date(2027, 1, 11)))
        self.assertIn("0 weekdays", count_weekdays(date(2027, 1, 9), date(2027, 1, 10)))

    def test_table_analysis_never_evaluates_formulas(self):
        output = summarize_csv('Name,Amount\n"last, first",1.20\n=MYFUNCTION(),3.10\n,')
        self.assertIn("Sum 4.30", output)
        self.assertIn("2 distinct · 1 empty", output)
        self.assertNotIn("MYFUNCTION", output)
        self.assertIn("same number", summarize_csv("a,b\n1,2,3"))
        self.assertNotIn("Sum", summarize_csv("x\n1.2\nTwo"))

    def test_only_literal_bounded_document_excerpts(self):
        self.assertIn("Line 2", find_passages("Hello\nJob.[2]", "job.[2]"))
        result = find_passages("Budget\n" * 100, "budget")
        self.assertIn("100 matches", result)
        self.assertEqual(result.count("Line "), 8)
        self.assertNotIn("Hidden", find_passages("Hidden", ".*"))


class ConnectorApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(connectors.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), trust_env=False, base_url="http://127.0.0.1",
        ))

    async def post(self, path, tab=TAB, **kwargs):
        return await self.client.post("/api/connectors/" + path, json={"tab": tab, **kwargs})

    async def review(self, call=DEADLINE):
        response = await self.post("review", call=call)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["ticket"]

    async def execute(self, call=DEADLINE, decision="once", **kwargs):
        return await self.post("run", call=call, decision=decision, ticket=await self.review(call), **kwargs)

    async def test_real_stdio_office_and_document_servers(self):
        # Runs two real MCP handshakes, discovery, tool execution and shutdown.
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            dates = await self.execute()
            table = await self.execute(CSV)
        self.assertIn("2027-01-11", dates.json()["result"])
        self.assertIn("Sum 3.60", table.json()["result"])
        self.assertEqual(table.json()["grants"], [])
        snapshot = await self.post("status")
        self.assertIn("Completed", snapshot.text)
        self.assertNotIn("Jane", snapshot.text)
        self.assertNotIn("Private.csv", snapshot.text)
        self.assertNotIn("2027-01", snapshot.text)

    async def test_reject_unknown_tool_path_and_malformed_inputs_without_reflection(self):
        with patch.object(connectors, "invoke") as worker:
            for call in [
                {**DEADLINE, "command": "private text"}, {**DEADLINE, "tool": "private text"},
                {**CSV, "path": "/private text"}, {**CSV, "name": "../private text"},
                {**DEADLINE, "days": True}, {**DEADLINE, "days": 3651}, {**DEADLINE, "start": "2026-02-29"},
                {"tool": "count_weekdays", "start": "2026-01-03", "end": "2026-01-01"},
                {**CSV, "text": "a" * 24_001},
            ]:
                response = await self.post("review", call=call)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("private text", response.text)
            self.assertEqual((await self.post("run", call=DEADLINE)).status_code, 422)
            self.assertEqual((await self.post("review", call={**CSV, "text": "x"*170_000})).status_code, 413)
            worker.assert_not_called()

    async def test_expired_modified_denied_and_cross_tab_calls_never_run(self):
        with patch.object(connectors, "invoke") as worker:
            ticket = await self.review()
            altered = await self.post("run", ticket=ticket, call={**DEADLINE, "days": -1}, decision="once")
            self.assertEqual(altered.status_code, 403)
            self.assertEqual((await self.execute(tab="b" * 32)).status_code, 403)
            denied = await self.execute(decision="deny")
            self.assertIn("Declined", denied.text)
            self.assertEqual((await self.execute(decision="granted")).status_code, 403)
            now = connectors.time.monotonic()
            ticket = await self.review()
            with patch.object(connectors, "time", SimpleNamespace(monotonic=lambda: now + 301)):
                expired = await self.post("run", ticket=ticket, call=DEADLINE, decision="remember")
            self.assertEqual(expired.status_code, 403)
            worker.assert_not_called()

    async def test_review_spent_before_worker_starts(self):
        ticket = await self.review()
        started, release = asyncio.Event(), asyncio.Event()

        async def hold(call):
            started.set()
            await release.wait()
            return "OK"

        with patch.object(connectors, "invoke", side_effect=hold) as worker:
            first = asyncio.create_task(self.post("run", ticket=ticket, call=DEADLINE, decision="remember"))
            await asyncio.wait_for(started.wait(), timeout=2)
            repeated = await self.post("run", ticket=ticket, call=DEADLINE, decision="remember")
            self.assertEqual(repeated.status_code, 403)
            await self.post("revoke", tool=DEADLINE["tool"])
            release.set()
            self.assertEqual((await first).json()["grants"], [])
            worker.assert_awaited_once()

    async def test_scoped_grant_revocation_idle_expiry_and_reset(self):
        with patch.object(connectors, "invoke", return_value="OK") as worker:
            self.assertEqual((await self.execute(CSV, "remember")).json()["grants"], ["summarize_csv"])
            self.assertEqual((await self.execute(CSV, "granted")).status_code, 200)
            for different in [{**CSV, "name": "New.csv"}, {**CSV, "text": "different"}, DEADLINE]:
                self.assertEqual((await self.execute(different, "granted")).status_code, 403)
            await self.post("revoke", tool="summarize_csv")
            self.assertEqual((await self.execute(CSV, "granted")).status_code, 403)
            await self.execute(DEADLINE, "remember")
            self.assertEqual((await self.execute({**DEADLINE, "days": 2}, "granted")).status_code, 200)
            self.assertEqual(worker.await_count, 4)
            self.assertEqual((await self.post("status", tab="b"*32)).json()["grants"], [])
            now = connectors.time.monotonic()
            with patch.object(connectors, "time", SimpleNamespace(monotonic=lambda: now + 1801)):
                self.assertEqual((await self.post("status")).json(), {"grants": [], "activity": []})
            await self.execute(CSV, "remember")
            await self.post("reset")
            self.assertEqual((await self.post("status")).json(), {"grants": [], "activity": []})

    async def test_failed_worker_leaks_no_data_and_grants_no_access(self):
        with patch.object(connectors, "invoke", side_effect=RuntimeError("private text")):
            failed = await self.execute(CSV, "remember")
        self.assertEqual(failed.status_code, 502)
        self.assertNotIn("private text", failed.text)
        snapshot = await self.post("status")
        self.assertIn("Failed", snapshot.text)
        self.assertEqual(snapshot.json()["grants"], [])

    async def test_agent_suggestions_never_receive_files_or_execute_a_tool(self):
        asked = []

        def disallowed():
            raise AssertionError

        async def respond(messages, info):
            asked.append(messages[0].parts[0].content)
            self.assertFalse(info.function_tools)
            return ModelResponse(parts=[ToolCallPart("suggest_tool", DEADLINE)])

        state = self.app.state
        state.agent = Agent(FunctionModel(respond), tools=[disallowed])
        state.model, state.slot = SimpleNamespace(state="ready"), asyncio.Lock()
        path = "/api/connectors/draft"
        with patch.object(connectors, "invoke") as worker:
            response = await self.client.post(path, json={"text": "Move the deadline."})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["start"], DEADLINE["start"])
            rejected = await self.client.post(path, json={"text": "Find a match", "file": CSV})
            self.assertEqual(rejected.status_code, 422)
            self.assertEqual(asked, ["Move the deadline."])
            worker.assert_not_called()
