"""Scoped local chat and hybrid retrieval, using temporary vaults and fictional records."""
import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
import numpy as np
from fastapi import HTTPException
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from assistant import api, embeddings
from assistant.agent import Chat
from assistant.retrieval import ProjectView, follow_up
from assistant.vault import Document, Project, Vault

SECRET = "Throwaway test passphrase"
LEAVE = "Annual leave for full-time staff is five weeks. Staff need approval from Elena Park before booking."
STYLE = "For email drafts I prefer British spelling. Always end my emails with Warmest wishes, Robin."


class RetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.fold"
        self.v = Vault(path)
        self.addCleanup(self.v.lock)
        self.token = await self.v.unlock(SECRET, True)
        self.plan = Document(name="Pilot.txt", kind="file", text="Jonah owns the Atlas rollout.")
        self.note = Document(name="Writing style", kind="memory", memory_type="style", text=STYLE)
        self.project = Project(name="Studio", items=[
            Document(name="Benefits.txt", kind="file", text=LEAVE), self.plan, self.note,
            Document(name="Customer", kind="memory", text="My contact for Atlas is Sara Allen.")])
        other = Project(name="Separate", items=[Document(name="Conflict", kind="memory",
                                                        text="Ingrid owns Atlas.")])
        self.v.commit(lambda d: d.projects.extend([self.project, other]))
        self.view = ProjectView(self.v, self.project.id, self.token)
        self.seen = []

        async def respond(messages, info):
            self.seen.append((messages[-1].parts[0].content, [tool.name for tool in info.function_tools]))
            yield "Jonah [1]"

        state = SimpleNamespace(vault=self.v, slot=asyncio.Lock(), stopping=False, model=SimpleNamespace(state="ready"),
                                agent=Agent(FunctionModel(stream_function=respond)))
        self.enterContext(patch.object(api.app, "state", state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=api.app),
            base_url="http://127.0.0.1:8765", headers={"x-fold":"1", "x-fold-session":self.token}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))

    def request(self, text="Who owns the Atlas rollout?", memory=True):
        return {"messages":[{"role":"user", "text":text}], "project":{"id":self.project.id, "memory":memory}}

    async def test_invalid_claim_never_appears_even_as_a_streamed_fragment(self):
        async def respond(messages, info):
            yield "Nadia owns "
            yield "the Atlas rollout. [1]"
        api.app.state.agent = Agent(FunctionModel(stream_function=respond))
        response = await self.client.post("/api/chat", json=self.request(memory=False))
        self.assertNotIn("Nadia", response.text)
        self.assertIn("couldn’t verify", response.text)
        self.assertIn("Jonah owns the Atlas rollout", response.text)

    async def test_ticket_variants_partial_comparisons_and_ambiguity(self):
        from assistant.library import Index
        from assistant.retrieval import clarify_ids, rank
        project = Project(name="Helpdesk", items=[
            Document(name=name, text=f"Ticket {name} has a new owner.", kind="file")
            for name in ("SD-4538", "SD-4539", "CK-4538", "SD-04538")])
        index = Index(project)
        def search(query):
            return rank(index, query, np.ones(4), chat=True, overview=True).passages
        for code in ("sd4538", "SD 4538", "SD_4538", "sd‑4538", "sd 4538"):
            with self.subTest(code=code):
                self.assertEqual([p.name for p in search("Who owns " + code + "?")], ["SD-4538"])
        self.assertFalse(search("Who owns SD-4537?"))
        self.assertIn("Which full ID", clarify_ids("ticket 4538", search("ticket 4538")))
        question = "Compare SD-4538 to SD-4537"
        self.assertIn("only find some", clarify_ids(question, search(question)))
        self.assertIsNone(clarify_ids("ticket 4539", search("ticket 4539")))

    async def test_third_turn_subject_and_project_memory_boundaries(self):
        from assistant.library import Index
        from assistant.retrieval import rank
        turns = [SimpleNamespace(role="user", text=q) for q in (
            "When does Atlas ship?", "Who owns it?", "And what is its budget?")]
        index = Index(Project(name="Test", items=[
            Document(name="Atlas", kind="file", text="Atlas ships in July. Budget £500."),
            Document(name="Apollo", kind="file", text="Apollo ships in July. Budget £700."),
            Document(name="Family", kind="memory", text="I sent the team an email about a private appointment."),
            Document(name="Manual", kind="memory", memory_type="reference", text="Atlas surprise party."),
            Document(name="Snapshot", kind="chat", requires_memory=True, text="Atlas surprise party."),
            self.note]))
        matches = rank(index, follow_up(turns), None, overview=True, chat=True).passages
        self.assertIn("Atlas", [p.name for p in matches])
        self.assertFalse(any(p.name in ("Apollo", "Manual") for p in matches))
        results = rank(index, "Write an email to the team", np.ones(len(index.pages)), overview=True, chat=True)
        self.assertNotIn("Family", [p.name for p in results.passages])
        self.assertIn("Writing style", [p.name for p in results.passages])
        hidden = Index(Project(name="Other", items=[
            Document(name="Chat", kind="chat", text="Confidential", requires_memory=True),
            self.note]), memory=False)
        self.assertFalse(hidden.pages)

    async def test_authorization_and_incompatible_modes(self):
        payload = self.request()
        for change in ({"mode":"actions"}, {"web":{"kind":"search", "value":"public"}},
                       {"page_context":{"title":"Hi","text":"Local page"}},
                       {"project":{**payload["project"], "memory":"false"}},
                       {"project":{**payload["project"], "passages":[LEAVE]}}):
            r = await self.client.post("/api/chat", json={**payload, **change})
            self.assertEqual(r.status_code, 422)
            self.assertNotIn(LEAVE, r.text)
        r = await self.client.post("/api/chat", json=payload, headers={"x-fold-session":""})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(self.seen)
        r = await self.client.post("/api/projects/manage", json={"op":"choices"})
        self.assertEqual(r.json()["projects"][0], dict(id=self.project.id, name="Studio", files=2, memories=2))
        self.assertNotIn("Jonah", r.text)

    async def test_scoped_chat_has_only_local_tools_and_current_evidence(self):
        with patch.object(embeddings, "installed", return_value=False):
            r = await self.client.post("/api/chat", json=self.request(memory=False))
        parts = [json.loads(line) for line in r.text.splitlines()]
        self.assertTrue(parts[-1].get("done"), parts)
        context = next(e["projectContext"] for e in parts if "projectContext" in e)
        self.assertFalse(context["semantic"])
        self.assertEqual(context["matches"][0]["kind"], "file")
        self.assertNotIn("Ingrid", r.text)
        self.assertNotIn("Sara", r.text)
        prompt, tools = self.seen[0]
        self.assertIn(self.plan.text, prompt)
        self.assertNotIn(self.token, prompt)
        self.assertNotIn("Sara", prompt)
        self.assertEqual(tools, ["calculate"])
        self.assertFalse(self.v.data.projects[0].answers)

    async def test_absent_project_name_does_not_prompt_model_for_a_guess(self):
        for question in ("Who owns Polaris?", "Who owns polaris?", "When is the Polaris release date?"):
            r = await self.client.post("/api/chat", json=self.request(question))
            events = [json.loads(line) for line in r.text.splitlines()]
            self.assertEqual(next(p["projectContext"]["matches"] for p in events if "projectContext" in p), [])
            self.assertIn("couldn’t find", events[-2]["text"])
        self.assertFalse(self.seen)

    async def test_keyword_fallback_preferences_and_no_match(self):
        with patch.object(embeddings, "installed", return_value=True), patch.object(
                embeddings, "encode", side_effect=embeddings.EmbeddingUnavailable()):
            hits = await self.view.search("Draft an update to the team", chat=True)
            self.assertFalse(hits.semantic)
            self.assertEqual([p.excerpt for p in hits.passages], [STYLE])
            self.assertFalse((await self.view.search("Draft an update", memory=False, chat=True)).passages)
            self.assertEqual((await self.view.search("Atlas")).passages[0].name, "Pilot.txt")
            self.assertFalse((await self.view.search("hello!", chat=True)).passages)

    @unittest.skipUnless(embeddings.installed(), "Install BGE with Setup.command")
    async def test_real_model_paraphrase_and_followup(self):
        question = "How much vacation do I get?"
        hits = await self.view.search(question, chat=True)
        self.assertTrue(hits.semantic)
        self.assertEqual(hits.matches[0], "semantic")
        self.assertEqual(hits.passages[0].excerpt, LEAVE)
        chat = Chat.model_validate({"messages":[{"role":"user","text":question},
            {"role":"assistant","text":"No search text from the assistant"},
            {"role":"user","text":"Who needs to sign off on it?"}]})
        query = follow_up(chat.messages)
        self.assertNotIn("assistant", query)
        self.assertIn(LEAVE, [p.excerpt for p in (await self.view.search(query, chat=True)).passages])
        self.assertFalse((await self.view.search("Who owns Polaris?", chat=True)).passages)
        hits = await self.view.search("What do you remember about me?", chat=True, overview=True)
        self.assertEqual({m["kind"] for m in hits.context(self.project)["matches"]}, {"memory"})
        self.assertEqual(len(hits.passages), 2)

    @staticmethod
    def encode(texts, *, query=False):
        result = np.zeros((len(texts), 384), dtype=np.float32)
        result[:, 0] = 1
        return result

    async def test_memory_excluded_before_encoding_and_cache_reused(self):
        with patch.object(embeddings, "installed", return_value=True), patch.object(
                embeddings, "encode", side_effect=self.encode) as encode:
            await self.view.search("Atlas", memory=False)
            self.assertNotIn("Robin", str(encode.call_args_list))
            self.assertNotIn("Sara", str(encode.call_args_list))
            self.assertNotIn("Ingrid", str(encode.call_args_list))
            self.v.lock()
            token = await self.v.unlock(SECRET, False)
            encode.reset_mock()
            await ProjectView(self.v, self.project.id, token).search("Atlas", memory=False)
            encode.assert_called_once_with(["Atlas"], query=True)

    async def test_edit_remove_and_delete_invalidate_cache(self):
        with patch.object(embeddings, "installed", return_value=True), patch.object(
                embeddings, "encode", side_effect=self.encode):
            await self.view.search("Atlas")
        def count():
            return len(list(self.v.path.parent.glob("*.vectors/*.fvec")))
        self.assertEqual(count(), 4)
        for expected, params in [(3, dict(op="edit", item=self.note.id, name="Updated", text="New style")),
                                 (2, dict(op="remove", item=self.plan.id)), (0, dict(op="delete"))]:
            r = await self.client.post("/api/projects/manage", json={"project":self.project.id, **params})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(count(), expected)
            with self.assertRaises(HTTPException):
                self.view.check()

    async def test_lock_during_index_stops_publication(self):
        started, resume = threading.Event(), threading.Event()

        def slow(texts, *, query=False):
            if not query:
                started.set()
                resume.wait(5)
            return self.encode(texts)

        with patch.object(embeddings, "installed", return_value=True), patch.object(embeddings, "encode", side_effect=slow):
            search = asyncio.create_task(self.view.search("Atlas"))
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            self.v.lock()
            resume.set()
            with self.assertRaises(HTTPException) as exc:
                await search
            self.assertEqual(exc.exception.status_code, 401)
            self.assertFalse(self.v.indexes)
            self.assertFalse(list(self.v.path.parent.glob("*.vectors/*")))
