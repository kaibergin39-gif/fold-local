"""Offline checks for approved, resumable Agent mode workflow snapshots."""
import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import FunctionModel

from assistant import agent_background as engine
from assistant.agent import packet
from assistant.agent_decision import Decision
from assistant.mcp_office import count_weekdays, find_passages, summarize_csv
from assistant.vault import Archive, Document, Project, Skill, Vault, uid
from assistant.web_lookup import WebSource


def step(kind, prompt="", **kwargs):
    return {"id": str(uuid4()), "title": kind.title(), "position": {"x": 0, "y": 2.5},
            "prompt": prompt, "skills": [], "mode": "brief", "rule": "ai",
            "kind": kind, "tool": "count_weekdays", **kwargs}


def chain(*middle):
    nodes = [step("start"), *middle, step("output")]
    links = [{"from": left["id"], "port": port, "to": right["id"]}
             for left, right in zip(nodes, nodes[1:])
             for port in (["yes", "no"] if left["kind"] == "decision" else ["next"])]
    return {"version": 1, "steps": nodes, "links": links}


def parse(data):
    return engine.BackgroundGraph.model_validate_json(json.dumps(data))


def graph(*middle):
    return parse(chain(*middle))


def branching(question, **kwargs):
    data = chain(step("decision", question, **kwargs))
    data["steps"][-1]["title"] = "Accepted"
    data["steps"].append(step("output", title="Declined"))
    data["links"][-1]["to"] = data["steps"][-1]["id"]
    return parse(data)


class SchemaTests(unittest.TestCase):
    def test_graph_must_be_connected_acyclic_and_bounded(self):
        for invalid in ("cycle", "loose", "duplicate ID", "missing branch", "extra edge", "bad target",
                        "unknown port", "version", "extra field", "oversize"):
            data = chain(step("decision", "Budget approved?"))
            nodes, links = data["steps"], data["links"]
            if invalid == "cycle":
                links[-1]["to"] = nodes[0]["id"]
            elif invalid == "loose":
                nodes.append(step("output"))
            elif invalid == "duplicate ID":
                nodes[-1]["id"] = nodes[0]["id"]
            elif invalid == "missing branch":
                links.pop()
            elif invalid == "extra edge":
                links.append(links[0])
            elif invalid == "bad target":
                links[-1]["to"] = str(uuid4())
            elif invalid == "unknown port":
                links[0]["port"] = "yes"
            elif invalid == "version":
                data["version"] = True
            elif invalid == "extra field":
                nodes[0]["url"] = "https://example.com/"
            else:
                data = chain(*(step("review") for _ in range(19)))
            with self.subTest(invalid), self.assertRaises(ValidationError):
                parse(data)

    def test_reject_unsafe_or_unusable_nodes_before_scheduling(self):
        for item in (step("research", "https://example.com/"), step("research", "Ocean", pages=9),
                     step("research", "Ocean", browser="render"),
                     step("web", "https://example.org/", webMode="page", browser="navigate", focus="terms"),
                     step("research", "Ocean", searches=0), step("web", "x" * 301),
                     step("web", "https://127.0.0.1/private", webMode="page"),
                     step("web", "http://example.com", webMode="page"),
                     step("web", "https://user:pass@example.com/", webMode="page"),
                     step("web", "https://example.com/", webMode="search"),
                     step("tool", incoming=True), step("tool", tool="remote"),
                     step("write", "Draft", skills=["tab/" + uid()]), step("project", " "),
                     step("decision", "12 days", rule="above")):
            with self.subTest(item["prompt"]), self.assertRaises(ValidationError):
                graph(item)


class InterpreterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.vault = Vault(Path(":memory:"))
        self.vault.data = Archive()
        self.state = SimpleNamespace(vault=self.vault, slot=asyncio.Lock(), research_gate=asyncio.Lock(),
                                     model=SimpleNamespace(state="ready"), agent=object(), stopping=False)
        self.enterContext(patch("assistant.retrieval.embeddings.installed", return_value=False))
        self.enterContext(override_allow_model_requests(False))
        self.calls = []
        self.visited = []
        self.progress = []

    async def run_graph(self, flow, source="Local notes", *, tools=None, project="", memory=False,
                        checkpoint=None, answer=None, online=False):
        def update(node_id, message):
            self.visited.append(node_id)
            self.progress.append(message)

        return await engine.execute(self.state, flow, source, project, memory, tools or {}, online=online,
                                    checkpoint=checkpoint, answer=answer, progress=update)

    def test_reject_invalid_bindings_and_missing_context(self):
        tool = step("tool", tool="find_passages", incoming=True)
        for flow, source, project, memory, tools in (
                (graph(), " ", "", False, {}), (graph(), "ok", "", True, {}),
                (graph(step("project", "Status")), "ok", uid(), False, {}),
                (graph(step("write", "Draft", skills=["vault/" + uid()])), "ok", "", False, {}),
                (graph(tool), "ok", "", False, {}),
                (graph(tool), "ok", "", False, {tool["id"]: {"phrase": "x", "text": "other"}}),
                (graph(), "ok", "", False, {tool["id"]: {}})):
            with self.assertRaises(engine.BackgroundError):
                engine.validate_config(flow, source, project, memory, self.vault, tools)
        static = step("tool")
        for args in ({"tool": "count_weekdays", "start": "2027-01-02", "end": "2027-01-01"},
                     {"tool": "shift_deadline", "start": "2027-01-02", "days": 1},
                     {"tool": "count_weekdays", "path": "/tmp/x"},
                     {"text": "x" * 192 * 1024}):
            with self.assertRaises(engine.BackgroundError):
                engine.validate_config(graph(static), "", "", False, self.vault, {static["id"]: args})

    async def test_tool_approval_survives_restart_and_one_shot_metric_branches(self):
        dates = {"tool": "count_weekdays", "start": "2027-03-01", "end": "2027-03-31"}
        invoke = self.enterContext(patch.object(engine.connectors, "invoke",
                                               side_effect=lambda c: count_weekdays(c.start, c.end)))
        node = step("tool")
        tools = {node["id"]: dates}
        flow = graph(node, step("decision", "22.99", rule="above"), step("review", "Check dates"))
        pending = await self.run_graph(flow, source="", tools=tools)
        self.assertEqual(pending["status"], "tool")
        self.assertEqual(json.loads(pending["text"]), dates)
        checkpoint = json.loads(json.dumps(pending["checkpoint"]))
        self.vault.lock()
        with self.assertRaisesRegex(engine.BackgroundError, "Unlock"):
            await self.run_graph(flow, "", tools=tools, checkpoint=checkpoint, answer="approve")
        self.vault.data = Archive()
        changed = {node["id"]: {**dates, "end": "2027-04-30"}}
        with self.assertRaisesRegex(engine.BackgroundError, "changed"):
            await self.run_graph(flow, "", tools=changed, checkpoint=checkpoint, answer="approve")
        invoke.assert_not_awaited()
        review = await self.run_graph(flow, "", tools=tools, checkpoint=checkpoint, answer="approve")
        self.assertEqual(review["status"], "review")
        self.assertIn("23 weekdays", review["text"])
        self.assertIn("Yes", review["trace"][2]["message"])
        self.assertFalse(self.state.slot.locked())
        done = await self.run_graph(flow, "", tools=tools, checkpoint=review["checkpoint"], answer="23 working days")
        self.assertEqual((done["status"], done["text"]), ("done", "23 working days"))
        self.assertEqual([e["id"] for e in done["trace"]], [s.id for s in flow.steps])
        self.assertEqual(self.state.connector_tabs, {})
        invoke.assert_awaited_once()

    async def test_real_stdio_supplier_quote_routes_on_net_change_only(self):
        tool = step("tool", tool="compare_sheets")
        quote = {"tool": "compare_sheets", "name": "original.csv", "sheet": "Current",
                 "text": "Service,Cost,Currency\nShipping,850.20,USD",
                 "other_name": "revised.csv", "other_sheet": "Proposed",
                 "other_text": "Service,Cost,Currency\nShipping,1420.75,USD",
                 "value": "Cost", "key": "Service"}
        tools = {tool["id"]: quote}
        flow = graph(tool, step("decision", "500", rule="above"), step("review"))
        source = "Cost by Service · Net change +0.50"
        pending = await self.run_graph(flow, source, tools=tools)
        self.assertEqual(pending["status"], "tool")
        self.assertEqual(json.loads(pending["text"]), quote)
        result = await self.run_graph(flow, source, tools=tools, checkpoint=pending["checkpoint"], answer="approve")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["trace"][2]["message"], "Yes · +570.55 > 500")
        self.assertIn("Shipping · B2 850.20 → B2 1,420.75", result["text"])

    async def test_incoming_tool_reviews_exact_input_and_never_uses_an_online_grant(self):
        invoke = self.enterContext(patch.object(engine.connectors, "invoke"))
        invoke.side_effect = lambda c: summarize_csv(c.text) if c.tool == "summarize_csv" else find_passages(c.text, c.phrase)
        for tool, text, fields in (("summarize_csv", "team,seats\nOps,12\nIT,3", {}),
                                   ("find_passages", "Send the draft on Tuesday.", {"phrase": "draft"})):
            node = step("tool", tool=tool, incoming=True)
            flow = graph(node)
            args = {"tools": {node["id"]: fields}, "online": True}
            waiting = await self.run_graph(flow, text, **args)
            self.assertEqual(waiting["status"], "tool")
            self.assertEqual(json.loads(waiting["text"])["text"], text)
            result = await self.run_graph(flow, text, **args, checkpoint=waiting["checkpoint"], answer="approve")
            self.assertIn("Source · Previous step.", result["text"])
            self.assertEqual(invoke.await_args.args[0].text, text)

    async def test_branch_checks_and_human_choice_do_not_rerun_the_model(self):
        for flow, source, expected in ((branching("DONE", rule="contains"), "Done today", "Accepted"),
                                       (branching("2.000000000000001", rule="above"), "2", "Declined")):
            done = await self.run_graph(flow, source)
            self.assertEqual(done["trace"][-1]["title"], expected)
        flow = branching("Was the order paid?")
        with patch("assistant.agent_decision.decide", return_value=Decision(
                decision="uncertain", quote="", reason="No payment evidence.")) as choose:
            pending = await self.run_graph(flow)
            self.assertEqual(pending["status"], "choice")
            self.assertIn("No payment evidence", pending["detail"])
            self.assertFalse(self.state.slot.locked())
            with self.assertRaises(engine.BackgroundError):
                await self.run_graph(flow, checkpoint=pending["checkpoint"], answer="approve")
            done = await self.run_graph(flow, checkpoint=pending["checkpoint"], answer="no")
            choose.assert_awaited_once()
        self.assertEqual(done["trace"][-1]["title"], "Declined")

    async def web(self, model, chat):
        self.calls.append(("web", chat.model_dump(), self.state.slot.locked()))
        yield packet(sources=[{"title": "Moon\nlanding", "url": "https://example.com/moon",
                               "excerpt": "Selection", "pageText": "Whole page"}])
        yield packet(text="Landed [1].")
        yield packet(done=True)

    async def research(self, model, job):
        self.calls.append(("research", job.model_dump(), self.state.slot.locked(), self.state.research_gate.locked()))
        yield packet(progress={"label": "Planning searches", "detail": job.topic})
        yield packet(progress={"label": "Search 1 of 3", "detail": "Private query"})
        yield packet(progress={"label": "Page 1 of 2", "detail": "Private title"})
        yield packet(progress={"label": "Writing section 1 of 2", "detail": "Private heading"})
        yield packet(progress={"label": "Writing section 1 of 2 · Private heading"})
        yield packet(progress={"label": "Private label"})
        yield packet(usage={"searches": 2, "pages": 1})
        yield packet(sources=[{"title": "Report", "url": "https://example.com/report",
                               "read": True, "excerpt": "Source", "writerExcerpt": "Writer selection"}])
        yield packet(text="Cited report [1].")
        yield packet(done=True)

    async def test_each_public_step_waits_and_only_fixed_public_values_go_out(self):
        flow = graph(step("web", "Apollo 11"), step("research", "Lunar samples", searches=3, pages=2))
        with patch.object(engine.agent, "complete", self.web), patch.object(engine, "research", self.research):
            pending = await self.run_graph(flow)
            self.assertEqual(pending["status"], "online")
            self.assertIn("Apollo 11", pending["text"])
            self.assertNotIn("Local notes", pending["text"])
            for modification in ({"source": "other"}, {"online": True}):
                with self.assertRaises(engine.BackgroundError):
                    await self.run_graph(flow, checkpoint=pending["checkpoint"], answer="approve", **modification)
            with self.assertRaises(engine.BackgroundError):
                altered = {**pending["checkpoint"], "id": flow.steps[2].id}
                await self.run_graph(flow, checkpoint=altered, answer="approve")
            self.assertFalse(self.calls)
            research = await self.run_graph(flow, checkpoint=pending["checkpoint"], answer="approve")
            self.assertEqual(research["status"], "online")
            self.assertIn("3 searches and 2 page reads", research["text"])
            self.assertNotIn("Local notes", research["text"])
            self.assertEqual(len(self.calls), 1)
            done = await self.run_graph(flow, checkpoint=research["checkpoint"], answer="approve")
        self.assertNotIn("Local notes", str(self.calls))
        self.assertEqual(self.calls[0][1]["web"], {"kind": "search", "value": "Apollo 11"})
        self.assertFalse(self.calls[0][2])
        self.assertEqual(self.calls[1], ("research", {"topic": "Lunar samples", "searches": 3, "pages": 2,
                                                    "mode": "deep", "approved": True}, False, True))
        self.assertFalse(self.state.research_gate.locked())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["text"].startswith("Local notes\n\nLanded [1]."))
        self.assertIn("[1] Moon landing · Search excerpt · https://example.com/moon", done["text"])
        self.assertIn("[1] Report · Page read · https://example.com/report", done["text"])
        self.assertIn("Mwmbl", done["text"])
        self.assertNotIn("Whole page", str(done))
        self.assertIn("Writer selection", done["trace"][2]["evidence"])
        self.assertIn("2/3 searches · 1/2 page reads", done["trace"][2]["message"])
        web, deep = done["trace"][1:3]
        self.assertEqual((web["searches"], web["pages"]), (1, 0))
        self.assertEqual((deep["searches"], deep["pages"]), (2, 1))
        self.assertEqual(web["sources"], [{"title": "Moon landing", "url": "https://example.com/moon"}])
        self.assertEqual(deep["sources"], [{"title": "Report", "url": "https://example.com/report"}])
        self.assertNotIn("Private", str(self.progress))
        self.assertNotIn("Lunar samples", str(self.progress))
        for label in ("Planning searches", "Search 1 of 3", "Page 1 of 2", "Writing section 1 of 2"):
            self.assertIn("Step 3 · " + label, self.progress)

    async def test_explicit_standing_permission_and_empty_input_for_page(self):
        source = WebSource(title="Ferries", url="https://ferries.example.org/",
                           text="Ferries sail from the central harbor every morning.")

        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            self.assertTrue(self.state.slot.locked())
            return ModelResponse(parts=[TextPart(source.text + " [1]")])

        async def lookup(request):
            self.assertEqual(request.model_dump(), {"kind": "page", "value": source.url})
            self.assertFalse(self.state.slot.locked())
            return [source]

        self.state.agent = Agent(FunctionModel(respond))
        flow = graph(step("web", source.url, webMode="page"))
        with patch("assistant.web_tools.run_lookup", lookup):
            done = await self.run_graph(flow, "", online=True)
        self.assertIn(source.text + " [1]", done["text"])
        self.assertIn("Page read", done["text"])
        self.assertNotIn("Mwmbl", done["text"])
        row = done["trace"][1]
        self.assertEqual(row["sources"], [{"title": source.title, "url": source.url}])
        self.assertEqual((row["searches"], row["pages"]), (0, 1))
        self.assertIn("Step 2 · Reading a web page", self.progress)
        self.assertIn("Step 2 · Writing from sources", self.progress)
        self.assertEqual(list(dict.fromkeys(self.visited)), [s.id for s in flow.steps])

    async def test_untrusted_citations_and_out_of_budget_counts_never_reach_the_inbox(self):
        flow = graph(step("research", "Transportation", searches=1, pages=0))
        for url, searches in (("http://example.org", 1), ("https://127.0.0.1/admin", 1),
                              ("https://example.org", True), ("https://example.org", 2)):
            async def report(model, job):
                yield packet(sources=[{"title": "Source", "url": url, "excerpt": "Selection"}])
                yield packet(usage={"searches": searches, "pages": 0})
                yield packet(text="Draft [1].")
                yield packet(done=True)

            with patch.object(engine, "research", report), self.assertRaises(engine.BackgroundError):
                await self.run_graph(flow, online=True)
            self.assertFalse(self.state.research_gate.locked())

    async def test_partial_or_uncited_results_are_not_sent_to_the_next_node(self):
        flow = graph(step("research", "Batteries"), step("review"))
        for issue in ("no sources", "no done", "error", "exception"):
            async def fail(model, job):
                if issue != "no sources":
                    yield packet(sources=[{"title": "Page", "url": "https://example.com/", "excerpt": "partial"}])
                yield packet(text="Private partial reply")
                if issue == "exception":
                    raise RuntimeError("Private exception")
                if issue == "error":
                    yield packet(error="Private error")
                if issue != "no done":
                    yield packet(done=True)

            with patch.object(engine, "research", fail), self.assertRaises(engine.BackgroundError) as caught:
                await self.run_graph(flow, online=True)
            self.assertNotIn("Private", str(caught.exception))
            self.assertFalse(self.state.research_gate.locked())
            self.assertNotIn(flow.steps[2].id, self.visited)

    async def test_project_scope_memory_skills_and_stale_review(self):
        source = Document(name="Travel notes", kind="file", text="Atlas travel allowance covers meals.")
        memory = Document(name="Atlas", kind="memory", text="Atlas travel allowance covers lodging.")
        reference = Document(name="Atlas", kind="memory", memory_type="reference", text="Atlas travel reference.")
        project = Project(name="Travel", items=[source, memory, reference])
        other = Project(name="Other", items=[Document(name="Atlas", text="Atlas travel expenses.", kind="file")])
        skill = Skill(id="vault/" + uid(), name="Style", description="", instructions="Use short bullets.")
        self.vault.data = Archive(projects=[project, other], skills=[skill])
        flow = graph(step("project", "What does the Atlas travel allowance cover?", skills=[skill.id]),
                     step("review"), step("write", "Draft an email"), step("specialist", mode="edit"))

        async def local(model, chat, *, context, skill_prompt):
            self.calls.append((chat, context, skill_prompt, self.state.slot.locked()))
            yield packet(text="Draft [1].")
            yield packet(done=True)

        async def specialist(model, job):
            self.calls.append((job.kind, job.text, self.state.slot.locked()))
            yield packet(text="Edited text.", draft={"title": "Edit"})
            yield packet(done=True)

        with patch.object(engine.agent, "complete", local), patch.object(engine, "run_workflow", specialist):
            first = await self.run_graph(flow, project=project.id)
            self.assertEqual(first["trace"][1]["documents"], [source.id])
            self.assertIn(skill.instructions, self.calls[0][2])
            self.assertTrue(self.calls[0][3])
            self.assertFalse(self.state.slot.locked())
            self.assertEqual(self.calls[0][1]["matches"][0]["kind"], "file")
            second = await self.run_graph(flow, project=project.id, memory=True)
            self.assertCountEqual(second["trace"][1]["documents"], [source.id, memory.id])
            self.vault.data = Archive.model_validate_json(self.vault.data.model_dump_json())
            self.vault.data.projects[0].items[1].text = "Changed memory."
            with self.assertRaisesRegex(engine.BackgroundError, "changed"):
                await self.run_graph(flow, project=project.id, memory=True,
                                     checkpoint=second["checkpoint"], answer="Reviewed")
            done = await self.run_graph(flow, project=project.id, checkpoint=first["checkpoint"], answer="Reviewed")
            self.assertEqual(done["text"], "Edited text.")
            chat, context, guidance, locked = self.calls[2]
            self.assertEqual(chat.messages[0].file.text, "Reviewed")
            self.assertEqual((chat.project, context, guidance, locked), (None, None, "", True))
            self.assertEqual(self.calls[3], ("edit", "Draft [1].", True))
            self.vault.data.skills.clear()
            with self.assertRaisesRegex(engine.BackgroundError, "skill is missing"):
                await self.run_graph(flow, project=project.id, checkpoint=first["checkpoint"], answer="Reviewed")

    async def test_cancel_active_writer_releases_slot_and_closes_stream(self):
        started = asyncio.Event()
        closed = asyncio.Event()

        async def hung(*args, **kwargs):
            try:
                started.set()
                await asyncio.Event().wait()
                yield packet(text="never")
            finally:
                closed.set()

        with patch.object(engine.agent, "complete", hung):
            active = asyncio.create_task(self.run_graph(graph(step("write", "Draft an email"))))
            await asyncio.wait_for(started.wait(), 2)
            active.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await active
        self.assertTrue(closed.is_set())
        self.assertFalse(self.state.slot.locked())

    async def test_changed_skill_stops_before_even_a_preapproved_public_request(self):
        skill = Skill(id="vault/" + uid(), name="Style", description="", instructions="Be concise.")
        self.vault.data = Archive(skills=[skill])
        flow = graph(step("write", "Prepare a note", skills=[skill.id]), step("web", "Lunar missions"))

        async def change(model, chat, **kwargs):
            self.vault.data = self.vault.data.model_copy(deep=True)
            self.vault.data.skills[0].instructions = "Different guidance."
            yield packet(text="Draft")
            yield packet(done=True)

        with patch.object(engine.agent, "complete", change), self.assertRaisesRegex(engine.BackgroundError, "changed"):
            await self.run_graph(flow, online=True)
        self.assertNotIn(flow.steps[2].id, self.visited)
        self.assertFalse(self.state.slot.locked())

    async def test_model_input_limit_fails_before_sending_a_truncated_draft(self):
        flow = graph(step("review"), step("write", "Prepare a note"))
        pending = await self.run_graph(flow)
        with patch.object(engine.agent, "complete") as complete, self.assertRaisesRegex(engine.BackgroundError, "24,000"):
            await self.run_graph(flow, checkpoint=pending["checkpoint"], answer="x" * 24_001)
        complete.assert_not_called()
        self.assertFalse(self.state.slot.locked())
