"""Interpreter for an approved, immutable snapshot of an Agent mode workflow.

The caller owns the clock, vault transaction, overall timeout and one-shot
consumption of Inbox checkpoints. No input, output or model reply can name a
new tool, change a connection or populate a public search field.
"""
import asyncio
import hashlib
import json
import re
from contextlib import aclosing
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from . import agent, connectors, skills
from .agent_decision import Decision, DecisionRequest, decision_response
from .agent_templates import MAX_GRAPH_BYTES
from .mcp_office import Call
from .research import research
from .research_sources import ResearchRequest
from .retrieval import ProjectView, clarify_ids, follow_up
from .vault import MAX_SKILL_BYTES, SkillId, Vault
from .web_fetch import WebError, validate_url
from .web_lookup import WebRequest
from .workflows import WorkflowRequest, run_workflow


class BackgroundError(ValueError):
    """Only fixed, user-facing errors are safe to surface outside the interpreter."""


_MAX_STEPS = 20
_MAX_TEXT = 150_000
_PROGRESS = {
    "start": "Preparing input", "write": "Writing a draft", "project": "Checking project sources",
    "tool": "Checking a local tool", "specialist": "Preparing and checking a draft",
    "decision": "Checking the decision", "review": "Preparing review", "output": "Finishing the result",
    "web": "Checking web sources", "research": "Running Deep Research",
}
# A research progress packet's detail can contain queries, source names and
# generated headings. Only Fold's generic labels may leave the stream.
_PUBLIC_STAGES = {
    "Searching the web", "Reading a web page", "Writing from sources", "Rechecking citations and figures",
    "Planning searches", "Search unavailable", "Evaluating sources", "Checking comparison coverage",
    "Page unavailable", "Comparing sources", "Checking evidence", "Outlining report", "Revising summary",
    "Comparing findings", "Revising comparison", "Writing report", "Revising report",
}
_NUMBERED_STAGE = re.compile(r"(?:Search [1-4] of [1-4]|Page [1-8] of [1-8]|"
                             r"(?:Writing|Revising) section [1-6] of [1-6])")
_CALL = TypeAdapter(Call)
_ID = Annotated[str, Field(pattern=r"^[a-f0-9-]{36}$")]
_COORD = Annotated[float, Field(ge=-1e6, le=1e6)]


def _number(text: str):
    value = text.strip()
    if len(value) <= 100 and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", value):
        return Decimal(value)
    return None


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              hide_input_in_errors=True, allow_inf_nan=False)


class _Position(_Record):
    x: _COORD
    y: _COORD


class Step(_Record):
    id: _ID
    kind: Literal["start", "write", "project", "tool", "specialist", "decision",
                  "review", "output", "web", "research"]
    title: str = Field(max_length=60, pattern=r"\S")
    position: _Position
    prompt: str = Field(max_length=4000)
    skills: list[SkillId] = Field(max_length=3)
    tool: connectors.Tool
    incoming: bool = False
    mode: Literal["meeting", "brief", "edit"]
    rule: Literal["ai", "contains", "above"]
    webMode: Literal["search", "page"] = "search"
    searches: int = Field(default=2, ge=1, le=4)
    pages: int = Field(default=4, ge=0, le=8)

    def public_request(self):
        if self.kind == "web":
            value = self.prompt.strip()
            if self.webMode == "search" and re.match(r"[a-z][a-z0-9+.-]*:", value, re.I):
                raise ValueError("Use search terms or choose Read a page.")
            return WebRequest(kind=self.webMode, value=value)
        if self.kind == "research":
            return ResearchRequest(topic=self.prompt.strip(), searches=self.searches, pages=self.pages,
                                   mode="deep", approved=True)
        raise ValueError("This is not a public node.")

    @model_validator(mode="after")
    def check_fields(self):
        if self.kind in ("web", "research"):
            self.public_request()  # Validate the fixed payload locally without DNS or network access.
        if self.kind in ("write", "project", "decision") and not self.prompt.strip():
            raise ValueError("Add node instructions.")
        if self.kind == "decision" and (len(self.prompt) > 1000 or
                                       self.rule == "above" and _number(self.prompt) is None):
            raise ValueError("Check the decision rule.")
        if self.incoming and (self.kind != "tool" or self.tool not in ("find_passages", "summarize_csv")):
            raise ValueError("Check the tool input.")
        if self.skills and (self.kind not in ("write", "project") or len(set(self.skills)) != len(self.skills)
                            or any(i.startswith("tab/") for i in self.skills)):
            raise ValueError("Use supported library skills.")
        return self

    def ports(self):
        if self.kind == "decision":
            return ("yes", "no")
        return () if self.kind == "output" else ("next",)


