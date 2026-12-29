"""Use only synthetic skills, an in-process HTTP client and temporary vaults."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from fastapi import HTTPException
from pydantic import ValidationError

from assistant import api, skills
from assistant.skills import SkillRef, preview, resolve
from assistant.vault import Archive, Vault

BODY = "Prefix each answer with the synthetic marker MANZANITA-73."
FILE = ("\ufeff---\r\nname: Orchard\r\ndescription: >\r\n  Practice using\r\n  a marker.\r\n"
        "allowed-tools: [ignored]\r\nmetadata:\r\n  author: test\r\n---\r\n\r\n" + BODY)


class SkillTests(unittest.TestCase):
    def test_existing_archive_has_no_saved_skills(self):
        data = Archive.model_validate_json('{"projects":[{"name":"Existing"}]}')
        self.assertEqual(data.skills, [])
        self.assertEqual(data.skill_defaults, [])
        self.assertNotIn("skills", data.model_dump())
        self.assertNotIn("skill_defaults", data.model_dump())
        self.assertEqual(data.projects[0].name, "Existing")

    def test_ref_rejects_spoofing_and_incomplete_tab_records(self):
        tab = preview("skill.txt", BODY).model_dump()
        for request in [
            {"id": tab["id"]}, {**tab, "name": "  "}, {**tab, "instructions": "bad\x00"},
            {**tab, "instructions": "🙂" * 6145}, {**tab, "allowed_tools": True},
            {**tab, "id": "superpowers/brainstorming"}, {**tab, "id": "vault/" + "a" * 32},
            {"id": "superpowers/../secret"}, {"id": "vault/file.md"},
        ]:
            with self.subTest(request["id"]), self.assertRaises(ValidationError):
                SkillRef.model_validate(request)

    def test_resolution_order_duplicates_and_combined_utf8_budget(self):
        a = SkillRef(**preview("a.txt", "🙂" * 3072).model_dump())
        b = SkillRef(**preview("b.txt", "é" * 6144).model_dump())
        c = SkillRef(id="superpowers/brainstorming")
        self.assertEqual(c.model_dump(), {"id": c.id})
        vault = SimpleNamespace()  # No vault dependency for tab or bundled skills.
        self.assertEqual([s.id for s in resolve([b, a], vault, "")], [b.id, a.id])
        for refs, status in [([a, b, c], 413), ([c, c], 422), ([a, a], 422),
                             ([SkillRef(id="superpowers/missing")], 404)]:
            with self.assertRaises(HTTPException) as raised:
                resolve(refs, vault, "")
            self.assertEqual(raised.exception.status_code, status)


class SkillAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "skills.fold"
        self.vault = Vault(self.path)
        self.enterContext(patch.object(api.app, "state", SimpleNamespace(vault=self.vault)))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=api.app), base_url="http://127.0.0.1:8765/api/",
            headers={"x-fold": "1"}, trust_env=False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.addCleanup(self.vault.lock)

    async def call(self, op, status=200, token="", **data):
        response = await self.client.post("skills", json={"op": op, **data}, headers={"x-fold-session": token})
        self.assertEqual(response.status_code, status, response.text[:100])
        self.assertEqual(response.headers["cache-control"], "no-store")
        if status != 200:
            self.assertNotIn(BODY, response.text)
        return response.json()

    async def test_defaults_and_tab_import_are_offline_and_stateless(self):
        defaults = (await self.call("list"))["skills"]
        self.assertEqual(len(defaults), 15)
        for record in defaults:
            self.assertTrue(record["id"].startswith("superpowers/"))
            self.assertTrue(record["description"])
            skill, = resolve([SkillRef(id=record["id"])], self.vault, "")
            self.assertEqual(skill.model_dump(), record)
        tab = (await self.call("preview", filename="SKILL.md", text=FILE))["skill"]
        self.assertRegex(tab["id"], r"^tab/[0-9a-f]{32}$")
        self.assertEqual(tab, {"id": tab["id"], "name": "Orchard",
                               "description": "Practice using a marker.", "instructions": BODY})
        self.assertEqual(resolve([SkillRef(**tab)], self.vault, "")[0].instructions, BODY)
        self.assertEqual(preview("SKILL.md", "# Orchard\nHello").name, "Orchard")
        self.assertEqual(preview("Orchard.txt", BODY).name, "Orchard")
        self.assertEqual((await self.call("list"))["skills"], defaults)
        self.assertFalse(self.path.exists())
        blocked = await self.client.post("skills", json={"op": "list"}, headers={"x-fold": "0"})
        self.assertEqual(blocked.status_code, 403)

    async def test_malformed_files_and_size_errors_do_not_echo_input(self):
        for filename, text in [
            ("../SKILL.md", BODY), ("script.py", BODY), ("empty.txt", "  "),
            ("bad.txt", BODY + "\x00"), ("bad.md", "---\nname: " + BODY),
            ("bad.md", "---\nname: !!python/object/apply:builtins.str ['ignored']\n---\n" + BODY),
            ("bad.md", "---\nname: &a Example\ndescription: *a\n---\n" + BODY),
            ("bad.md", "---\nname: one\nname: two\n---\n" + BODY),
            ("bad.md", "---\nname: [list]\n---\n" + BODY),
            ("bad.md", '---\nname: "\\UFFFFFFFF"\n---\n' + BODY),
        ]:
            with self.subTest(filename):
                await self.call("preview", 422, filename=filename, text=text)
        await self.call("preview", 413, filename="big.md", text="é" * 16385)
        await self.call("preview", 413, filename="big.txt", text="🙂" * 6145)
        await self.call("preview", filename="limit.txt", text="🙂" * 6144)
        await self.call("preview", 413, filename="too-big.txt", text="x" * 300_000)

    async def test_encrypted_library_is_private_to_current_session_and_separate_from_projects(self):
        tab = preview("SKILL.md", FILE).model_dump()
        await self.call("save", 401, skill=tab)
        secret = "Synthetic passphrase for skills"
        token = await self.vault.unlock(secret, True)
        saved = (await self.call("save", token=token, skill=tab))["skill"]
        self.assertRegex(saved["id"], r"^vault/[0-9a-f]{32}$")
        self.assertEqual(saved, {**tab, "id": saved["id"]})
        self.assertNotIn(BODY.encode(), self.path.read_bytes())
        self.assertEqual(len(list(self.path.parent.iterdir())), 1)
        await self.call("list", 401, token="wrong")
        self.assertNotIn(saved, (await self.call("list"))["skills"])
        ref = SkillRef(id=saved["id"])
        self.assertEqual(resolve([ref], self.vault, token)[0].model_dump(), saved)
        self.vault.lock()
        with self.assertRaises(HTTPException) as raised:
            resolve([ref], self.vault, token)
        self.assertEqual(raised.exception.status_code, 401)
        await self.call("delete", 401, token=token, id=ref.id)
        unlock = await self.client.post("projects/unlock", json={"create": False, "passphrase": secret})
        self.assertEqual(unlock.status_code, 200)
        self.assertNotIn("skills", unlock.json())
        self.assertNotIn(BODY, unlock.text)
        token = unlock.json()["token"]
        expires = self.vault.sessions[token]
        self.assertIn(saved, (await self.call("list", token=token))["skills"])
        self.assertEqual(self.vault.sessions[token], expires)
        self.assertEqual(await self.call("delete", token=token, id=ref.id), {"ok": True})
        await self.call("delete", 404, token=token, id=ref.id)
        self.vault.lock()
        token = await self.vault.unlock(secret, False)
        self.assertNotIn(saved, (await self.call("list", token=token))["skills"])

    async def test_library_write_guards(self):
        token = await self.vault.unlock("Synthetic passphrase for skills", True)
        tab = preview("SKILL.md", FILE).model_dump()
        default = skills.bundled()[0].model_dump()
        await self.call("delete", 422, token=token, id=default["id"])
        await self.call("save", 422, token=token, skill=default)
        await self.call("save", 422, token=token, skill={**tab, "instructions": " "})
        await self.call("save", token=token, skill=tab)
        await self.call("save", 409, token=token, skill={**tab, "name": "Another"})
        await self.call("save", 409, token=token, skill={**tab, "name": "orchard", "instructions": "Another"})
        with patch.object(skills, "MAX_SAVED", 1):
            await self.call("save", 422, token=token, skill=preview("new.txt", "New").model_dump())
        self.vault.sessions[token] = 0
        await self.call("list", 401, token=token)
        self.assertIsNone(self.vault.data)

    async def test_default_order_survives_unlock_and_deletion_clears_the_reference(self):
        secret = "Synthetic passphrase for skills"
        token = await self.vault.unlock(secret, True)
        first = (await self.call("save", token=token, skill=preview("a.txt", BODY).model_dump()))["skill"]
        second = (await self.call("save", token=token, skill=preview("b.txt", "Second").model_dump()))["skill"]
        ids = [first["id"], second["id"]]
        self.assertNotIn("defaults", await self.call("list", token=token))
        self.assertNotIn(first, (await self.call("list", token=token, defaults_only=True))["skills"])
        await self.call("defaults", ids=ids[:1], token=token)
        active = await self.call("list", token=token, defaults_only=True)
        self.assertIn(first, active["skills"])
        self.assertNotIn(second, active["skills"])
        self.assertEqual(await self.call("defaults", ids=ids, token=token), {"ok": True})
        expires = self.vault.sessions[token]
        self.assertEqual((await self.call("list", token=token))["defaults"], ids)
        self.assertEqual(self.vault.sessions[token], expires)
        self.assertNotIn(first["id"].encode(), self.path.read_bytes())
        self.assertNotIn("defaults", await self.call("list"))
        self.vault.lock()
        await self.call("defaults", 401, ids=[], token=token)
        await self.call("list", 401, token=token)
        self.assertNotIn("defaults", await self.call("list"))
        unlock = await self.client.post("projects/unlock", json={"create": False, "passphrase": secret})
        self.assertNotIn(first["id"], unlock.text)
        token = unlock.json()["token"]
        self.assertEqual((await self.call("list", token=token))["defaults"], ids)
        with patch("assistant.vault.save", side_effect=OSError):
            await self.call("delete", 503, token=token, id=first["id"])
        snapshot = await self.call("list", token=token)
        self.assertEqual(snapshot["defaults"], ids)
        self.assertIn(first, snapshot["skills"])
        await self.call("delete", token=token, id=first["id"])
        self.vault.lock()
        token = await self.vault.unlock(secret, False)
        self.assertEqual((await self.call("list", token=token))["defaults"], ids[1:])
        await self.call("defaults", token=token, ids=[])
        self.assertNotIn("defaults", await self.call("list", token=token))
        self.assertNotIn("skill_defaults", self.vault.data.model_dump())

    async def test_default_validation_is_atomic_and_vault_only(self):
        await self.call("defaults", 401, ids=[])
        token = await self.vault.unlock("Synthetic passphrase for skills", True)
        ids = []
        for i in range(4):
            tab = preview(f"{i}.txt", str(i) + ("é" * 6144 if i < 2 else ""))
            ids.append((await self.call("save", token=token, skill=tab.model_dump()))["skill"]["id"])
        chosen = [ids[2], ids[0], ids[3]]
        await self.call("defaults", token=token, ids=chosen)
        await self.call("defaults", 401, token="wrong", ids=[])
        for selection, status in [
            (ids, 422), (ids[:2], 413), ([ids[0], ids[0]], 422),
            (["superpowers/brainstorming"], 422), ([tab.id], 422),
            ([ids[0], "vault/" + "f" * 32], 404), (["vault/invalid"], 422),
        ]:
            with self.subTest(selection):
                await self.call("defaults", status, token=token, ids=selection)
                self.assertEqual((await self.call("list", token=token))["defaults"], chosen)
