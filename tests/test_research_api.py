"""In-memory checks for the research consent boundary and device lifecycle."""

import asyncio
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from fastapi import Request

from assistant import api


ORIGIN = "http://127.0.0.1:8765"
HEADERS = {"Origin": ORIGIN, "X-Fold": "1"}
PATH = "/api/research"
SECRET = "private document contents"
JOB = {"topic": "Public transit trends", "searches": 2, "pages": 3, "approved": True}
PROGRESS = {"progress": {"label": "Reviewing sources"}}
EVENTS = [PROGRESS, {"text": "Résumé\n"}, {"done": True}]


class ResearchApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = SimpleNamespace(
            agent=object(), model=SimpleNamespace(state="ready"), slot=asyncio.Lock(), research_gate=asyncio.Lock(), stopping=False,
        )
        self.locks = []
        self.enterContext(patch.object(api.app, "state", self.state))
        self.research = self.enterContext(patch.object(api, "research", side_effect=self.success))
        self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected worker")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            base_url=ORIGIN, transport=httpx2.ASGITransport(app=api.app), trust_env=False,
        ))

    async def success(self, agent, job):
        for event in EVENTS:
            self.assertTrue(self.state.research_gate.locked())
            self.locks.append(self.state.slot.locked())
            yield api.packet(**event)

    async def post(self, body=JOB, headers=HEADERS):
        return await self.client.post(PATH, headers=headers, json=body)

    def assert_private(self, text):
        self.assertNotIn(SECRET, text)
        self.assertNotIn(JOB["topic"], text)

    async def test_only_local_marked_requests_can_start_research(self):
        for headers in [
            {}, {"X-Fold": "0"}, {**HEADERS, "Host": "example.org"},
            {**HEADERS, "Origin": "https://example.org"}, {**HEADERS, "Origin": "null"},
        ]:
            with self.subTest(headers=headers):
                response = await self.post(headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("access-control-allow-origin", response.headers)
                self.assert_private(response.text)
        self.research.assert_not_called()

    async def test_all_fields_required_and_consent_must_be_boolean_true(self):
        for missing in JOB:
            with self.subTest(missing=missing):
                response = await self.post({key: value for key, value in JOB.items() if key != missing})
                self.assertEqual(response.status_code, 422)
                self.assert_private(response.text)
        for value in (False, None, "true", "yes", 1, 1.0, [True], {"approved": True}):
            with self.subTest(approved=value):
                response = await self.post({**JOB, "approved": value})
                self.assertEqual(response.status_code, 422)
                self.assert_private(response.text)
        self.research.assert_not_called()

    async def test_rejects_malformed_input_and_private_context_without_reflection(self):
        invalid = [
            {"topic": "   "}, {"topic": "abc" * 134}, {"topic": "xy"}, {"topic": 123},
            {"topic": "https://example.org"}, {"topic": "public\n" + SECRET},
            {"searches": 0}, {"searches": 5}, {"searches": "2"}, {"searches": True},
            {"pages": -1}, {"pages": 9}, {"pages": "3"}, {"pages": 1.5}, {"pages": False},
            {"mode": "unknown"}, {"mode": True}, {"mode": None},
            {"mode": "deep", "approved": False}, {"mode": "deep", "pages": 9},
            {"browser": True}, {"browser": "auto"}, {"browser": "render", "pages": 1},
            {"browser": "navigate", "pages": 0}, {"browser": "navigate", "focus": SECRET},
            {"file": {"name": "notes.txt", "text": SECRET}}, {"history": [SECRET]},
            {"messages": [{"role": "user", "text": SECRET}]}, {"extra": SECRET},
        ]
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            for index, fields in enumerate(invalid):
                with self.subTest(index=index):
                    response = await self.post({**JOB, **fields})
                    self.assertEqual(response.status_code, 422)
                    self.assert_private(response.text)
            response = await self.client.post(PATH, headers=HEADERS, content=SECRET)
            self.assertEqual(response.status_code, 422)
            self.assert_private(response.text)
        self.assert_private(logs.getvalue())
        self.research.assert_not_called()

    async def test_body_limit_applies_to_chunked_valid_json(self):
        async def chunks():
            yield json.dumps(JOB).encode().ljust(8192)
            yield b" "

        response = await self.client.post(PATH, headers=HEADERS, content=chunks())
        self.assertEqual(response.status_code, 413)
        self.assert_private(response.text)
        self.research.assert_not_called()

    async def test_accepts_inclusive_limits_and_streams_only_the_approved_job(self):
        for topic, searches, pages in [("MLX", 1, 0), ("a" * 400, 4, 8)]:
            with self.subTest(searches=searches, pages=pages):
                job = {**JOB, "topic": topic, "searches": searches, "pages": pages}
                response = await self.post(job)
                self.assertEqual(response.status_code, 200)
                self.assertIn("application/x-ndjson", response.headers["content-type"])
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(response.headers["referrer-policy"], "no-referrer")
                self.assertEqual([json.loads(line) for line in response.text.splitlines()], EVENTS)
                agent, request = self.research.call_args.args
                self.assertIs(agent.state, self.state)
                self.assertEqual(request.model_dump(exclude_unset=True), job)
                self.assertEqual(request.mode, "standard")
                self.assertFalse(self.state.slot.locked())
        self.assertEqual(self.locks, [False] * (2 * len(EVENTS)))
        self.assertEqual(self.research.call_count, 2)

    async def test_deep_mode_retains_the_exact_approved_budget(self):
        job = {**JOB, "mode": "deep", "pages": 1, "searches": 1}
        response = await self.post(job)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.research.call_args.args[1].model_dump(), job)

    async def test_browser_consent_is_bound_to_the_current_research_job(self):
        for mode in ("render", "navigate", "static"):
            job = {**JOB, "mode": "deep", "pages": 3}
            if mode != "static":
                job["browser"] = mode
            response = await self.post(job)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.research.call_args.args[1].model_dump(), job)

    async def test_unavailable_model_rejects_before_research(self):
        for state in ("loading", "error"):
            self.state.model.state = state
            response = await self.post()
            self.assertEqual(response.status_code, 503)
            self.assert_private(response.text)
        self.research.assert_not_called()

    async def test_stream_exception_is_private_and_releases_device(self):
        async def failing(agent, job):
            yield api.packet(**PROGRESS)
            raise RuntimeError(f"{job.topic} {SECRET}")

        self.research.side_effect = failing
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            response = await self.post()
        self.assertEqual(response.status_code, 200)
        first, last = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(first, PROGRESS)
        self.assertEqual(set(last), {"error"})
        self.assertTrue(last["error"])
        self.assert_private(logs.getvalue() + response.text)
        self.assertFalse(self.state.slot.locked())

    async def test_busy_rejects_without_queue_and_cancel_releases_device(self):
        active = asyncio.Event()
        closed = asyncio.Event()

        async def waiting(agent, job):
            try:
                yield api.packet(**PROGRESS)
                active.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

        self.research.side_effect = waiting
        async with asyncio.timeout(2):
            task = asyncio.create_task(self.post())
            try:
                await active.wait()
                self.assertTrue(self.state.research_gate.locked())
                self.assertFalse(self.state.slot.locked())
                response = await self.post()
                self.assertEqual(response.status_code, 409)
                self.assert_private(response.text)
                self.research.assert_called_once()
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertTrue(closed.is_set())
        self.assertFalse(self.state.slot.locked())

    async def test_disconnect_while_sending_progress_closes_research_before_unlock(self):
        closed = []

        async def running(agent, job):
            try:
                yield api.packet(**PROGRESS)
                self.fail("Research continued after the client disconnected")
            finally:
                closed.append(self.state.research_gate.locked())

        async def receive():
            return {"type": "http.request", "body": json.dumps(JOB).encode()}

        async def send(message):
            if message.get("body"):
                raise BrokenPipeError

        # ASGITransport buffers the response, so interrupt the actual route's
        # stream directly while the generator is suspended at its first yield.
        self.research.side_effect = running
        stream = await api.start_research(Request({"type": "http", "method": "POST"}, receive))
        with self.assertRaises(BrokenPipeError):
            await stream.stream_response(send)
        self.assertEqual(closed, [True])
        self.assertFalse(self.state.slot.locked())

    async def test_only_inference_holds_device_and_resolves_current_agent(self):
        from contextlib import nullcontext
        state = self.state
        proxy = api.ResearchModel(state)
        seen = []

        async def run(prompt):
            self.assertTrue(state.slot.locked())
            seen.append(prompt)
            return "checked"

        def override(**options):
            self.assertEqual(options, {"tools": [], "toolsets": [], "native_tools": []})
            return nullcontext()

        with proxy.override(tools=[], toolsets=[], native_tools=[]):
            async with state.slot:
                pending = asyncio.create_task(proxy.run("synthetic"))
                await asyncio.sleep(0)
                self.assertFalse(pending.done())
                state.agent = SimpleNamespace(override=override, run=run)
            self.assertEqual(await pending, "checked")
        self.assertEqual(seen, ["synthetic"])
        self.assertFalse(state.slot.locked())