class _Link(_Record):
    source: _ID = Field(alias="from")
    to: _ID
    port: Literal["yes", "no", "next"]


class BackgroundGraph(_Record):
    version: int = Field(ge=1, le=1)
    steps: list[Step] = Field(min_length=2, max_length=_MAX_STEPS)
    links: list[_Link] = Field(min_length=1, max_length=2 * _MAX_STEPS)

    @property
    def first(self):
        return next(s for s in self.steps if s.kind == "start")

    def successor(self, step: Step, via="next"):
        target = next(l.to for l in self.links if l.source == step.id and l.port == via)
        return next(s for s in self.steps if s.id == target)

    @model_validator(mode="after")
    def check_paths(self):
        nodes = {s.id: s for s in self.steps}
        if len(nodes) != len(self.steps) or sum(s.kind == "start" for s in self.steps) != 1:
            raise ValueError("Check the node IDs and starting point.")
        ports = {(s.id, p) for s in self.steps for p in s.ports()}
        for link in self.links:
            if (link.source, link.port) not in ports or link.to not in nodes:
                raise ValueError("Invalid connection.")
            ports.remove((link.source, link.port))
        if ports:
            raise ValueError("Connect all paths to outputs.")
        active, visited = set(), set()

        def walk(s):
            if s.id in active:
                raise ValueError("The workflow contains a loop.")
            if s.id in visited:
                return
            active.add(s.id)
            for port in s.ports():
                walk(self.successor(s, port))
            active.remove(s.id)
            visited.add(s.id)

        walk(self.first)
        if visited != set(nodes):
            raise ValueError("Disconnected nodes.")
        if len(self.model_dump_json(by_alias=True, exclude_unset=True).encode()) > MAX_GRAPH_BYTES:
            raise ValueError("Workflow is too large.")
        return self


def _json(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=False, allow_nan=False)


def _tool_call(s: Step, args: dict, text: str):
    if s.incoming:
        if not text.strip() or len(text) > 24_000:
            raise BackgroundError("Use 1–24,000 characters for this tool.")
        if set(args) != ({"phrase"} if s.tool == "find_passages" else set()):
            raise BackgroundError("Check the tool’s input binding and search phrase.")
        name = "Previous step.txt" if s.tool == "find_passages" else "Previous step.csv"
        args = dict(args, tool=s.tool, name=name, text=text)
    if args.get("tool") != s.tool:
        raise BackgroundError("Select the exact tool inputs again.")
    try:
        # The same discriminated union and ISO date validation as /api/connectors/review.
        return _CALL.validate_json(_json(args))
    except (TypeError, ValueError):
        raise BackgroundError("Check this tool’s required fields, files and dates.") from None


def _selected(s: Step, vault: Vault):
    if not s.skills:
        return []
    available = {item.id: item for item in (*skills.bundled(), *vault.data.skills)}
    if any(key not in available for key in s.skills):
        raise BackgroundError("A workflow skill is missing. Choose an available skill and schedule again.")
    selected = [available[key] for key in s.skills]
    if sum(len(item.instructions.encode()) for item in selected) > MAX_SKILL_BYTES:
        raise BackgroundError("Shorten the selected skills to 24 KiB per node.")
    return selected


