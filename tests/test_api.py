"""Exercise the ASGI app in memory, without running its model startup lifespan."""

import asyncio
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from assistant import api
from assistant.documents import MAX_FILE_BYTES, MAX_TEXT_CHARS


ORIGIN = "http://127.0.0.1:8765"
HEADERS = {"Origin": ORIGIN, "X-Fold": "1"}
PROMPT = {"role": "user", "text": "Draft an agenda."}
ANSWER = {"role": "assistant", "text": "Agenda"}
SECRET = "confidential payroll data"


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        state = SimpleNamespace(
            model=SimpleNamespace(state="ready", key=SECRET),
            agent=object(),
            slot=asyncio.Lock(),
        )
        self.enterContext(patch.object(api.app, "state", state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app),
            base_url=ORIGIN,
            trust_env=False,
        ))

    async def chat(self, *messages, **fields):
        return await self.client.post(
            "/api/chat", headers=HEADERS, json={"messages": messages, **fields},
        )

    async def test_exact_local_tools_do_not_queue_behind_generation(self):
        requests = (
            ({"role":"user", "text":"What is 15% of 20?"}, "Calculating", "= 3"),
            ({"role":"user", "text":"Count words in the attachment.",
              "file":{"name":"private.txt","text":SECRET}}, "Counting words", "3 words"),
        )
        with patch.object(api, "complete") as generate:
            async with api.app.state.slot, asyncio.timeout(3):
                for prompt, progress, answer in requests:
                    response = await self.chat(prompt)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn(SECRET, response.text)
                    events = [json.loads(row) for row in response.text.splitlines()]
                    self.assertIn(progress, events[0]["progress"]["label"])
                    self.assertIn(answer, events[1]["text"])
                    self.assertTrue(events[-1]["done"])
            generate.assert_not_called()

    async def test_dense_conversation_reports_context_limit_without_reflecting_text(self):
        with patch.object(api, "complete") as generate:
            response = await self.chat({"role":"user", "text":SECRET + "猫"*18000})
            self.assertEqual(response.status_code, 422)
            self.assertIn("context", response.text)
            self.assertNotIn(SECRET, response.text)
            generate.assert_not_called()

    async def test_status_reports_only_public_fields(self):
        for state in ("loading", "ready", "error"):
            api.app.state.model.state = state
            response = await self.client.get("/api/status")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {
                "app": "fold", "model": "neutrino-2", "state": state,
            })
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["cross-origin-resource-policy"], "same-origin")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertEqual(response.headers["x-dns-prefetch-control"], "off")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        policy = response.headers["content-security-policy"].split("; ")
        for directive in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'"):
            self.assertIn(directive, policy)

    async def test_rejects_foreign_host_origin_and_unmarked_posts(self):
        for headers in [
            {"Host": "example.org:8765"},
            {"Host": "127.0.0.1:8766"},
            {"Origin": "https://example.org"},
            {"Origin": "http://127.0.0.1:8766"},
            {"Origin": "null"},
        ]:
            with self.subTest(headers=headers):
                response = await self.client.get("/api/status", headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("access-control-allow-origin", response.headers)
        for url in ("/api/chat", "/api/read"):
            for headers in ({}, {"X-Fold": "0"}, {**HEADERS, "Origin": "https://example.org"}):
                with self.subTest(url=url, headers=headers):
                    response = await self.client.post(url, headers=headers, content=SECRET)
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn(SECRET, response.text)

    async def test_read_document_uses_raw_bytes_and_decodes_filename(self):
        response = await self.client.post(
            "/api/read", content="Café notes".encode(),
            headers={**HEADERS, "X-Filename": "R%C3%A9sum%C3%A9%20draft.md"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"name": "Résumé draft.md", "text": "Café notes"})
        self.assertEqual(response.headers["cache-control"], "no-store")

    async def test_invalid_attachments_are_rejected_without_reflecting_input(self):
        for filename, code in [("", 400), ("x" * 256, 400), ("report.exe", 422)]:
            with self.subTest(name=filename):
                response = await self.client.post(
                    "/api/read", headers={**HEADERS, "X-Filename": filename}, content=SECRET,
                )
                self.assertEqual(response.status_code, code)
                self.assertNotIn(SECRET, response.text)

    async def test_chunked_request_limits_apply_before_parsing(self):
        async def chunks(size):
            yield b"x" * size
            yield b"!"

        for url, maximum in (("/api/read", MAX_FILE_BYTES), ("/api/chat", 512 * 1024)):
            with self.subTest(url=url):
                response = await self.client.post(
                    url, headers={**HEADERS, "X-Filename": "report.txt"}, content=chunks(maximum),
                )
                self.assertEqual(response.status_code, 413)

    async def test_invalid_chat_history_and_sizes_never_reach_generation(self):
        attachment = {"name": "notes.txt", "text": SECRET}
        cases = [
            [],
            [ANSWER],
            [PROMPT, ANSWER],
            [PROMPT, PROMPT, PROMPT],
            [PROMPT, {**ANSWER, "file": attachment}, PROMPT],
            [{"role": "system", "text": SECRET}],
            [{**PROMPT, "text": "  \t"}],
            [{**PROMPT, "text": "x" * 32_001}],
            [{**PROMPT, "tool": SECRET}],
            [{**PROMPT, "file": {**attachment, "text": "x" * (MAX_TEXT_CHARS + 1)}}],
            [{**PROMPT, "text": "x" * 32_000}, ANSWER, {**PROMPT, "text": "x" * 32_000}],
            [PROMPT, ANSWER] * 51 + [PROMPT],
        ]
        with patch.object(api, "complete") as generate:
            for index, messages in enumerate(cases):
                with self.subTest(index=index):
                    response = await self.chat(*messages)
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn(SECRET, response.text)
            response = await self.client.post("/api/chat", headers=HEADERS, content=SECRET)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(SECRET, response.text)
            generate.assert_not_called()

    async def test_web_requests_need_one_valid_explicit_permission(self):
        with patch.object(api, "complete") as generate:
            for web in (True, {"kind":"page", "value":"https://localhost/" + SECRET},
                        {"kind":"page", "value":"https://127.0.0.1/"},
                        {"kind":"search", "value":SECRET, "extra":"private"}):
                reply = await self.chat(PROMPT, web=web)
                self.assertEqual(reply.status_code, 422)
                self.assertNotIn(SECRET, reply.text)
            valid = {"kind":"search", "value":"MLX"}
            self.assertEqual((await self.chat(PROMPT, web=valid, mode="actions")).status_code, 422)
            for headers in ({}, {**HEADERS, "Origin":"https://example.org"}):
                reply = await self.client.post("/api/chat", headers=headers,
                                               json={"messages":[PROMPT], "web":valid})
                self.assertEqual(reply.status_code, 403)
            generate.assert_not_called()

    async def test_model_must_be_ready(self):
        with patch.object(api, "complete") as generate:
            for state in ("loading", "error"):
                api.app.state.model.state = state
                response = await self.chat(PROMPT)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn(SECRET, response.text)
            generate.assert_not_called()

    async def test_chat_waiting_for_a_busy_model_shows_progress_without_starting_early(self):
        body = json.dumps({"messages": [PROMPT]}).encode()

        async def receive():
            return {"type": "http.request", "body": body}

        async def complete(agent, chat):
            yield api.packet(text="Ready")

        request = api.Request({"type": "http", "method": "POST", "headers": []}, receive)
        with patch.object(api, "complete", wraps=complete) as generate:
            async with api.app.state.slot:
                events = (await api.chat(request)).body_iterator
                waiting = json.loads(await anext(events))
                self.assertIn("Waiting", waiting["progress"]["label"])
                generate.assert_not_called()
            remaining = [json.loads(e) async for e in events]
            self.assertEqual(remaining, [{"progress": {"label": "Working locally"}}, {"text": "Ready"}])
        self.assertFalse(api.app.state.slot.locked())

    async def test_stream_and_history_are_scoped_to_each_request(self):
        calls = []

        async def complete(agent, chat):
            calls.append((agent, chat, api.app.state.slot.locked()))
            yield api.packet(text="Café\n")
            yield api.packet(text="agenda")
            yield api.packet(done=True)

        attachment = {"name": "notes.txt", "text": 'Meeting\n"Friday"'}
        first_turn = {**PROMPT, "file": attachment}
        next_turn = {"role": "user", "text": "Translate it."}
        with patch.object(api, "complete", complete):
            response = await self.chat(first_turn, ANSWER, next_turn, think=True)
            fresh = await self.chat(PROMPT)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("application/x-ndjson", response.headers["content-type"])
        self.assertEqual([json.loads(line) for line in response.text.splitlines()], [
            {"text": "Café\n"}, {"text": "agenda"}, {"done": True},
        ])
        self.assertEqual(fresh.status_code, 200)
        self.assertFalse(api.app.state.slot.locked())
        agent, chat, locked = calls[0]
        self.assertIs(agent, api.app.state.agent)
        self.assertTrue(locked)
        self.assertTrue(chat.think)
        self.assertEqual(chat.messages[-1].prompt(), next_turn["text"])
        request, reply = chat.history()
        self.assertIsInstance(request, ModelRequest)
        self.assertIsInstance(request.parts[0], UserPromptPart)
        self.assertIn(json.dumps(attachment, separators=(",", ":")), request.parts[0].content)
        self.assertTrue(request.parts[0].content.endswith(PROMPT["text"]))
        self.assertIsInstance(reply, ModelResponse)
        self.assertIsInstance(reply.parts[0], TextPart)
        self.assertEqual(reply.parts[0].content, ANSWER["text"])
        self.assertEqual(calls[1][1].history(), [])
        self.assertFalse(calls[1][1].think)

    async def test_stream_errors_keep_model_details_out_of_responses_and_logs(self):
        for error, expected in [
            (ModelHTTPError(400, "neutrino-2", body=SECRET), "fit this chat"),
            (ModelHTTPError(413, "neutrino-2", body=SECRET), "fit this chat"),
            (ModelHTTPError(500, "neutrino-2", body=SECRET), "could not finish"),
            (RuntimeError(SECRET), "stopped responding"),
        ]:
            with self.subTest(error_type=type(error).__name__):
                async def fail(agent, chat):
                    yield api.packet(text="Part one")
                    raise error

                logs = StringIO()
                with patch.object(api, "complete", fail), redirect_stdout(logs), redirect_stderr(logs):
                    response = await self.chat(PROMPT)
                self.assertEqual(response.status_code, 200)
                start, terminal = [json.loads(line) for line in response.text.splitlines()]
                self.assertEqual(start, {"text": "Part one"})
                self.assertIn(expected, terminal["error"])
                self.assertNotIn(SECRET, logs.getvalue() + response.text)
                self.assertFalse(api.app.state.slot.locked())
