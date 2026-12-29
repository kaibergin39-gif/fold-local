"""Check the local process boundary without starting the web reader."""

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from assistant.web_fetch import RateLimited, WebError
from assistant.web_lookup import WebRequest, run_browser, run_lookup


class WebLookupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.job = WebRequest(kind="search", value="example terms")
        self.child = Mock(returncode=0, communicate=AsyncMock())
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec", return_value=self.child))

    async def test_only_reviewed_request_crosses_pipe(self):
        response = [{"url":"https://example.com/", "title":"Example", "text":"Example text"}]
        self.child.communicate.return_value = (json.dumps(response).encode(), None)
        with patch.dict("os.environ", {"PRIVATE_TOKEN":"confidential"}):
            sources = await run_lookup(self.job)
        self.assertEqual(sources[0].model_dump(), response[0])
        self.assertNotIn("confidential", str(self.spawn.call_args))
        self.assertNotIn(self.job.value, str(self.spawn.call_args))
        self.child.communicate.assert_awaited_once_with(self.job.model_dump_json().encode())
        self.child.kill.assert_not_called()

    async def test_malformed_or_unsafe_response_is_not_reflected(self):
        for bad in (b"secret", b'[{"url":"file:///secret","title":"local","text":"file"}]', b"[]"):
            self.child.communicate.return_value = (bad, None)
            with self.assertRaises(WebError) as err:
                await run_lookup(self.job)
            self.assertNotIn("secret", str(err.exception))

    async def test_rate_limit_survives_the_disposable_worker_boundary(self):
        self.child.communicate.return_value = (b'{"error":"Limited","rate_limited":true}', None)
        with self.assertRaises(RateLimited):
            await run_lookup(self.job)

    async def test_cancel_stops_and_reaps_worker(self):
        pending = asyncio.Event()
        async def communicate(data=None):
            if data:
                pending.set()
                await asyncio.Event().wait()
            return b"", None

        self.child.returncode = None
        self.child.communicate.side_effect = communicate
        task = asyncio.create_task(run_lookup(self.job))
        await asyncio.wait_for(pending.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.child.kill.assert_called_once_with()
        self.assertEqual(self.child.communicate.await_count, 2)


class BrowserLookupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.job = WebRequest(kind="page", value="https://example.org/catalogue", browser="navigate",
                              focus="Compare warranty lengths")
        self.child = Mock(returncode=0, communicate=AsyncMock())
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec", return_value=self.child))
        self.source = {"url": self.job.value, "title": "Catalogue", "text": "Terms", "browser": "navigate"}

    async def test_invalid_combinations_do_not_start_browser(self):
        for changes in ({"kind":"search", "value":"terms"}, {"browser":"static"}, {"browser":"render"},
                        {"focus":""}, {"focus":"file:///tmp/a"}, {"focus":"a"*181}, {"focus":"a\nb"},
                        {"value":"https://127.0.0.1/"}, {"browser":"auto"}, {"script":"code"}):
            with self.subTest(changes), self.assertRaises(ValueError):
                WebRequest(**(self.job.model_dump() | changes))
        for extra in (-1, 3, True):
            with self.assertRaises(WebError):
                await run_browser(self.job, extra_pages=extra)
        self.spawn.assert_not_called()

    async def test_only_approved_input_crosses_stdin_and_profile_is_temporary(self):
        data = {"sources":[self.source], "attempts":2}
        self.child.communicate.return_value = (json.dumps(data).encode(), None)
        with patch.dict("os.environ", {"PRIVATE_TOKEN":"confidential"}):
            hits, attempts = await run_browser(self.job, extra_pages=1)
        self.assertEqual((len(hits), attempts), (1, 2))
        self.assertTrue(self.spawn.call_args.kwargs["start_new_session"])
        self.assertEqual(self.spawn.call_args.args[-1], "2")
        self.assertNotIn("confidential", str(self.spawn.call_args))
        self.assertNotIn(self.job.value, str(self.spawn.call_args))
        self.assertNotIn(self.job.focus, str(self.spawn.call_args))
        self.assertFalse(Path(self.spawn.call_args.kwargs["env"]["HOME"]).exists())
        self.child.communicate.assert_awaited_once_with(self.job.model_dump_json().encode())

    async def test_worker_must_respect_budget_origin_and_unique_pages(self):
        for sources, attempts in (([self.source], 3), ([self.source, self.source], 2),
                                  ([self.source | {"browser": "static"}], 1),
                                  ([self.source | {"url":"https://other.example/"}], 1)):
            data = {"sources": sources, "attempts": attempts}
            self.child.communicate.return_value = (json.dumps(data).encode(), None)
            with self.assertRaisesRegex(WebError, "unexpected sources"):
                await run_browser(self.job, extra_pages=1)

    async def test_cancel_reaps_worker_and_cleans_profile(self):
        started = asyncio.Event()
        async def communicate(data=None):
            if data:
                started.set()
                await asyncio.Event().wait()
            return b"", None
        self.child.communicate.side_effect = communicate
        self.child.returncode = None
        task = asyncio.create_task(run_browser(self.job))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.child.terminate.assert_called_once()
        self.assertFalse(Path(self.spawn.call_args.kwargs["env"]["HOME"]).exists())
