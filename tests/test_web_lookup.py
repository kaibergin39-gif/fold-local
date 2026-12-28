"""Check the local process boundary without starting the web reader."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from assistant.web_fetch import RateLimited, WebError
from assistant.web_lookup import WebRequest, run_lookup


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
