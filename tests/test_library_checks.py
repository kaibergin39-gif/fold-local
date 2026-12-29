"""Research connector tests with synthetic metadata and in-memory HTTP responses only."""

import io
import json
import sys
import unittest
from contextlib import contextmanager
from http.client import HTTPResponse
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
from fastapi import FastAPI, HTTPException

from assistant import library_checks as library
from assistant import reference_worker as worker
from assistant.connector_reads import run_reader


TAB = "a" * 32
DOI = "10.1234/EXAMPLE"
LOOKUP = {"tab": TAB, "dois": [DOI]}
EXAMPLE = {
    "title": ["How focus changes"], "DOI": DOI, "author": [{"family": "Example"}],
    "issued": {"date-parts": [[2026, 9]]}, "container-title": ["Example Journal"],
    "abstract": "private text", "URL": "https://private.invalid/", "note": "private text",
}


@contextmanager
def mock_response(job, data, status=200):
    body = json.dumps(data).encode()
    stream = io.BytesIO(
        f"HTTP/1.1 {status} Status\r\nContent-Type: application/json\r\n"
        "Location: https://example.invalid/\r\n\r\n".encode() + body
    )
    sock = MagicMock()
    sock.makefile.return_value = stream
    reply = HTTPResponse(sock)
    reply.begin()
    with patch.object(worker, "_PinnedHTTPS") as remote, patch("http.client.HTTPConnection") as local:
        target = local if isinstance(job, worker.Search) else remote
        target.return_value.getresponse.return_value = reply
        yield worker.read(job), target
        (remote if target is local else local).assert_not_called()
        target.return_value.request.assert_called_once()


class TransportTests(unittest.TestCase):
    def test_only_loopback_and_no_notes_even_when_returned(self):
        item = {"key": "ABCD1234", "data": {
            "date": "January 1925", "title": "Sample", "creators": [{"lastName": "Smith"}],
            "DOI": DOI, "notes": "private text", "url": "https://private.invalid/",
        }}
        job = worker.Search(query="Sample&limit=1000")
        with mock_response(job, [item, {"itemType": "note", "title": "private text"}]) as (result, conn):
            conn.assert_called_once_with("127.0.0.1", 23119, timeout=3)
            method, target = conn.return_value.request.call_args.args
            self.assertEqual(method, "GET")
            self.assertIn("/api/users/0/items/top?q=Sample%26limit%3D1000", target)
            self.assertIn("&limit=10&", target)
            self.assertEqual(len(result.items), 1)
            self.assertEqual(result.items[0].year, "1925")
            self.assertEqual(result.items[0].key, "ABCD1234")
            self.assertNotIn("private", result.model_dump_json())

    def test_no_redirects_no_mismatched_metadata(self):
        job = worker.Lookup(doi=DOI)
        for data, code, status in (
            ({}, 302, "unavailable"), ({}, 404, "missing"), ({}, 429, "limited"),
            ({"message": {**EXAMPLE, "DOI": "10.9876/another"}}, 200, "unavailable"),
        ):
            with mock_response(job, data, code) as (result, conn):
                self.assertEqual(result.status, status)
                self.assertFalse(result.items)
        with mock_response(worker.Search(query="example"), {}, 302) as (result, conn):
            self.assertEqual(result.status, "unavailable")

    def test_only_doi_sent_and_record_bounded(self):
        update = {"message": {**EXAMPLE, "update-to": [{"DOI": "private"}]}}
        with mock_response(worker.Lookup(doi=DOI), update) as (result, conn):
            self.assertEqual(conn.call_args.args, ("api.crossref.org", 443))
            call = conn.return_value.request.call_args
            self.assertEqual(call.args, ("GET", "/works/10.1234/EXAMPLE"))
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertNotIn("private", result.model_dump_json())
            self.assertTrue(result.items[0].updates)
            self.assertEqual(result.items[0].venue, "Example Journal")


class LibraryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(library.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), trust_env=False,
            base_url="http://127.0.0.1/api/connectors/research/",
        ))
        self.reader = self.enterContext(patch.object(library, "run_reader"))

    async def test_local_import_only_returns_bibliographic_fields(self):
        r = await self.client.post("import", json=[EXAMPLE])
        self.assertEqual(r.status_code, 200)
        result = r.json()["items"][0]
        self.assertEqual(result["authors"], "Example")
        self.assertEqual(result["year"], "2026")
        self.assertEqual(result["doi"], DOI)
        self.assertNotIn("private", r.text)
        self.assertEqual((await self.client.post("import", json=[EXAMPLE]*101)).status_code, 422)
        self.assertEqual((await self.client.post("import", content=b"a"*(1024**2+1))).status_code, 413)
        self.reader.assert_not_awaited()

    async def test_offline_zotero_error_does_not_contact_cloud(self):
        self.reader.return_value = worker.Result(status="unavailable")
        r = await self.client.post("zotero", json={"query": "private text"})
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("private", r.text)
        self.reader.assert_awaited_once()
        self.assertIsInstance(self.reader.call_args.args[1], worker.Search)
        r = await self.client.post("zotero", json={"query": "private text", "url": "private"})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("private", r.text)

    async def test_reject_invalid_oversized_and_unreviewed_requests(self):
        for dois in [[DOI, DOI.lower()], [], [DOI + str(n) for n in range(6)],
                     ["10.3333/../test"], ["10.3333/x?private"], ["10.3333/x\n"], ["my private text"]]:
            r = await self.client.post("review", json={"tab": TAB, "dois": dois})
            self.assertEqual(r.status_code, 422, r.text)
            self.assertNotIn("private", r.text)
        self.assertEqual((await self.client.post("crossref", json={**LOOKUP, "ticket": "a"*48})).status_code, 403)
        self.assertEqual((await self.client.post("review", json={**LOOKUP, "text": "private text"})).status_code, 422)
        ticket = (await self.client.post("review", json=LOOKUP)).json()["ticket"]
        for delta in [{"tab": "c"*32}, {"dois": [DOI+"2"]}, {}]:
            r = await self.client.post("crossref", json={**LOOKUP, "ticket": ticket, **delta})
            self.assertEqual(r.status_code, 403)
        self.reader.assert_not_awaited()

    async def test_review_matches_one_spent_lookup_without_library_data(self):
        preview = await self.client.post("review", json=LOOKUP)
        self.assertEqual(preview.json()["urls"], ["https://api.crossref.org/works/10.1234/EXAMPLE"])
        self.assertNotIn(DOI, repr(self.app.state.read_reviews))
        self.reader.assert_not_awaited()
        self.reader.return_value = worker.Result(status="ok", items=[worker.reference(EXAMPLE)])
        consent = {**LOOKUP, "ticket": preview.json()["ticket"]}
        record = (await self.client.post("crossref", json=consent)).json()["records"][0]
        self.assertEqual(record["item"]["title"], "How focus changes")
        self.assertEqual((await self.client.post("crossref", json=consent)).status_code, 403)
        self.reader.assert_awaited_once()
        self.assertEqual(self.reader.call_args.args[1].model_dump(), {"doi": DOI})

    async def test_stop_on_rate_limit(self):
        batch = {"tab": TAB, "dois": [DOI, DOI+"2"]}
        consent = (await self.client.post("review", json=batch)).json()
        self.reader.return_value = worker.Result(status="limited")
        result = (await self.client.post("crossref", json={**batch, "ticket": consent["ticket"]})).json()
        self.assertEqual([r["status"] for r in result["records"]], ["limited", "skipped"])
        self.reader.assert_awaited_once()

    async def test_disposable_worker_does_not_inherit_environment_or_put_input_in_arguments(self):
        child = MagicMock(returncode=0)
        child.communicate = AsyncMock(return_value=(b'{"status":"ok","items":[]}', None))
        with patch("asyncio.create_subprocess_exec", return_value=child) as spawn:
            await run_reader(library._WORKER, worker.Lookup(doi=DOI), worker.Result)
            self.assertEqual(spawn.call_args.args, (sys.executable, "-I", "-B", str(library._WORKER.resolve())))
            self.assertEqual(spawn.call_args.kwargs["env"], {})
            self.assertEqual(json.loads(child.communicate.call_args.args[0]), {"doi": DOI})
            child.communicate.return_value = (b"private", None)
            with self.assertRaises(HTTPException) as err:
                await run_reader(library._WORKER, worker.Lookup(doi=DOI), worker.Result)
            self.assertEqual(err.exception.status_code, 502)