def validate_config(graph: BackgroundGraph, source: str, project: str, memory: bool, vault: Vault, tools: dict):
    """Reject invalid inputs before scheduling, and again on each invocation."""
    if vault.data is None:
        raise BackgroundError("Unlock the vault before running this workflow.")
    first = graph.successor(graph.first)
    if len(source) > 24_000 or (not source.strip() and first.kind not in ("web", "research")
                               and not (first.kind == "tool" and not first.incoming)):
        raise BackgroundError("Add an input of up to 24,000 characters.")
    if any(s.kind == "project" for s in graph.steps):
        if not project or not any(p.id == project for p in vault.data.projects):
            raise BackgroundError("The selected project is missing. Select a project and schedule again.")
    elif project or memory:
        raise BackgroundError("Only project nodes can use a project or personal memory.")
    if set(tools) != {s.id for s in graph.steps if s.kind == "tool"}:
        raise BackgroundError("Provide inputs for exactly the selected local tools.")
    try:
        size = len(_json(tools).encode())
    except (TypeError, ValueError, RecursionError):
        raise BackgroundError("Check the inputs for each tool.") from None
    if size > 192 * 1024:
        raise BackgroundError("Reduce the tool inputs to 192 KiB in total.")
    for s in graph.steps:
        if s.kind == "tool":
            if not isinstance(tools[s.id], dict):
                raise BackgroundError("Check the inputs for each tool.")
            _tool_call(s, tools[s.id], "Check required fields")
        _selected(s, vault)


def _scope(graph, vault, project, memory):
    """Catch source changes during a run, including across restart or relock."""
    if vault.data is None:
        raise BackgroundError("The vault was locked. Start a fresh run.")
    digest = hashlib.sha256()
    if project:
        current = next((p for p in vault.data.projects if p.id == project), None)
        if current is None:
            raise BackgroundError("The project was deleted. Choose a project and schedule again.")
        for item in current.items:
            if (item.kind == "memory" or item.requires_memory) and not memory:
                continue
            if item.kind == "memory" and item.memory_type == "reference":
                continue
            digest.update(item.model_dump_json().encode())
    for s in graph.steps:
        for skill in _selected(s, vault):
            digest.update(skill.model_dump_json().encode())
    return digest.hexdigest()


async def _collect(events, failure, progress=None):
    """Consume Fold's existing NDJSON streams. Never publish partial output."""
    chunks, sources, usage = [], [], {}
    done = False
    async with aclosing(events):
        async for event in events:
            data = json.loads(event)
            if data.get("error"):
                raise BackgroundError(failure)
            if progress and isinstance(data.get("progress"), dict):
                label = data["progress"].get("label")
                if isinstance(label, str) and (label in _PUBLIC_STAGES or _NUMBERED_STAGE.fullmatch(label)):
                    progress(label)
            if data.get("text"):
                chunks.append(data["text"])
            if "sources" in data:
                sources = data["sources"]
            if "usage" in data:
                usage = data["usage"]
            if data.get("done"):
                done = True
                break
    text = "".join(chunks).strip()
    if not done or not text:
        raise BackgroundError(failure)
    return text, sources, usage


def _notice(s):
    request = s.public_request()
    if isinstance(request, ResearchRequest):
        source = "It may open public results." if request.pages else "It uses search excerpts only."
        search = "search" if request.searches == 1 else "searches"
        page = "page read" if request.pages == 1 else "page reads"
        return (f"Deep Research · {request.topic}\n\n"
                f"Up to {request.searches} {search} and {request.pages} {page}. "
                f"Fold plans queries locally from the topic and searches Mwmbl. {source} "
                "Failed attempts count toward the limits. A lookup can follow up to four redirects.")
    title = "Read this public page, including any query parameters" if request.kind == "page" else "Search Mwmbl"
    return f"{title}\n\n{request.value}\n\nOne lookup can follow up to four redirects."


