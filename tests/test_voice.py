"""Private speech handling with isolated workers. Optional synthetic local smoke test."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from fastapi import FastAPI
import httpx2

from assistant import voice
from assistant.api import app as fold
from assistant.voice_weights import verified

AUDIO = b"\x00\x01" * 8000
PATH = "/api/voice/transcribe"
HEADERS = {"content-type": "application/octet-stream", "x-fold": "1"}
SECRET = "Audio from my private diary"


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(voice.router)
        self.app.state.slot = asyncio.Lock()
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            base_url="http://127.0.0.1:8765", transport=httpx2.ASGITransport(app=self.app), trust_env=False,
        ))
        self.installed = self.enterContext(patch.object(voice, "installed", return_value=True))
        self.worker = self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=AssertionError))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    async def test_real_app_rejects_cross_origin_and_unmarked_requests(self):
        async with httpx2.AsyncClient(
                base_url="http://127.0.0.1:8765", transport=httpx2.ASGITransport(app=fold), trust_env=False,
        ) as client:
            response = await client.get("/api/voice/status")
            self.assertEqual(response.status_code, 200)
            self.assertIn("microphone=(self)", response.headers["permissions-policy"])
            self.assertEqual(response.headers["cache-control"], "no-store")
            for headers in ({}, {**HEADERS, "origin": "https://example.test"}, {**HEADERS, "host": "localhost"}):
                reply = await client.post(PATH, headers=headers, content=AUDIO)
                self.assertEqual(reply.status_code, 403)
        self.worker.assert_not_called()

    async def test_unavailable_reports_installation_without_downloading(self):
        self.installed.return_value = False
        self.assertEqual((await self.client.get("/api/voice/status")).json(), {"installed": False})
        response = await self.client.post(PATH, headers=HEADERS, content=AUDIO)
        self.assertEqual(response.status_code, 503)
        self.assertIn("Install Voice.command", response.text)
        self.worker.assert_not_called()

    async def test_input_validation_before_process_creation(self):
        for headers, data in [
            ({}, AUDIO), ({**HEADERS, "x-voice-language": SECRET}, AUDIO),
            (HEADERS, b""), (HEADERS, AUDIO + b"\0"),
            ({**HEADERS, "content-type": "text/plain"}, SECRET.encode()),
        ]:
            response = await self.client.post(PATH, headers=headers, content=data)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(SECRET, response.text)
        with patch.object(voice, "MAX_SECONDS", 1):
            response = await self.client.post(PATH, headers=HEADERS, content=AUDIO * 3)
            self.assertEqual(response.status_code, 413)
        self.worker.assert_not_called()

    async def test_stream_clamps_times_and_never_uses_user_supplied_paths(self):
        class Process:
            returncode = 0

            def __init__(self):
                self.stdout = asyncio.StreamReader()
                self.stdout.feed_data(b'{"start":10, "end":600, "text":"Hello"}\n')
                self.stdout.feed_data(b'{"start":600, "end":760, "text":"Padded"}\n')
                self.stdout.feed_eof()
                self.stdin = self
                self.input = b""

            async def wait(self):
                return 0

            def write(self, data):
                self.input += data

            async def drain(self):
                pass

            def close(self):
                pass

        proc = Process()
        self.worker.side_effect = None
        self.worker.return_value = proc
        response = await self.client.post(PATH, headers={**HEADERS, "x-voice-language": "de"}, content=AUDIO)
        self.assertEqual(response.status_code, 200)
        events = [json.loads(e) for e in response.text.splitlines()]
        self.assertEqual(events[1:], [{"segment": {"start": 10, "end": 500, "text": "Hello"}}, {"done": True}])
        self.assertEqual(self.worker.call_args.args[-1], "de")
        self.assertEqual(self.worker.call_args.kwargs["env"], {})
        self.assertEqual(proc.input, AUDIO)
        self.assertFalse(self.app.state.slot.locked())

    async def test_error_does_not_leak_private_text_and_releases_gpu(self):
        self.worker.side_effect = OSError(SECRET)
        response = await self.client.post(PATH, headers=HEADERS, content=AUDIO)
        self.assertIn("error", response.text)
        self.assertNotIn(SECRET, response.text)
        self.assertFalse(self.app.state.slot.locked())

    async def test_cancel_reaps_native_process(self):
        class Process:
            returncode = None
            killed = waited = False

            def __init__(self):
                self.stdout = asyncio.StreamReader()
                self.stdout.feed_data(b'{"start":10, "end":100, "text":"Hello"}\n')
                self.stdin = self

            def write(self, data):
                pass

            def close(self):
                pass

            async def drain(self):
                pass

            def kill(self):
                self.killed = True

            async def communicate(self):
                self.waited = True

        proc = Process()
        self.worker.side_effect = None
        self.worker.return_value = proc
        events = voice.decode(AUDIO, "auto")
        await anext(events)
        await events.aclose()
        self.assertTrue(proc.killed and proc.waited)

    def test_partial_download_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voice.bin"
            self.assertFalse(verified(path))
            path.write_bytes(b"partial")
            self.assertFalse(verified(path))


class SpeechSmoke(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.environ.get("FOLD_TEST_VOICE") == "1", "Requires Whisper weights and macOS say")
    async def test_synthetic_speech_in_native_worker(self):
        self.assertTrue(voice.installed())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "speech.wav"
            say = await asyncio.create_subprocess_exec(
                "/usr/bin/say", "-v", "Samantha", "-o", str(path),
                "--file-format=WAVE", "--data-format=LEI16@16000",
                "The team meeting starts at ten on Friday. Alex will send the updated budget by Tuesday.",
            )
            self.assertEqual(await say.wait(), 0)
            with wave.open(str(path)) as clip:
                pcm = clip.readframes(clip.getnframes())
        events = [json.loads(line)["segment"] async for line in voice.decode(pcm, "auto")]
        text = " ".join(s["text"] for s in events)
        self.assertIn("Friday", text)
        self.assertIn("Tuesday", text)
        self.assertIn("budget", text.lower())
        self.assertGreater(events[-1]["end"], 1000)
        self.assertEqual([line async for line in voice.decode(bytes(32000), "auto")], [])
