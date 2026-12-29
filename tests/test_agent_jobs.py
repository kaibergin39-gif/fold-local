"""Offline Agent Inbox API tests with a real, temporary encrypted vault."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx2

from assistant import agent_background as engine, api, schedules
from assistant.agent import packet
from assistant.vault import Vault, uid

SECRET = "Synthetic test passphrase for scheduled jobs"
PRIVATE = "Private agenda X73D"
RESULT = "Reviewed result Q5K"
PUBLIC = "Lunar exploration"
ADDRESS = "https://example.org/moon"


def node(kind, prompt="", **fields):
    return {"id": str(uuid4()), "kind": kind, "title": kind.title(), "prompt": prompt,
            "position": {"x": 0, "y": 0}, "skills": [], "tool": "count_weekdays",
            "mode": "brief", "rule": "ai", **fields}


def snapshot(*middle, **fields):
    nodes = [node("start"), *middle, node("output")]
    links = [{"from": left["id"], "port": port, "to": right["id"]}
             for left, right in zip(nodes, nodes[1:])
             for port in (["yes", "no"] if left["kind"] == "decision" else ["next"])]
    graph = {"version": 1, "steps": nodes, "links": links}
    return {"name": "Friday briefing", "graph": json.dumps(graph), "source": PRIVATE,
            "approved": True, "due": 0, "repeat": "once", **fields}


class InboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobs.fold"
        self.vault = Vault(self.path)
        self.addCleanup(self.vault.lock)
        self.state = SimpleNamespace(vault=self.vault, stopping=False, model=SimpleNamespace(state="ready"),
                                     slot=asyncio.Lock(), research_gate=asyncio.Lock())
        self.enterContext(patch.object(api.app, "state", self.state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app), base_url="http://127.0.0.1:8765/api/",
            headers={"x-fold": "1"}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.invoke = self.enterContext(patch.object(engine.connectors, "invoke"))
        self.lookups = []

        async def lookup(model, job):
            self.lookups.append(job.model_dump(exclude_none=True))
            yield packet(sources=[{"title": "Moon", "url": ADDRESS, "excerpt": "Evidence.", "read": True}])
            yield packet(text="Lunar mission [1].")
            yield packet(done=True)

        self.enterContext(patch.object(engine, "research", lookup))
        self.enterContext(patch.object(engine.agent, "complete", lookup))
        self.token = await self.vault.unlock(SECRET, True)

    async def call(self, op, status=200, **fields):
        response = await self.client.post("agent/inbox", json={"op": op, **fields},
                                          headers={"x-fold-session": self.token})
        self.assertEqual(response.status_code, status, response.text[:100])
        self.assertEqual(response.headers["cache-control"], "no-store")
        if status != 200:
            self.assertNotIn(PRIVATE, response.text)
        return response.json()

    async def settle(self):
        tasks = list(self.vault.jobs.values())
        if tasks:
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=3)
        self.assertFalse(self.vault.jobs)
        self.assertFalse(self.vault.agent_progress)
        return await self.call("list")

    async def answer(self, item, answer, status=200):
        return await self.call("answer", status, id=item["id"], revision=item["revision"], answer=answer)

    async def test_vault_permissions_and_invalid_snapshots_fail_closed(self):
        response = await self.client.post("agent/inbox", json={"op": "list"},
                                          headers={"x-fold": "0", "x-fold-session": self.token})
        self.assertEqual(response.status_code, 403)
        for change in ({"approved": False}, {"approved": 1}, {"graph": "{"}, {"graph": "{}"},
                       {"name": " "}, {"source": ""}, {"unexpected": True}, {"due": time.time() - 3600},
                       {"repeat": "monthly"}, {"memory": True}, {"tools": {"id": {}}}):
            with self.subTest(field=next(iter(change))):
                await self.call("create", 422, **snapshot(**change))
        for bad in (node("web", "https://127.0.0.1/", webMode="page"), node("research", PUBLIC, pages=9),
                    node("write", "Draft", skills=["tab/" + uid()]), node("tool")):
            await self.call("create", 422, **snapshot(bad))
        await self.call("create", 413, **snapshot(graph="é" * 33000))
        self.assertEqual((await self.call("list"))["jobs"], [])
        self.vault.sessions[self.token] = 0
        await self.call("count", 401)
        self.assertIsNone(self.vault.data)
        await self.call("create", 401, **snapshot())
        self.assertFalse(self.lookups)
        self.invoke.assert_not_awaited()

    async def test_encrypted_snapshot_inbox_search_and_read_only_polling(self):
        job = (await self.call("create", **snapshot(node("review", "Verify edits"))))["id"]
        expires = self.vault.sessions[self.token]
        pending = (await self.settle())["items"][0]
        self.assertEqual(pending["status"], "review")
        self.assertNotIn("checkpoint", pending)
        self.assertNotIn("text", pending)
        self.assertEqual(await self.call("count"), {"waiting": 1, "unread": 1, "running": 0})
        detail = await self.call("detail", id=pending["id"])
        self.assertEqual(detail["text"], PRIVATE)
        self.assertNotIn("checkpoint", detail)
        self.assertEqual(self.vault.sessions[self.token], expires)
        for op in ("archive", "delete"):
            await self.call(op, 409, id=pending["id"])
        await self.call("run", 409, id=job)
        self.vault.lock()
        await self.call("detail", 401, id=pending["id"])
        self.token = await self.vault.unlock(SECRET, False)
        await self.answer(pending, " ", 422)
        await self.answer(pending, RESULT)
        done = (await self.settle())["items"][0]
        self.assertEqual((done["id"], done["status"]), (pending["id"], "done"))
        await self.answer(pending, "replayed", 409)
        self.vault.lock()
        on_disk = self.path.read_bytes()
        for text in (PRIVATE, RESULT, "Friday briefing", "Verify edits"):
            self.assertNotIn(text.encode(), on_disk)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.token = await self.vault.unlock(SECRET, False)
        for search in (" Friday  ", "result q5k", "done"):
            self.assertEqual((await self.call("list", query=search))["items"], [done])
        self.assertEqual((await self.call("list", query="unrelated"))["items"], [])
        self.assertEqual((await self.call("detail", id=done["id"]))["text"], RESULT)
        await self.call("read", id=done["id"])
        self.assertEqual((await self.call("count"))["unread"], 0)
        await self.call("archive", id=done["id"])
        self.assertTrue((await self.call("list"))["items"][0]["archived"])
        await self.call("restore", id=done["id"])
        self.assertFalse((await self.call("list"))["items"][0]["archived"])
        await self.call("remove", id=job)
        self.assertEqual((await self.call("list"))["jobs"], [])
        await self.call("delete", id=done["id"])
        await self.call("detail", 404, id=done["id"])

    async def test_repeated_public_grant_must_match_every_node_and_budget(self):
        web = node("web", ADDRESS, webMode="page")
        report = node("research", PUBLIC, searches=1, pages=0)
        page = {"id": web["id"], "query": ADDRESS, "kind": "page", "pages": 0, "searches": 0}
        deep = {"id": report["id"], "query": PUBLIC, "kind": "research", "pages": 0, "searches": 1}
        workflow = snapshot(web, report, repeat="weekly")
        for invalid in ([page], [deep], [page, deep, deep], [page, {**deep, "pages": 1}],
                        [{**page, "kind": "search"}, deep], [page, {**deep, "searches": 2}],
                        [{**page, "query": ADDRESS + "/other"}, deep], [page, {**deep, "id": web["id"]}]):
            await self.call("create", 422, **workflow, grants=invalid)
        self.assertFalse(self.lookups)
        key = (await self.call("create", **workflow, grants=[page, deep]))["id"]
        data = await self.settle()
        job = data["jobs"][0]
        self.assertTrue(job["online"])
        self.assertEqual(job["public"], [page, deep])
        self.assertTrue(job["enabled"])
        self.assertGreater(job["due"], time.time() + 6 * 86400)
        item = data["items"][0]
        self.assertEqual(item["status"], "done")
        detail = await self.call("detail", id=item["id"])
        self.assertIn(PRIVATE, detail["text"])
        self.assertIn(ADDRESS, detail["text"])
        self.assertIn(ADDRESS, detail["trace"][1]["evidence"])
        self.assertNotIn(PRIVATE, json.dumps(self.lookups))
        self.assertEqual(self.lookups[0]["web"], {"kind": "page", "value": ADDRESS})
        self.assertEqual(self.lookups[1], {"topic": PUBLIC, "mode": "deep",
                                          "searches": 1, "pages": 0, "approved": True})
        await self.call("run", id=key)
        self.assertEqual((await self.settle())["jobs"][0]["due"], job["due"])
        self.assertEqual(self.lookups, self.lookups[:2] * 2)

    async def test_per_request_reviews_are_atomic_and_one_shot(self):
        nodes = [node("web", PUBLIC), node("decision", "5", rule="above"), node("tool")]
        dates = {"tool": "count_weekdays", "start": "2027-03-01", "end": "2027-03-31"}
        self.invoke.return_value = "23 weekdays"
        await self.call("create", **snapshot(*nodes, tools={nodes[2]["id"]: dates}))
        online = (await self.settle())["items"][0]
        self.assertEqual(online["status"], "online")
        self.assertIn(PUBLIC, online["preview"])
        self.assertNotIn(PRIVATE, online["preview"])
        self.assertFalse(self.lookups)
        await self.answer(online, "yes", 422)
        await self.answer({**online, "revision": uid()}, "approve", 409)
        with patch("assistant.vault.save", side_effect=OSError):
            await self.answer(online, "approve", 503)
        self.assertFalse(self.lookups)
        await self.answer(online, "approve")
        choice = (await self.settle())["items"][0]
        self.assertEqual(choice["status"], "choice")
        self.assertEqual(len(self.lookups), 1)
        self.assertNotIn(PRIVATE, json.dumps(self.lookups))
        await self.answer(online, "approve", 409)
        await self.answer(choice, "approve", 422)
        await self.answer(choice, "yes")
        tool = (await self.settle())["items"][0]
        self.assertEqual(tool["status"], "tool")
        self.assertEqual(json.loads((await self.call("detail", id=tool["id"]))["text"]), dates)
        self.invoke.assert_not_awaited()
        await self.answer(tool, "yes", 422)
        await self.answer(tool, "approve")
        done = (await self.settle())["items"][0]
        self.assertEqual(done["status"], "done")
        await self.answer(tool, "approve", 409)
        self.invoke.assert_awaited_once()
        self.assertEqual(len(self.lookups), 1)

    def make_overdue(self):
        def change(data):
            data.agent_schedules[0].due = time.time() - 9.5 * 86400
        self.vault.commit(change)

    async def test_clock_catches_up_once_and_blocks_on_pending_review(self):
        due = time.time() + 3600
        key = (await self.call("create", **snapshot(node("review"), due=due, repeat="daily")))["id"]
        schedules.tick(self.state)
        self.assertEqual((await self.settle())["items"], [])
        await self.call("pause", id=key)
        self.make_overdue()
        schedules.tick(self.state)
        self.assertFalse(self.vault.jobs)
        await self.call("enable", id=key)
        expires = self.vault.sessions[self.token]
        schedules.tick(self.state)
        schedules.tick(self.state)
        result = await self.settle()
        self.assertEqual(self.vault.sessions[self.token], expires)
        self.assertEqual(len(result["items"]), 1)
        self.assertGreater(result["jobs"][0]["due"], time.time())
        self.assertLess(result["jobs"][0]["due"], time.time() + 86400)
        pending = result["items"][0]
        self.make_overdue()
        schedules.tick(self.state)
        self.assertFalse(self.vault.jobs)
        await self.call("stop", id=pending["id"])
        await self.answer(pending, "stale", 409)
        schedules.tick(self.state)
        rows = (await self.settle())["items"]
        self.assertEqual([item["status"] for item in rows], ["review", "stopped"])
        self.assertNotEqual(rows[0]["id"], pending["id"])
        await self.call("remove", id=key)
        self.assertEqual((await self.call("list"))["items"], [rows[1]])
        await self.answer(rows[0], "stale", 404)

    async def test_clock_requires_unlocked_vault_and_explicit_background_override(self):
        key = (await self.call("create", **snapshot(due=time.time() + 3600)))["id"]
        self.make_overdue()
        self.vault.sessions[self.token] = 0
        schedules.tick(self.state)
        self.assertIsNone(self.vault.data)
        self.assertFalse(self.vault.jobs)
        self.token = await self.vault.unlock(SECRET, False)
        self.assertEqual((await self.call("list"))["items"], [])
        self.vault.background = True
        self.vault.sessions[self.token] = 0
        schedules.tick(self.state)
        self.assertFalse(self.vault.sessions)
        await self.call("list", 401)
        self.token = await self.vault.unlock(SECRET, False)
        data = await self.settle()
        self.assertEqual([i["status"] for i in data["items"]], ["done"])
        self.assertTrue(data["jobs"][0]["completed"])
        self.assertFalse(data["jobs"][0]["enabled"])
        await self.call("enable", 409, id=key)
        schedules.tick(self.state)
        self.assertFalse(self.vault.jobs)
        self.vault.lock()
        self.assertFalse(self.vault.background)

    async def test_pause_stop_and_lock_cancel_active_work_without_replaying(self):
        started = asyncio.Event()
        stopped = asyncio.Event()
        calls = []

        async def hold(model, chat):
            calls.append(chat.web.value)
            started.set()
            try:
                await asyncio.Event().wait()
                yield packet(done=True)
            finally:
                stopped.set()

        web = node("web", PUBLIC)
        grant = {"id": web["id"], "query": PUBLIC, "kind": "search", "pages": 0, "searches": 0}
        with patch.object(engine.agent, "complete", hold):
            key = (await self.call("create", **snapshot(web, grants=[grant], repeat="daily")))["id"]
            for index, action in enumerate(("pause", "stop", "lock"), start=1):
                if index > 1:
                    started.clear()
                    stopped.clear()
                    await self.call("run", id=key)
                await asyncio.wait_for(started.wait(), 2)
                self.assertEqual((await self.call("count"))["running"], 1)
                await self.call("run", 409, id=key)
                item = (await self.call("list"))["items"][0]
                self.assertEqual(item["status"], "running")
                await self.call("delete", 409, id=item["id"])
                if action == "pause":
                    await self.call("pause", id=key)
                    self.assertFalse((await self.call("list"))["jobs"][0]["enabled"])
                    await self.call("enable", id=key)
                elif action == "stop":
                    await self.call("stop", id=item["id"])
                else:
                    self.vault.lock()
                    self.token = await self.vault.unlock(SECRET, False)
                await asyncio.wait_for(stopped.wait(), 2)
                self.assertFalse(self.vault.jobs)
                self.assertFalse(self.vault.agent_progress)
                schedules.tick(self.state)
                data = await self.settle()
                self.assertEqual([i["status"] for i in data["items"]], ["stopped"] * index)
                self.assertEqual(calls, [PUBLIC] * index)

    async def test_failed_claim_never_launches_an_approved_request(self):
        web = node("web", PUBLIC)
        grant = {"id": web["id"], "query": PUBLIC, "kind": "search", "pages": 0, "searches": 0}
        workflow = snapshot(web, grants=[grant])
        with patch("assistant.vault.save", side_effect=OSError):
            await self.call("create", 503, **workflow)
        self.assertEqual((await self.settle())["jobs"], [])
        self.assertFalse(self.lookups)
        await self.call("create", **{**workflow, "due": time.time() + 3600})
        self.make_overdue()
        with patch("assistant.vault.save", side_effect=OSError):
            schedules.tick(self.state)
        self.assertIsNone(self.vault.data)
        self.assertFalse(self.vault.jobs)
        self.assertFalse(self.lookups)

    async def test_failed_result_drops_untrusted_partial_text_and_error_detail(self):
        async def fail(model, job):
            yield packet(text="Unverified draft")
            raise RuntimeError("Failure details " + PRIVATE)

        with patch.object(engine, "research", fail):
            await self.call("create", **snapshot(node("research", PUBLIC)))
            pending = (await self.settle())["items"][0]
            await self.answer(pending, "approve")
            failed = (await self.settle())["items"][0]
        self.assertEqual(failed["status"], "failed")
        detail = await self.call("detail", id=failed["id"])
        self.assertNotIn(PRIVATE, json.dumps(detail))
        self.assertNotIn("Unverified draft", json.dumps(detail))
        self.assertFalse(self.state.research_gate.locked())
        await self.answer(pending, "approve", 409)
        schedules.tick(self.state)
        self.assertFalse(self.vault.jobs)

    async def test_source_removal_and_project_deletion_clean_only_dependent_deliveries(self):
        from assistant.vault import Document, Project

        first = Document(name="Budget", text="Proposal A", kind="file")
        second = Document(name="Delivery", text="Proposal B", kind="file")
        project = Project(name="Test plan", items=[first, second])
        self.vault.commit(lambda d: d.projects.append(project))
        ask = node("project", "What did the proposal say?")
        job = (await self.call("create", **snapshot(ask, project=project.id, due=time.time()+1800)))["id"]
        results = []
        for source in (first, second):
            result = source.text, {"documents": [source.id], "message": "1 project reference", "evidence": source.text}
            with patch.object(engine, "_local", return_value=result):
                await self.call("run", id=job)
                run = (await self.settle())["items"][0]
                self.assertEqual(run["status"], "done")
                results.append(run["id"])
        await self.call("create", **snapshot(node("review"), ask, project=project.id))
        waiting = (await self.settle())["items"][0]
        self.assertEqual(waiting["status"], "review")
        await self.call("create", **snapshot(name="Unrelated"))
        other = (await self.settle())["items"][0]

        async def change(op, **extra):
            response = await self.client.post("projects/manage", json={"op": op, "project": project.id, **extra},
                                              headers={"x-fold-session": self.token})
            self.assertEqual(response.status_code, 200)
            return await self.call("list")

        left = await change("remove", item=first.id)
        self.assertEqual({i["id"] for i in left["items"]}, {results[1], other["id"]})
        await self.call("detail", 404, id=results[0])
        await self.answer(waiting, "Outdated review", 404)
        self.assertNotIn(first.text, self.vault.data.model_dump_json())
        remaining = await change("delete")
        self.assertEqual(remaining["items"], [other])
        self.assertEqual([job["id"] for job in remaining["jobs"]], [other["job"]])
        self.assertNotIn(second.text, self.vault.data.model_dump_json())

    async def test_paused_repeat_cannot_resume_old_permission(self):
        key = (await self.call("create", **snapshot(node("web", PUBLIC), repeat="daily")))["id"]
        request = (await self.settle())["items"][0]
        await self.call("pause", id=key)
        detail = await self.call("detail", id=request["id"])
        self.assertEqual(detail["status"], "stopped")
        self.assertFalse(detail["text"])
        self.assertFalse(self.vault.data.inbox[0].checkpoint)
        await self.answer(request, "approve", 409)
        self.assertFalse(self.lookups)

    async def test_overlapping_clear_does_not_restore_encrypted_log(self):
        async def activity(op, **fields):
            response = await self.client.post("activity", json={"op": op, **fields},
                                              headers={"x-fold-session": self.token})
            self.assertEqual(response.status_code, 200)
            return response.json()["entries"]

        await activity("mode", mode="vault")
        started, resume = asyncio.Event(), asyncio.Event()

        async def delay(*args, **kwargs):
            started.set()
            await resume.wait()
            return {"status": "done", "text": "Result", "trace": []}

        with patch.object(engine, "execute", side_effect=delay):
            await self.call("create", **snapshot())
            await asyncio.wait_for(started.wait(), 2)
            self.assertTrue(await activity("list"))
            await activity("clear")
            resume.set()
            self.assertEqual((await self.settle())["items"][0]["status"], "done")
        self.assertEqual(await activity("list"), [])

    def test_retention_limits_include_interrupted_and_archived_but_keep_pending(self):
        from assistant import agent_jobs
        from assistant.vault import Archive, Delivery

        def row(n, **fields):
            return Delivery(name="Inbox", job=uid(), updated=float(n), **fields)

        pending = row(0, status="review")
        live = row(1)
        data = Archive(inbox=[pending, live] + [row(i, archived=bool(i % 2)) for i in range(2, 112)])
        agent_jobs._trim(self.vault, data, claiming=live.id)
        self.assertEqual(len(data.inbox), agent_jobs.MAX_HISTORY+2)
        self.assertEqual(data.inbox[-2:], [live, pending])
        self.assertTrue(all(i.status == "stopped" for i in data.inbox[:-2]))
        data.inbox = [pending] + [row(i, status="done", text="A" * 900000) for i in range(1, 13)]
        agent_jobs._trim(self.vault, data)
        self.assertEqual(len(data.inbox), 10)
        self.assertEqual(data.inbox[-1], pending)