async def _public(state, s, progress):
    """No incoming text, chat history, skills, secrets or project scope here."""
    from .api import ResearchModel

    request = s.public_request()
    model = ResearchModel(state)  # Acquire state.slot only around local inference.
    failure = "No complete cited response. Check the public request, connection or research budget."
    if isinstance(request, ResearchRequest):
        async with state.research_gate:
            text, sources, usage = await _collect(research(model, request), failure, progress)
        searches, pages = usage.get("searches", 0), usage.get("pages", 0)
        if (type(searches) is not int or not 0 <= searches <= request.searches or
                type(pages) is not int or not 0 <= pages <= request.pages):
            raise BackgroundError(failure)
        status = f"{searches}/{request.searches} searches · {pages}/{request.pages} page reads"
        if "### Research limits" in text.splitlines():
            status = "Incomplete report · " + status
        page = False
    else:
        page = request.kind == "page"
        prompt = ("Summarize this page." if page else
                  f"Summarize what the search excerpts support about {request.value}. Cite each claim and flag uncertainties.")
        chat = agent.Chat(messages=[agent.Message(role="user", text=prompt)], web=request)
        text, sources, _ = await _collect(agent.complete(model, chat), failure, progress)
        searches, pages = (0, 1) if page else (1, 0)
        status = "1 page read" if page else "1 search"
    if not sources:
        raise BackgroundError(failure)
    refs, evidence, links = [], [], []
    for i, card in enumerate(sources, 1):
        # A clickable citation must come from the retrieval worker. Never
        # interpret a URL embedded in generated text or a source excerpt.
        try:
            url = validate_url(card["url"])
        except WebError:
            raise BackgroundError(failure) from None
        category = "Page read" if card.get("read", page) else "Search excerpt"
        title = "".join(c if c.isprintable() else " " for c in card["title"]).strip() or url
        line = f"[{i}] {title} · {category} · {url}"
        links.append({"title": title, "url": url})
        refs.append(line)
        evidence.append(line + "\n" + (card.get("writerExcerpt") or card["excerpt"]))
    credit = "" if page else "\n\nSearch via Mwmbl · CC BY-NC-SA 4.0"
    result = text + "\n\n## Sources\n" + "\n".join(refs) + credit
    return result, {"message": status, "evidence": "\n\n".join(evidence) + credit,
                    "sources": links, "searches": searches, "pages": pages}


async def _local(state, s, text, project, memory):
    if len(text) > 24_000:
        raise BackgroundError("Shorten the incoming material for this step to 24,000 characters.")
    if state.stopping or state.model.state != "ready":
        raise BackgroundError("The local model is unavailable. Try again when it is ready.")
    if s.kind == "specialist":
        task = WorkflowRequest(kind=s.mode, text=text)
        draft, _, _ = await _collect(run_workflow(state.agent, task), "No draft passed the specialist checks.")
        return draft, {"message": "Specialist checks passed"}

    selected = _selected(s, state.vault)
    scope = agent.ProjectScope(id=project, memory=memory) if s.kind == "project" else None
    attachment = agent.Attachment(name="Previous step.txt", text=text) if text else None
    message = agent.Message(role="user", text=s.prompt, file=attachment)
    try:
        chat = agent.Chat(messages=[message], agent_step=True, project=scope,
                          skills=[skills.SkillRef(id=item.id) for item in selected])
        instructions = chat.skill_prompt(selected) if selected else ""
    except ValueError:
        raise BackgroundError("The writer needs a shorter input or fewer skills. Reduce them and try again.") from None
    context, view = None, None
    row = {"message": "Draft prepared"}
    if scope:
        view = ProjectView(state.vault, project, None)
        query = follow_up(chat.messages)
        hits = await view.search(query, memory=memory, overview=True, chat=True)
        view.check()
        if not hits.passages or clarify_ids(query, hits.passages):
            raise BackgroundError("No matching project evidence. Check the project and question.")
        context = hits.context(view.project)
        row = {
            "message": f"{len(hits.passages)} project references",
            "documents": list(dict.fromkeys(hit.document for hit in hits.passages)),
            "evidence": "\n\n".join(f"[{i}] {hit.name} · {hit.section}\n{hit.excerpt}"
                                    for i, hit in enumerate(hits.passages, 1)),
        }
    draft, _, _ = await _collect(agent.complete(state.agent, chat, context=context, skill_prompt=instructions),
                                 "The writer could not complete a checked draft. Review the inputs and try again.")
    if view:
        view.check()
    return draft, row


