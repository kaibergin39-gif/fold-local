"""Usage metadata must stay local, opt-in and separate from user content."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2

from assistant import activity, api, schedules
from assistant.vault import Archive, Project, Schedule, Vault

SECRET = "Synthetic activity passphrase"
PRIVATE = "Sensitive-Example-A36"
EVENT = {"action": "chat", "status": "completed", "intent": "summarize", "skills": 2,
         "project": True, "memory": True, "seconds": 2.71}


class ActivityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.fold"
        self.vault = Vault(self.path)
        self.addCleanup(self.vault.lock)
        self.state = SimpleNamespace(vault=self.vault)
        self.enterContext(patch.object(api.app, "state", self.state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app), base_url="http://127.0.0.1:8765/api/",
            headers={"x-fold": "1"}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.token = await self.vault.unlock(SECRET, True)

    async def call(self, op, status=200, **data):
        response = await self.client.post("activity", json={"op": op, **data}, headers={"x-fold-session": self.token})
        self.assertEqual(response.status_code, status, response.text[:100])
        self.assertEqual(response.headers["cache-control"], "no-store")
        if status != 200:
            self.assertNotIn(PRIVATE, response.text)
        return response.json()

    async def test_default_and_session_guards(self):
        self.assertEqual(Archive.model_validate_json('{"projects":[]}').model_dump(), {"projects": []})
        before = self.path.read_bytes()
        self.assertEqual(await self.call("list"), {"entries": [], "revision": 0, "mode": "session", "titles": False})
        await self.call("record", 409, revision=0, event=EVENT)
        activity.record_background(self.vault, "completed")
        blocked = await self.client.post("activity", json={"op": "list"},
                                         headers={"x-fold": "0", "x-fold-session": self.token})
        self.assertEqual(blocked.status_code, 403)
        self.vault.sessions[self.token] = 0
        await self.call("list", 401)
        self.assertIsNone(self.vault.data)
        await self.call("mode", 401, mode="vault")
        await self.call("record", 401, revision=0, event=EVENT)
        self.assertEqual(before, self.path.read_bytes())

    async def test_explicit_labels_and_encryption(self):
        rev = (await self.call("mode", mode="vault"))["revision"]
        expires = self.vault.sessions[self.token]
        first = (await self.call("record", revision=rev, event=EVENT))["entry"]
        self.assertEqual({key: first[key] for key in EVENT}, EVENT)
        self.assertEqual(first["label"], "")
        self.assertEqual((await self.call("list"))["entries"], [first])
        self.assertEqual(expires, self.vault.sessions[self.token])
        first["label"] = PRIVATE
        self.assertEqual((await self.call("label", id=first["id"], label=" " + PRIVATE + " "))["entries"], [first])
        self.assertNotIn(PRIVATE.encode(), self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.vault.lock()
        await self.call("list", 401)
        response = await self.client.post("projects/unlock", json={"create": False, "passphrase": SECRET})
        self.assertNotIn(PRIVATE, response.text)
        self.assertEqual(response.json()["activity_mode"], "vault")
        self.assertEqual(response.json()["activity_revision"], rev)
        self.token = response.json()["token"]
        self.assertEqual((await self.call("list"))["entries"], [first])
        await self.call("label", 422, id=first["id"], label="unsafe\nlabel")
        await self.call("label", 422, id=first["id"], label="x" * 81)
        self.assertEqual((await self.call("label", id=first["id"], label=""))["entries"][0]["label"], "")
        self.assertEqual((await self.call("clear"))["entries"], [])
        await self.call("label", 404, id=first["id"], label=PRIVATE)
        self.vault.lock()
        self.token = await self.vault.unlock(SECRET, False)
        self.assertEqual((await self.call("list"))["entries"], [])

    async def test_strict_metadata_and_failed_writes(self):
        rev = (await self.call("mode", mode="vault"))["revision"]
        await self.call("record", 422, event={**EVENT, "browser": PRIVATE}, revision=rev)
        for invalid in [{"prompt": PRIVATE}, {"label": PRIVATE}, {"action": PRIVATE}, {"tools": [PRIVATE]},
                        {"name": PRIVATE}, {"status": PRIVATE}, {"intent": PRIVATE}, {"project": PRIVATE},
                        {"kinds": [PRIVATE]}, {"seconds": -1}, {"skills": 100}, {"memory": 1}]:
            with self.subTest(field=next(iter(invalid))):
                await self.call("record", 422, revision=rev, event={**EVENT, **invalid})
        await self.call("record", 413, revision=rev, event={**EVENT, "prompt": PRIVATE * 300})
        with patch("assistant.vault.save", side_effect=OSError):
            await self.call("record", 503, revision=rev, event=EVENT)
            activity.record_background(self.vault, "completed", revision=rev)
        self.assertEqual((await self.call("list"))["entries"], [])

    async def test_retention_and_stale_writes_after_clear_or_pause(self):
        rev = (await self.call("mode", mode="vault"))["revision"]
        with patch.object(activity, "CAP", 2):
            await self.call("record", revision=rev, event=EVENT)
            activity.record_background(self.vault, "waiting", kinds=["start", "research", "review"],
                                       searches=2, pages=4, seconds=17, revision=rev)
            activity.record_background(self.vault, "completed", kinds=["tool", "output"],
                                       tools=["count_weekdays"], revision=rev)
        items = (await self.call("list"))["entries"]
        self.assertEqual([x["status"] for x in items], ["completed", "waiting"])
        self.assertEqual(items[0]["tools"], ["count_weekdays"])
        self.assertEqual(items[1]["approval"], "scheduled")
        self.assertEqual(items[1]["pages"], 4)
        await self.call("mode", mode="paused")
        await self.call("record", 409, revision=rev, event=EVENT)
        activity.record_background(self.vault, "completed")
        self.assertEqual((await self.call("list"))["entries"], items)
        new = (await self.call("mode", mode="vault"))["revision"]
        await self.call("record", 409, revision=rev, event=EVENT)
        await self.call("clear")
        await self.call("record", 409, revision=new, event=EVENT)
        activity.record_background(self.vault, "completed", revision=new)
        self.assertEqual((await self.call("list"))["entries"], [])

    async def test_existing_scheduled_tasks_emit_no_project_or_task_text(self):
        rev = (await self.call("mode", mode="vault"))["revision"]
        await self.call("titles", enabled=True, revision=rev)
        job = Schedule(name=PRIVATE, text=PRIVATE, kind="reminder", due=0, repeat="once")
        project = Project(name=PRIVATE, schedules=[job])
        self.vault.commit(lambda data: data.projects.append(project))
        with patch.object(schedules, "_perform", side_effect=RuntimeError(PRIVATE)):
            task = asyncio.create_task(schedules._run(self.state, project.id, job, True))
            self.vault.jobs[job.id] = task
            await task
        entries = (await self.call("list"))["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertEqual(entries[0]["intent"], "reminder")
        self.assertEqual(entries[0]["action"], "scheduled_task")
        self.assertNotIn(PRIVATE, str(entries))

    async def test_optional_task_titles_require_separate_current_consent(self):
        title = "Compare Apollo 11 with Apollo 13"
        await self.call("titles", 409, enabled=True, revision=0)
        rev = (await self.call("mode", mode="vault"))["revision"]
        await self.call("record", 422, event=EVENT, revision=rev, title=title)
        activity.record_background(self.vault, "completed", title=title)
        self.assertEqual((await self.call("list"))["entries"][0]["label"], "")
        enabled = await self.call("titles", enabled=True, revision=rev)
        self.assertTrue(enabled["titles"])
        await self.call("record", 409, event=EVENT, revision=rev, title=title)
        rev = enabled["revision"]
        for unsafe in ["https://example.org", "example.org", "me@example.org", "API key should remain private",
                       "nightly.txt", "Password hunter2", "a" * 81, "Apollo\n" + PRIVATE]:
            await self.call("record", 422, event=EVENT, revision=rev, title=unsafe)
        for action in ["mcp", "project", "memory", "voice", "index", "document"]:
            await self.call("record", 422, event={**EVENT, "action": action}, revision=rev, title=title)
        entry = (await self.call("record", event=EVENT, revision=rev, title=title))["entry"]
        self.assertEqual(entry["label"], title)
        self.assertNotIn(title.encode(), self.path.read_bytes())
        activity.record_background(self.vault, "completed", title="Weekly update\n" + PRIVATE)
        activity.record_background(self.vault, "completed", title="https://example.org")
        activity.record_background(self.vault, "completed", title="Weekly update " * 12)
        items = (await self.call("list"))["entries"]
        self.assertEqual(len(items[0]["label"]), 80)
        self.assertEqual(items[1]["label"], "")
        self.assertEqual(items[2]["label"], "Weekly update")
        self.assertNotIn(PRIVATE, str(items))
        self.vault.lock()
        self.token = await self.vault.unlock(SECRET, False)
        self.assertTrue((await self.call("list"))["titles"])
        off = await self.call("titles", enabled=False, revision=rev)
        self.assertEqual(off["entries"], items)
        await self.call("record", 409, event=EVENT, revision=rev, title=title)
        await self.call("record", 422, event=EVENT, revision=off["revision"], title=title)
        enabled = await self.call("titles", enabled=True, revision=off["revision"])
        await self.call("clear")
        await self.call("record", 409, event=EVENT, revision=enabled["revision"], title=title)
        self.assertFalse((await self.call("mode", mode="paused"))["titles"])
        self.assertFalse((await self.call("mode", mode="vault"))["titles"])
