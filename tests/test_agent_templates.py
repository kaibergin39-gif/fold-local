"""Use temporary vaults, synthetic workflow graphs and an in-process client."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2

from assistant import agent_templates, api
from assistant.vault import Archive, Vault

SECRET = "Synthetic workflow test passphrase"
MARKER = "Sample-private-instructions-A31"
FLOW = {"id": "", "name": "Friday update", "graph": '{"nodes":[{"prompt":"' + MARKER + '"}],"edges":[]}'}


class TemplateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.fold"
        self.vault = Vault(self.path)
        self.addCleanup(self.vault.lock)
        self.enterContext(patch.object(api.app, "state", SimpleNamespace(vault=self.vault)))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app), base_url="http://127.0.0.1:8765/api/",
            headers={"x-fold": "1"}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.token = await self.vault.unlock(SECRET, True)

    async def call(self, op, status=200, **data):
        response = await self.client.post("agent/templates", json={"op": op, **data},
                                          headers={"x-fold-session": self.token})
        self.assertEqual(response.status_code, status, response.text[:100])
        self.assertEqual(response.headers["cache-control"], "no-store")
        if status != 200:
            self.assertNotIn(MARKER, response.text)
        return response.json()

    async def test_archive_round_trip_and_isolation(self):
        legacy = Archive.model_validate_json('{"projects":[{"name":"Existing"}]}')
        self.assertEqual(legacy.agent_templates, [])
        self.assertNotIn("agent_templates", legacy.model_dump())
        self.assertEqual(await self.call("list"), {"flows": []})
        first = (await self.call("save", flow=FLOW))["flow"]
        self.assertRegex(first["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(first, {**FLOW, "id": first["id"]})
        self.assertNotIn(MARKER.encode(), self.path.read_bytes())
        self.assertNotIn(first["name"].encode(), self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.vault.lock()
        await self.call("list", 401)
        unlock = await self.client.post("projects/unlock", json={"create": False, "passphrase": SECRET})
        self.assertNotIn(MARKER, unlock.text)
        self.assertNotIn(first["name"], unlock.text)
        self.token = unlock.json()["token"]
        expires = self.vault.sessions[self.token]
        self.assertEqual(await self.call("list"), {"flows": [first]})
        self.assertEqual(expires, self.vault.sessions[self.token])
        renamed = {**first, "name": "Monday update", "graph": '{"nodes":[],"edges":[]}'}
        self.assertEqual((await self.call("save", flow=renamed))["flow"], renamed)
        self.assertEqual(await self.call("list"), {"flows": [renamed]})
        self.assertEqual(await self.call("delete", id=first["id"]), {"ok": True})
        await self.call("save", 404, flow=first)
        await self.call("delete", 404, id=first["id"])
        self.vault.lock()
        self.token = await self.vault.unlock(SECRET, False)
        self.assertEqual(await self.call("list"), {"flows": []})
        self.assertNotIn("agent_templates", self.vault.data.model_dump())

    async def test_session_and_request_guards(self):
        blocked = await self.client.post("agent/templates", json={"op": "list"},
                                         headers={"x-fold": "0", "x-fold-session": self.token})
        self.assertEqual(blocked.status_code, 403)
        self.vault.sessions[self.token] = 0
        await self.call("list", 401)
        self.assertIsNone(self.vault.data)
        await self.call("save", 401, flow=FLOW)
        await self.call("delete", 401, id="a" * 32)
        self.token = ""
        await self.call("list", 401)

    async def test_invalid_data_and_graph_byte_budget(self):
        for invalid in [{"name": " "}, {"name": "a" * 81}, {"name": "bad\x00name"},
                        {"id": "../fake"}, {"graph": True}, {"extra": True}, {"graph": "[]"},
                        {"graph": "{broken"}, {"graph": '{"value":NaN}'}, {"graph": "[" * 5000}]:
            with self.subTest(field=next(iter(invalid))):
                await self.call("save", 422, flow={**FLOW, **invalid})
        await self.call("delete", 422, id="")
        await self.call("list", 422, id=FLOW["id"])
        await self.call("save", 413, flow={**FLOW, "graph": "a" * 500_000})
        graph = '{"x":"' + "é" * ((agent_templates.MAX_GRAPH_BYTES - 8) // 2) + '"}'
        self.assertEqual(len(graph.encode()), agent_templates.MAX_GRAPH_BYTES)
        await self.call("save", 413, flow={**FLOW, "graph": graph + " "})
        self.assertEqual(await self.call("list"), {"flows": []})
        await self.call("save", flow={**FLOW, "graph": graph})

    async def test_conflicts_and_failed_changes_are_atomic(self):
        first = (await self.call("save", flow=FLOW))["flow"]
        await self.call("save", 409, flow={**FLOW, "name": " FRIDAY Update "})
        with patch.object(agent_templates, "MAX_SAVED", 1):
            await self.call("save", 422, flow={**FLOW, "name": "Another"})
            first = (await self.call("save", flow={**first, "name": "Renamed"}))["flow"]
        second = (await self.call("save", flow=FLOW))["flow"]
        await self.call("save", 409, flow={**first, "name": second["name"]})
        with patch("assistant.vault.save", side_effect=OSError):
            await self.call("save", 503, flow={**first, "name": "Replacement"})
            await self.call("delete", 503, id=first["id"])
        self.assertEqual(await self.call("list"), {"flows": [second, first]})