def _metric(call, result):
    """Only parse the fixed server-generated headline, never document rows."""
    first, _, tail = result.partition("\n")
    if call.tool == "count_weekdays":
        found = re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})*) weekdays · [0-9]{1,3}(?:,[0-9]{3})* calendar days", first)
        if found and tail == f"{call.start} through {call.end}, inclusive. Holidays are not checked.":
            return found[1].replace(",", "")
    if call.tool == "compare_sheets":
        heading = f"{call.value} by {call.key} · Net change "
        if first.startswith(heading) and tail.startswith(f"Earlier · {call.sheet} · "):
            found = re.fullmatch(r"([+-][0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{1,8})?)"
                                 r"(?: \([+-][0-9]+\.[0-9]{2}%\))?(?: [A-Z]{3}| [$£€¥])?", first[len(heading):])
            if found:
                return found[1].replace(",", "")
    return None


async def _approved_tool(state, call):
    # A fresh Inbox approval spends only this immutable call. This does not read
    # or create any browser grant. Reuse the same bounded stdio server as chat.
    if not hasattr(state, "connector_tabs"):
        state.connector_tabs = {}
    if not hasattr(state, "connector_workers"):
        state.connector_workers = asyncio.Semaphore(2)
    try:
        async with asyncio.timeout(18), state.connector_workers:
            result = await connectors.invoke(call)
    except Exception:
        raise BackgroundError("The local MCP tool could not complete its request. Check the inputs and try again.") from None
    names = ([item.name for item in call.files] if hasattr(call, "files") else
             [getattr(call, key) for key in ("name", "sheet", "other_name", "other_sheet") if hasattr(call, key)])
    suffix = "\n\nSource · " + " · ".join(names) if names else ""
    return result + suffix, _metric(call, result)


async def _branch(state, s, text, metric):
    rule = s.prompt.strip()
    if s.rule == "contains":
        match = rule.lower() in text.lower()
        return ("yes" if match else "no"), ("Phrase found." if match else "Phrase absent."), ""
    if s.rule == "above":
        value = (metric or text).strip()
        n = _number(value)
        if n is None:
            return "uncertain", "Check the number and choose a path.", ""
        higher = n > _number(rule)
        return ("yes" if higher else "no"), value + (" > " if higher else " ≤ ") + rule, ""
    if len(text) > 20_000:
        raise BackgroundError("Shorten the decision input to 20,000 characters.")
    job = DecisionRequest(question=rule, text=text)
    async with aclosing(decision_response(state, job)) as stream:
        choice = Decision.model_validate_json(await anext(stream))
    return choice.decision, choice.reason, choice.quote


def _delivery(status, text, trace, detail="", checkpoint=None):
    data = {"status": status, "text": text, "trace": trace, "detail": detail, "checkpoint": checkpoint or {}}
    if len(text) > _MAX_TEXT or len(_json(data).encode()) > 1024 * 1024:
        raise BackgroundError("This result is too large for the Inbox. Use a smaller input or a shorter workflow.")
    return data


async def execute(state, graph: BackgroundGraph, source: str, project: str, memory: bool, tools: dict,
                  *, checkpoint=None, answer=None, progress=lambda id, message: None, online=False):
    """Run until a final result or a durable human approval boundary."""
    try:
        validate_config(graph, source, project, memory, state.vault, tools)
        return await _execute(state, graph, source, project, memory, tools, checkpoint or {}, answer, progress, online)
    except BackgroundError:
        raise
    except Exception:
        # Never pass model or connector exceptions through to the Inbox/logs.
        raise BackgroundError("This step could not finish. Check the inputs and try again.") from None


