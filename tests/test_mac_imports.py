"""Synthetic import responses only. Never invoke EventKit or request OS access."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx2
from fastapi import FastAPI, HTTPException

from assistant import connectors, mac_imports


class HelperSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_during_compilation_prevents_the_permission_request(self):
        job = mac_imports.Selection.model_validate_json(
            '{"source":"calendar","name":"Fixture","day":"2027-01-08","tab":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}'
        )
        request = SimpleNamespace(is_disconnected=AsyncMock(return_value=True))
        with patch.object(mac_imports, "_process", return_value=(0, b"")) as process, \
                patch.object(mac_imports.sys, "platform", "darwin"), \
                patch.object(mac_imports.platform, "mac_ver", return_value=("26",)):
            with self.assertRaises(HTTPException) as error:
                await mac_imports._read(job, request, connectors.Tab(touched=0))
            self.assertEqual(error.exception.status_code, 409)
            self.assertEqual(process.await_count, 1)
            self.assertEqual(process.await_args.args[0], "/usr/bin/swiftc")
            self.assertNotIn("Fixture", str(process.await_args))


class MacImportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(mac_imports, "_process", side_effect=AssertionError("No subprocess in tests")))
        self.reader = self.enterContext(patch.object(mac_imports, "_read", return_value=b'[{"start":600,"end":630}]'))
        self.app = FastAPI()
        self.app.include_router(connectors.router)
        self.app.include_router(mac_imports.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), trust_env=False, base_url="http://127.0.0.1",
        ))
        self.data = {"source": "calendar", "name": "Private sample", "day": "2027-01-08", "tab": "a"*32}

    async def review(self, **args):
        return await self.client.post("/api/connectors/mac/review", json={**self.data, **args})

    async def approve(self, ticket, **args):
        return await self.client.post("/api/connectors/mac/run", json={
            **self.data, "ticket": ticket, "decision": "once", "acknowledged": True, **args,
        })

    async def ticket(self, **args):
        response = await self.review(**args)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("Private", response.text)
        return response.json()["ticket"]

    async def test_only_exact_once_with_acknowledgement(self):
        for changed in (
            {"name": "Different"}, {"day": "2028-03-02"}, {"tab": "b"*32},
            {"source": "reminders"}, {"acknowledged": False},
        ):
            self.assertEqual((await self.approve(await self.ticket(), **changed)).status_code, 403)
        discarded = await self.ticket()
        self.assertEqual((await self.approve(discarded, decision="deny", acknowledged=False)).json(), {})
        self.assertEqual((await self.approve(discarded)).status_code, 403)
        self.reader.assert_not_awaited()
        ticket = await self.ticket()
        response = await self.approve(ticket)
        self.assertIn("10:00–10:30", response.json()["text"])
        self.assertNotIn("Private", response.text)
        self.assertEqual((await self.approve(ticket)).status_code, 403)
        self.reader.assert_awaited_once()

    async def test_reset_revokes_pending_mac_review_without_saving_import(self):
        token = await self.ticket()
        path = "/api/connectors/reset"
        await self.client.post(path, json={"tab": self.data["tab"]})
        self.assertEqual((await self.approve(token)).status_code, 403)
        self.reader.assert_not_awaited()

    async def test_no_arbitrary_code_or_automatic_grants(self):
        for invalid in (
            {"source": "notes"}, {"name": "/private"}, {"name": " "}, {"day": "1800-01-01"},
            {"listAll": True}, {"extra": "arbitrary command"},
        ):
            self.assertEqual((await self.review(**invalid)).status_code, 422)
        self.assertEqual((await self.approve(await self.ticket(), decision="remember")).status_code, 422)
        self.reader.assert_not_awaited()

    async def test_malformed_or_oversharing_result_is_rejected(self):
        self.reader.return_value = b'[{"start":0,"end":1439,"title":"private"}]'
        result = await self.approve(await self.ticket())
        self.assertEqual(result.status_code, 502)
        self.assertNotIn("private", result.text)

    async def test_reminders_return_due_titles_only(self):
        self.reader.return_value = b'{"titles":["Collect mock documents","Draft sample"],"more":true}'
        token = await self.ticket(source="reminders")
        result = await self.approve(token, source="reminders")
        self.assertIn("Collect mock documents", result.json()["text"])
        self.assertIn("only the first 20", result.json()["text"])
        snapshot = await self.client.post("/api/connectors/status", json={"tab": self.data["tab"]})
        self.assertEqual(snapshot.json(), {"activity": [], "grants": []})
