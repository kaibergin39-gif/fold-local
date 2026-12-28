"""Frozen synthetic museum cases. Exercise the passages supplied to chat without a chat model."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from assistant import embeddings
from assistant.retrieval import ProjectView, clarify_ids
from assistant.vault import Document, Project, Vault


DRAFTS = (
    "Draft an email to volunteers about the revised museum rota.",
    "Write a short message asking the caterer for a quote.",
    "Compose a reply thanking exhibitors for confirming attendance.",
)
PARAPHRASES = (
    ("Where can visitors park their bikes?", "Arrival"),
    ("How long do we keep security camera footage?", "Retention"),
)


def museum():
    return Project(name="Museum", items=[
        Document(kind="file", name="Arrival", text="Cycle racks for guests stand beside the south entrance."),
        Document(kind="file", name="Retention", text="CCTV recordings are automatically erased after thirty days."),
        Document(kind="file", name="Staffing", text="The revised museum rota assigns volunteers to the foyer."),
        Document(kind="file", name="Lift", text="CP-00781 awaits parts. Mel owns the repair."),
        Document(kind="file", name="Blinds", text="CP-0781 is closed. Bo did the repair."),
        Document(kind="file", name="Lighting", text="FC-00781 is under inspection by Dev."),
        Document(kind="memory", name="Checkup", text="An email from the dentist confirmed my appointment at 08:15."),
        Document(kind="memory", name="Home", text="A message from my landlord included a quote for a new boiler."),
        Document(kind="memory", name="Travel", text="I owe my sister a reply about our weekend trip to Dundee."),
        Document(kind="memory", name="Voice", memory_type="style", text="Use active verbs and no exclamation marks."),
        Document(kind="memory", name="Private", memory_type="reference", text="Exhibitors confirming attendance."),
    ])


@unittest.skipUnless(embeddings.installed(), "Requires the local BGE weights from Setup.command")
class RetrievalHoldout(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        vault = Vault(root / "synthetic.fold")
        self.addCleanup(vault.lock)
        token = await vault.unlock("one disposable museum fixture", create=True)
        first = museum()
        second = Project(name="Fishery", items=[
            Document(kind="file", name="Pumps", text="CP-00781 was cancelled by Ivo."),
            Document(kind="file", name="Netting", text="CP-00780 belongs to Sam."),
            Document(kind="memory", memory_type="style", name="Other voice", text="Use nautical metaphors."),
        ])
        vault.commit(lambda archive: archive.projects.extend([first, second]))
        self.active = ProjectView(vault, first.id, token)
        self.other = ProjectView(vault, second.id, token)

    async def lookup(self, question, *, view=None, memory=True):
        view = view or self.active
        result = await view.search(question, chat=True, overview=True, memory=memory)
        self.assertTrue(result.semantic, "BGE failed or fell back to keywords")
        return result

    async def test_only_the_writing_preference_reaches_unrelated_drafts(self):
        for draft in DRAFTS:
            for memory in (True, False):
                with self.subTest(draft=draft, memory=memory):
                    result = await self.lookup(draft, memory=memory)
                    sources = result.context(self.active.project)["matches"]
                    notes = [(s["name"], s["match"]) for s in sources if s["kind"] == "memory"]
                    self.assertEqual(notes, [("Voice", "preference")] if memory else [])

    async def test_paraphrases_reach_the_right_passage_without_keyword_overlap(self):
        for question, expected in PARAPHRASES:
            with self.subTest(question=question):
                result = await self.lookup(question)
                self.assertEqual([p.name for p in result.passages[:1]], [expected])
                self.assertEqual(result.matches[0], "semantic")

    async def test_exact_record_survives_project_switch_and_separator_changes(self):
        for view, code, target in [
            (self.active, "cp–00781", "Lift"),
            (self.other, "CP 00781", "Pumps"),
            (self.active, "cp_0781", "Blinds"),
            (self.active, "CP00781", "Lift"),
            (self.active, "CP-00780", None),
        ]:
            with self.subTest(code=code):
                result = await self.lookup(f"What's the status of {code}?", view=view)
                self.assertEqual([p.name for p in result.passages], [target] if target else [])

    async def test_shared_numeric_part_needs_clarification(self):
        question = "What happened to case 00781?"
        result = await self.lookup(question)
        self.assertTrue(clarify_ids(question, result.passages))
