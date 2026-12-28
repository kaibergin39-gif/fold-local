"""Reviewed actions and schedule recovery use a temporary, encrypted vault."""
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2

from assistant import api
from assistant.schedules import tick
from assistant.vault import Archive, Vault

ROW = {"task": "Send the plan", "owner": "Jo", "due": "Friday", "slot": 2,
       "source": "Jo will send the plan by Friday."}
REVIEW = {"name": "Planning notes", "revision": "turn-123", "rows": [ROW]}


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.fold"
        self.vault = Vault(path)
        self.state = SimpleNamespace(vault=self.vault, slot=asyncio.Lock(), stopping=False,
                                     model=SimpleNamespace(state="ready"), agent=None)
        self.enterContext(patch.object(api.app, "state", self.state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app), base_url="http://127.0.0.1:8765/api/projects/",
            headers={"X-Fold": "1"}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        await self.unlock(create=True)
        self.pid = ""
        self.pid = (await self.command("new", name="Studio"))["projects"][0]["id"]

    async def asyncTearDown(self):
        self.vault.lock()

    async def unlock(self, create=False):
        result = await self.client.post("unlock", json={"create": create, "passphrase": "test vault secret"})
        self.assertEqual(result.status_code, 200)
        self.client.headers["x-fold-session"] = result.json()["token"]
        return result.json()

    async def command(self, op, status=200, **args):
        result = await self.client.post("manage", json={"op": op, "project": self.pid, **args})
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    async def test_memory_types_and_legacy_defaults(self):
        old = Archive.model_validate({"projects": [{"name": "Before", "items": [
            {"name": "Old note", "kind": "memory", "text": "Short paragraphs"}]}]}).projects[0]
        self.assertFalse(old.commitments)
        self.assertEqual(old.items[0].memory_type, "fact")
        self.assertFalse(old.items[0].requires_memory)
        result = await self.command("add", name="Length", text="Short paragraphs", memory_type="style")
        item = result["projects"][0]["items"][0]
        self.assertEqual(item["memory_type"], "style")
        await self.command("edit", item=item["id"], name="Length", text="Short paragraphs", memory_type="reference")
        await self.command("add", kind="chat", name="Chat", text="private answer", requires_memory=True)
        await self.command("add", kind="chat", name="Chat", text="ordinary answer")
        await self.command("add", name="Bad", text="bad", memory_type="invented", status=422)
        await self.command("lock")
        items = (await self.unlock())["projects"][0]["items"]
        self.assertEqual(items[2]["memory_type"], "reference")
        self.assertFalse(items[0]["requires_memory"])
        self.assertTrue(items[1]["requires_memory"])
        choices = (await self.command("choices"))["projects"][0]
        self.assertEqual(choices["files"], 1)
        self.assertEqual(choices["memories"], 1)  # Only the protected snapshot is eligible.

    async def test_review_is_atomic_and_edits_preserve_provenance(self):
        await self.command("commitments", **{**REVIEW, "rows": [ROW, ROW]}, status=409)
        await self.command("commitments", **{**REVIEW, "rows": [{**ROW, "task": " "}]}, status=422)
        result = await self.command("commitments", **REVIEW)
        self.assertEqual(len(result["projects"][0]["commitments"]), 1)
        task = result["projects"][0]["commitments"][0]
        self.assertFalse(result["projects"][0]["schedules"])
        await self.command("commitments", **REVIEW, status=409)
        args = {"item": task["id"], "version": task["version"]}
        fields = {"task": "Send the final plan", "due": "5 March", "owner": "Alex"}
        await self.command("change_action", **args, fields={**fields, "source": "Fake"}, status=422)
        await self.command("remind", **args, due=time.time()-60, status=422)
        await self.command("remind", **args, due=time.time()+180)
        await self.command("remind", **args, due=time.time()+360, status=409)
        await self.command("change_action", **args, fields=fields)
        await self.command("change_action", **args, fields=fields, status=409)
        await self.command("lock")
        self.assertNotIn(ROW["source"].encode(), self.vault.path.read_bytes())
        await self.command("list", status=401)
        project = (await self.unlock())["projects"][0]
        saved = project["commitments"][0]
        self.assertEqual(saved["source"], ROW["source"])
        self.assertEqual(saved["revision"], REVIEW["revision"])
        self.assertEqual(saved["title"], REVIEW["name"])
        self.assertEqual(saved["task"], fields["task"])
        self.assertEqual(saved["owner"], fields["owner"])
        self.assertEqual(saved["due"], fields["due"])
        self.assertEqual(project["schedules"][0]["name"], fields["task"])
        args["version"] = saved["version"]
        result = await self.command("change_action", **args, fields={**fields, "completed": True})
        self.assertFalse(result["projects"][0]["schedules"])
        done = result["projects"][0]["commitments"][0]
        self.assertTrue(done["completed"])
        await self.command("remind", item=done["id"], version=done["version"], due=time.time()+360, status=422)

    async def test_delete_cancels_only_its_linked_reminder(self):
        task = (await self.command("commitments", **REVIEW))["projects"][0]["commitments"][0]
        args = {"item": task["id"], "version": task["version"]}
        await self.command("schedule", name="Independent", kind="reminder", text="Another one", due=time.time()+60)
        await self.command("remind", **args, due=time.time()+360)
        other = (await self.command("new", name="Other"))["projects"][0]
        self.assertFalse(other["commitments"])
        await self.command("remove_action", **args, project=other["id"], status=404)
        await self.command("remove_action", **args)
        await self.command("lock")
        saved = (await self.unlock())["projects"][1]
        self.assertFalse(saved["commitments"])
        self.assertEqual([j["name"] for j in saved["schedules"]], ["Independent"])

    async def test_failed_once_waits_for_retry_and_records_one_success(self):
        async def broken(*_):
            yield api.packet(text="Partial")
            yield api.packet(error="PRIVATE error details")

        result = await self.command("schedule", name="Handover", kind="meeting", text="Example", due=time.time()-1)
        key = result["projects"][0]["schedules"][0]["id"]
        with patch("assistant.schedules.run_workflow", broken):
            tick(self.state)
            await asyncio.gather(*self.vault.jobs.values())
        await self.command("lock")
        failed = (await self.unlock())["projects"][0]["schedules"][0]
        self.assertTrue(failed["failure"])
        self.assertGreater(failed["failed_at"], 0)
        self.assertNotIn("PRIVATE", str(failed))
        self.assertFalse(failed["results"])
        self.assertFalse(failed["completed"])
        self.assertFalse(failed["enabled"])
        tick(self.state)
        self.assertFalse(self.vault.jobs)
        await self.command("run", item=key, status=409)
        released = asyncio.Event()

        async def fixed(*_):
            await released.wait()
            yield api.packet(text="Checked answer")
            yield api.packet(done=True)

        with patch("assistant.schedules.run_workflow", fixed):
            await self.command("retry", item=key)
            await self.command("retry", item=key, status=409)
            released.set()
            await asyncio.gather(*self.vault.jobs.values())
        await self.command("retry", item=key, status=409)
        tick(self.state)
        self.assertFalse(self.vault.jobs)
        job = self.vault.data.projects[0].schedules[0]
        self.assertFalse(job.failure)
        self.assertTrue(job.completed)
        self.assertFalse(job.enabled)
        self.assertEqual([a.text for a in job.results], ["Checked answer"])

    async def test_recurring_retry_preserves_next_run_and_good_results(self):
        result = await self.command("schedule", name="Check", kind="reminder", text="A",
                                    due=time.time()-1, repeat="weekly")
        key = result["projects"][0]["schedules"][0]["id"]
        with patch("assistant.schedules._perform", side_effect=RuntimeError("PRIVATE")):
            tick(self.state)
            await asyncio.gather(*self.vault.jobs.values())
        next_run = self.vault.data.projects[0].schedules[0].due
        self.assertGreater(next_run, time.time())
        await self.command("retry", item=key)
        await asyncio.gather(*self.vault.jobs.values())
        with patch("assistant.schedules._perform", side_effect=TimeoutError()):
            await self.command("run", item=key)
            await asyncio.gather(*self.vault.jobs.values())
        job = self.vault.data.projects[0].schedules[0]
        self.assertEqual(job.due, next_run)
        self.assertTrue(job.enabled)
        self.assertIn("timed out", job.failure)
        self.assertEqual([a.text for a in job.results], ["A"])

    async def test_no_project_evidence_is_not_a_success(self):
        await self.command("schedule", name="Missing", kind="ask", text="Who owns the handover?", due=time.time()-1)
        tick(self.state)
        await asyncio.gather(*self.vault.jobs.values())
        job = self.vault.data.projects[0].schedules[0]
        self.assertIn("No verified", job.failure)
        self.assertFalse(job.completed)
        self.assertFalse(job.results)
