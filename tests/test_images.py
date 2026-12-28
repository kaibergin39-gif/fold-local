"""Offline tests for image validation and sharing the device with the text model."""

import asyncio
import json
import unittest
from contextlib import AsyncExitStack, asynccontextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from pydantic import ValidationError

from assistant import api, images


ORIGIN = "http://127.0.0.1:8765"
HEADERS = {"Origin": ORIGIN, "X-Fold": "1"}
JOB = {"prompt": "Confidential concept art", "reference": "cHJpdmF0ZSByZWZlcmVuY2U=", "seed": 0}
PROGRESS = {"progress": {"label": "Rendering image", "step": 1, "total": 16}}
RESULT = {"image": {"png": "c25hcHNob3Q=", "seed": 0, "width": 512, "height": 512}}


class ImageRequestTests(unittest.TestCase):
    def test_defaults_and_random_seed(self):
        with patch.object(images.secrets, "randbits", return_value=123) as seed:
            job = images.ImageRequest(prompt="  A forest  ").job()
        seed.assert_called_once_with(32)
        self.assertEqual(job, {
            "prompt": "A forest", "reference": None, "width": 512, "height": 512, "seed": 123,
        })

    def test_sizes_and_seed_boundaries(self):
        for size, shape, seed, width, height in [
            ("draft", "landscape", 0, 640, 416),
            ("standard", "portrait", 42, 640, 960),
            ("large", "square", 2**32 - 1, 1024, 1024),
        ]:
            with self.subTest(size=size):
                job = images.ImageRequest(**{**JOB, "seed": seed}, size=size, shape=shape).job()
                self.assertEqual(job, {**JOB, "seed": seed, "width": width, "height": height})

    def test_strict_request_limits(self):
        for field, value in [
            ("prompt", " \n "), ("prompt", "a" * 1601), ("prompt", 10),
            ("shape", "triangle"), ("size", "huge"), ("width", 9999),
            ("seed", -1), ("seed", 2**32), ("seed", True), ("seed", "0"), ("seed", 1.5),
            ("reference", "short"), ("reference", "a" * 6_990_509),
        ]:
            with self.subTest(field=field), self.assertRaises(ValidationError):
                images.ImageRequest.model_validate({**JOB, field: value})


class ImageApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # ASGITransport skips lifespan. Exercise the real start_text() with a
        # fake model context so we can check the order of release and restart.
        self.events = []
        stack = await self.enterAsyncContext(AsyncExitStack())
        self.old = SimpleNamespace(state="ready")
        self.state = SimpleNamespace(stack=stack, slot=asyncio.Lock(), model=self.old, agent=object(), stopping=False)
        self.enterContext(patch.object(api.app, "state", self.state))
        stack.callback(self.record, "pause")
        self.new = SimpleNamespace(state="loading", running=self.running)
        self.model = self.enterContext(patch.object(api, "LocalModel", return_value=self.new))
        self.agent = self.enterContext(patch.object(api, "build_agent", return_value=object()))
        self.snapshot = self.enterContext(patch.object(images, "snapshot"))
        self.render = self.enterContext(patch.object(api, "render", side_effect=self.worker))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            base_url=ORIGIN, transport=httpx2.ASGITransport(app=api.app), trust_env=False,
        ))

    def record(self, action):
        self.events.append((action, self.state.model.state, self.state.slot.locked()))

    @asynccontextmanager
    async def running(self):
        self.record("restart")
        self.new.state = "ready"
        yield self.new

    async def worker(self, job):
        self.record("render")
        try:
            yield PROGRESS
            yield RESULT
        finally:
            self.record("release")

    def assert_restored(self):
        self.assertEqual(self.events, [
            ("pause", "rendering", True),
            ("render", "rendering", True),
            ("release", "rendering", True),
            ("restart", "loading", True),
        ])
        self.model.assert_called_once_with()
        self.agent.assert_called_once_with(self.new)
        self.assertIs(self.state.agent, self.agent.return_value)
        self.assertIs(self.state.model, self.new)
        self.assertEqual(self.state.model.state, "ready")
        self.assertFalse(self.state.slot.locked())

    def assert_private(self, text):
        self.assertNotIn(JOB["prompt"], text)
        self.assertNotIn(JOB["reference"], text)

    async def post(self):
        return await self.client.post("/api/image", json=JOB, headers=HEADERS)

    async def test_privacy_and_validation_precede_weight_check(self):
        for headers in [
            {}, {**HEADERS, "Host": "example.org"}, {**HEADERS, "Origin": "https://example.org"},
        ]:
            response = await self.client.post("/api/image", json=JOB, headers=headers)
            self.assertEqual(response.status_code, 403)
            self.assert_private(response.text)
        for body in [JOB["prompt"], json.dumps({**JOB, "seed": -2}), json.dumps({**JOB, "url": "x"})]:
            response = await self.client.post("/api/image", content=body, headers=HEADERS)
            self.assertEqual(response.status_code, 422)
            self.assert_private(response.text)
        response = await self.client.post("/api/image", content=b"x" * (7 * 1024 * 1024 + 1), headers=HEADERS)
        self.assertEqual(response.status_code, 413)
        self.snapshot.assert_not_called()
        self.render.assert_not_called()
        self.assertEqual(self.events, [])

    async def test_missing_or_damaged_weights_leave_text_running(self):
        for error in (FileNotFoundError(), ValueError()):
            self.snapshot.side_effect = error
            status = await self.client.get("/api/image/status")
            self.assertEqual(status.json(), {"installed": False})
            response = await self.post()
            self.assertEqual(response.status_code, 503)
            self.assertIn("Install Images.command", response.text)
            self.assert_private(response.text)
        self.assertTrue(all(not call.kwargs.get("download") for call in self.snapshot.call_args_list))
        self.render.assert_not_called()
        self.assertEqual(self.events, [])
        self.assertEqual(self.old.state, "ready")

    async def test_contention_fails_without_queueing_or_pausing(self):
        async with asyncio.timeout(2):
            async with self.state.slot:
                self.assertEqual((await self.post()).status_code, 409)
            for state in ("loading", "rendering", "error"):
                self.old.state = state
                self.assertEqual((await self.post()).status_code, 409)
        self.render.assert_not_called()
        self.assertEqual(self.events, [])

    async def test_success_streams_result_and_restores_chat(self):
        self.assertEqual((await self.client.get("/api/image/status")).json(), {"installed": True})
        response = await self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("application/x-ndjson", response.headers["content-type"])
        self.assertIn("img-src 'self' blob:", response.headers["content-security-policy"])
        self.assert_private(response.text)
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[-3:], [PROGRESS, RESULT, {"done": True}])
        self.render.assert_called_once_with(images.ImageRequest(**JOB))
        self.assert_restored()

    async def test_worker_error_is_terminal_and_restores_chat(self):
        async def rejected(job):
            self.record("render")
            try:
                yield {"error": "Choose a still image."}
                yield RESULT
            finally:
                self.record("release")

        self.render.side_effect = rejected
        response = await self.post()
        self.assertEqual(json.loads(response.text.splitlines()[-1]), {"error": "Choose a still image."})
        self.assertNotIn('"image"', response.text)
        self.assert_restored()

    async def test_worker_exception_redacts_request_and_restores_chat(self):
        async def crashed(job):
            self.record("render")
            try:
                yield PROGRESS
                raise RuntimeError(str(JOB))
            finally:
                self.record("release")

        self.render.side_effect = crashed
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            response = await self.post()
        self.assert_private(logs.getvalue() + response.text)
        self.assertIn("error", json.loads(response.text.splitlines()[-1]))
        self.assert_restored()

    async def test_client_closes_stream_mid_render(self):
        stream = api.generate_image(images.ImageRequest(**JOB))
        async for part in stream:
            if json.loads(part) == PROGRESS:
                break
        await stream.aclose()
        self.assert_restored()

    async def test_shutdown_waits_for_image_worker_without_restarting_chat(self):
        # Simulate Uvicorn starting lifespan shutdown while a response is
        # blocked sending a progress event, then cancelling the HTTP task.
        started = asyncio.Event()
        sending = asyncio.Event()
        shutting_down = asyncio.Event()

        async def service():
            async with api.lifespan(api.app):
                started.set()
                await sending.wait()
                shutting_down.set()

        async def send(message):
            if message.get("body") and json.loads(message["body"]) == PROGRESS:
                sending.set()
                await asyncio.Event().wait()

        async with asyncio.timeout(2):
            lifespan = asyncio.create_task(service())
            await started.wait()
            stream = api.DeviceStream(api.generate_image(images.ImageRequest(**JOB)))
            request = asyncio.create_task(stream.stream_response(send))
            await shutting_down.wait()
            self.assertTrue(self.state.stopping)
            self.assertFalse(lifespan.done())
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
            await lifespan

        self.assertEqual(self.events, [
            ("restart", "loading", False),
            ("render", "rendering", True),
            ("release", "rendering", True),
        ])
        self.assertFalse(self.state.slot.locked())
        self.model.assert_called_once_with()

    async def test_cancellation_while_waiting_for_worker_restores_chat(self):
        started = asyncio.Event()

        async def blocked(job):
            self.record("render")
            try:
                started.set()
                await asyncio.Event().wait()
                yield RESULT
            finally:
                self.record("release")

        async def consume():
            return [part async for part in api.generate_image(images.ImageRequest(**JOB))]

        self.render.side_effect = blocked
        task = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assert_restored()