async def _execute(state, graph, source, project, memory, tools, checkpoint, answer, progress, online):
    vault = state.vault
    generation = vault.generation
    data = vault.data
    scope = _scope(graph, vault, project, memory)
    stale = "The workflow or its sources changed. Start a fresh run."

    def check():
        nonlocal data
        if state.stopping or vault.generation != generation or vault.data is None:
            raise BackgroundError("The vault or app closed. Start a fresh run.")
        if data is not vault.data:
            if scope != _scope(graph, vault, project, memory):
                raise BackgroundError(stale)
            data = vault.data

    def stamp(payload):
        # The encrypted checkpoint is server-owned. Bind reviews to the exact
        # inputs, path, originating step and scope even across an app restart.
        snapshot = [graph.model_dump(by_alias=True), source, project, memory, tools, scope, online, payload]
        return hashlib.sha256(_json(snapshot).encode()).hexdigest()

    resume = dict(checkpoint)
    current, text, trace = graph.first, source.strip(), []
    if resume:
        digest = resume.pop("stamp", None)
        if digest != stamp(resume) or not isinstance(answer, str):
            raise BackgroundError(stale)
        current = next(s for s in graph.steps if s.id == resume["id"])
        text, trace = resume["text"], list(resume["trace"])
    elif answer is not None:
        raise BackgroundError("There is no pending approval for this run.")

    def pause(kind, detail, shown):
        saved = {"id": current.id, "kind": kind, "text": text, "trace": trace}
        saved["stamp"] = stamp(saved)
        return _delivery(kind, shown, trace, detail, saved)

    def stage(label):
        progress(current.id, f"Step {len(trace) + 1} · {label}")

    metric = None
    while len(trace) < _MAX_STEPS:
        check()
        s = current
        stage(_PROGRESS[s.kind])
        via, row = "next", {"message": "Completed"}
        previous, metric = metric, None
        if s.kind == "start":
            row["message"] = f"{len(text):,} input characters"
        elif s.kind == "review":
            if not resume:
                return pause("review", s.prompt or "Review and edit before continuing.", text)
            if not answer.strip() or len(answer) > _MAX_TEXT:
                raise BackgroundError("Check the edited text before continuing.")
            text = answer
            row["message"] = "Reviewed by you"
        elif s.kind == "decision":
            if resume:
                if answer not in ("yes", "no"):
                    raise BackgroundError("Choose the Yes or No path.")
                via, reason, evidence = answer, "Path chosen by you.", ""
            else:
                via, reason, evidence = await _branch(state, s, text, previous)
                if via == "uncertain":
                    question = f"Above {s.prompt.strip()}?" if s.rule == "above" else s.prompt
                    return pause("choice", question + "\n" + reason, text)
            row = {"message": f"{via.title()} · {reason}", "evidence": evidence}
        elif s.kind == "tool":
            call = _tool_call(s, tools[s.id], text)
            if not resume:
                return pause("tool", "Review the exact local MCP inputs. Allow this call once?",
                             call.model_dump_json(indent=2))
            if answer != "approve":
                raise BackgroundError("Approve this tool’s exact inputs to continue.")
            result, metric = await _approved_tool(state, call)
            text = result if s.incoming else "\n\n".join(filter(None, (text, result)))
            row["message"] = "Approved once · Read only"
        elif s.kind in ("web", "research"):
            if not resume and not online:
                return pause("online", "Approve this public request once? Other node inputs stay local.", _notice(s))
            if resume and answer != "approve":
                raise BackgroundError("Approve the public request to continue.")
            result, row = await _public(state, s, stage)
            text = "\n\n".join(filter(None, (text, result)))
        elif s.kind in ("project", "write", "specialist"):
            async with state.slot:
                check()
                text, row = await _local(state, s, text, project, memory)
        elif s.kind == "output":
            row["message"] = "Ready for review"
        check()
        if len(text) > _MAX_TEXT:
            raise BackgroundError("This workflow produced more than 150,000 characters. Shorten it and try again.")
        trace.append({"id": s.id, "kind": s.kind, "title": s.title, **row})
        if s.kind == "output":
            return _delivery("done", text, trace)
        resume = {}
        current = graph.successor(s, via)
    raise BackgroundError("This workflow reached the step limit.")
