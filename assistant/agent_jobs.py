"""Encrypted background workflows. A durable claim precedes every external action.

The browser approves an immutable snapshot. The clock and Inbox use the same
entry point. A crash or lock never automatically repeats an in-flight call.
"""
import asyncio
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, TypeAdapter, ValidationError

from . import agent_background as engine
from .agent_templates import MAX_GRAPH_BYTES
from .schedules import advance, cancel_job
from .vault import AgentSchedule, Archive, Delivery, Record, TemplateId, Vault, find, uid

router = APIRouter(prefix="/api/agent/inbox")
WAITING = frozenset(("choice", "review", "online", "tool"))
MAX_JOBS = 30
MAX_HISTORY = 100
MAX_RESULT = 1024 * 1024


class PublicNode(Record):
    id: str
    kind: Literal["search", "page", "research"]
    query: str
    searches: int
    pages: int


def public_scope(graph):
    return [PublicNode(id=s.id, kind="research" if s.kind == "research" else s.webMode,
                       query=s.prompt.strip(), searches=s.searches if s.kind == "research" else 0,
                       pages=s.pages if s.kind == "research" else 0)
            for s in graph.steps if s.kind in ("web", "research")]


class Create(Record):
    op: Literal["create"]
    name: str = Field(min_length=1, max_length=80)
    graph: str = Field(max_length=MAX_GRAPH_BYTES)
    source: str = Field(default="", max_length=24000)
    project: str = Field(default="", max_length=32)
    memory: bool = False
    tools: dict[str, dict] = Field(default_factory=dict, max_length=20)
    due: float = Field(ge=0, allow_inf_nan=False)
    repeat: Literal["once", "daily", "weekly"]
    approved: bool
    grants: list[PublicNode] = Field(default_factory=list, max_length=20)


class ListItems(Record):
    op: Literal["list", "count"]
    query: str = Field(default="", max_length=200)


class ReadItem(Record):
    op: Literal["detail", "read", "archive", "restore", "delete", "stop"]
    id: TemplateId


class Respond(Record):
    op: Literal["answer"]
    id: TemplateId
    revision: TemplateId
    answer: str = Field(min_length=1, max_length=150000)


class ManageJob(Record):
    op: Literal["pause", "enable", "remove", "run"]
    id: TemplateId


COMMAND = TypeAdapter(Annotated[Create | ListItems | ReadItem | Respond | ManageJob,
                                Field(discriminator="op")])


def _active(v: Vault, item: Delivery):
    return item.status == "running" and item.job in v.jobs and v.agent_progress.get(item.job, (None,))[0] == item.id


def _delivery(v: Vault, item: Delivery, *, full=False):
    row = item.model_dump(exclude={"checkpoint", "trace", "text"})
    if item.status == "running":
        if _active(v, item):
            row["detail"] = v.agent_progress[item.job][1]
        else:
            row.update(status="stopped", detail="Interrupted by a lock or restart. Run again from Schedules.")
    row["preview"] = " ".join((item.text or row["detail"])[:220].split())[:135]
    if full:
        row["text"] = item.text
        row["trace"] = [{k: entry[k] for k in ("kind", "title", "message", "evidence", "sources") if k in entry}
                        for entry in item.trace]
    return row


def _counts(v: Vault):
    items = [i for i in v.data.inbox if not i.archived]
    return {"unread": sum(not i.read and not _active(v, i) for i in items),
            "waiting": sum(i.status in WAITING for i in items),
            "running": sum(_active(v, i) for i in items)}


def _snapshot(v: Vault, query: str):
    q = query.casefold().strip()
    rows = [_delivery(v, item) for item in v.data.inbox
            if not q or any(q in field.casefold() for field in (item.name, item.detail, item.text, item.status))]
    names = {p.id: p.name for p in v.data.projects}
    jobs = []
    for job in v.data.agent_schedules:
        graph = engine.BackgroundGraph.model_validate_json(job.graph)
        jobs.append({"id": job.id, "name": job.name, "due": job.due, "enabled": job.enabled,
                     "completed": job.completed, "repeat": job.repeat, "online": job.online,
                     "memory": job.memory, "project": names.get(job.project, ""),
                     "running": job.id in v.jobs, "waiting": bool(_waiting(v, job.id)),
                     "steps": [s.title for s in graph.steps], "public": public_scope(graph)})
    return {**_counts(v), "items": rows, "jobs": jobs, "background": v.background}


def _waiting(v: Vault, key: str):
    return next((i for i in v.data.inbox if i.job == key and i.status in WAITING), None)


def _trim(v: Vault, data: Archive, claiming=None):
    # Never evict a review or a live run. Keep recent terminal results within a
    # second byte budget so large reports cannot consume the whole project vault.
    data.inbox.sort(key=lambda i: i.updated, reverse=True)
    total = count = 0
    keep = []
    for item in data.inbox:
        if item.status == "running" and item.id != claiming and not _active(v, item):
            item.status = "stopped"
            item.detail = "Interrupted by a lock or restart. Run again from Schedules."
        if item.status not in WAITING and item.status != "running":
            count += 1
            total += len(item.model_dump_json().encode())
            if count > MAX_HISTORY or total > 8 * MAX_RESULT:
                continue
        keep.append(item)
    data.inbox = keep


def _log(vault, status, *, graph, ids, job, seconds=0, action="background", revision=None, trace=()):
    from .activity import record_background
    nodes = {s.id: s for s in graph.steps}
    steps = [nodes[key] for key in dict.fromkeys(ids) if key in nodes]
    rows = [row for row in trace if row["id"] in ids]
    record_background(vault, status, action=action, revision=revision, title=job.name,
                      searches=sum(row.get("searches", 0) for row in rows),
                      pages=sum(row.get("pages", 0) for row in rows), kinds=[s.kind for s in steps],
                      tools=[s.tool for s in steps if s.kind == "tool"], seconds=seconds,
                      project=bool(job.project), memory=job.memory, skills=sum(len(s.skills) for s in steps))


async def _perform(state, job, graph, item, checkpoint, answer):
    vault = state.vault
    revision = vault.data.activity_revision
    started = time.monotonic()
    visited = []
    task = asyncio.current_task()

    def progress(step_id, label):
        if vault.jobs.get(job.id) is task:
            if not visited or visited[-1] != step_id:
                visited.append(step_id)
            vault.agent_progress[job.id] = (item.id, label)

    try:
        try:
            async with asyncio.timeout(1800 if any(s.kind == "research" for s in graph.steps) else 600):
                result = await engine.execute(state, graph, job.source, job.project, job.memory, job.tools,
                                              checkpoint=checkpoint, answer=answer, online=job.online, progress=progress)
            finished = Delivery(id=item.id, job=job.id, name=job.name, created=item.created, project=job.project,
                                status=result["status"], text=result["text"], detail=result.get("detail", ""),
                                checkpoint=result.get("checkpoint") or {}, trace=result.get("trace", []))
            if finished.status == "done" and any(row["message"].startswith("Incomplete report") for row in finished.trace):
                finished.detail = "Research coverage was limited. Check the report and its sources before use."
            if len(finished.model_dump_json().encode()) > MAX_RESULT:
                raise engine.BackgroundError("This result is too large to store. Shorten the workflow inputs.")
        except Exception as exc:
            detail = "This workflow stopped before completion. Check the inputs and try again."
            if isinstance(exc, engine.BackgroundError):
                detail = str(exc)
            elif isinstance(exc, TimeoutError):
                detail = "The workflow reached its time limit. Try a smaller research budget or fewer steps."
            finished = Delivery(id=item.id, job=job.id, name=job.name, created=item.created,
                                project=job.project, status="failed", detail=detail)
        if vault.jobs.get(job.id) is not task:
            return

        def finish(data):
            data.inbox.remove(find(data.inbox, item.id))
            data.inbox.insert(0, finished)
            _trim(vault, data)

        try:
            vault.commit(finish)
        except HTTPException as exc:
            if exc.status_code == 413:
                # A full vault must not cause another run of the same public request.
                finished = Delivery(id=item.id, job=job.id, name=job.name, project=job.project,
                                    status="failed", detail="Vault full. Free space before running again.")
                vault.commit(finish)
            else:
                raise
        status = "waiting" if finished.status in WAITING else "completed" if finished.status == "done" else "failed"
        _log(vault, status, graph=graph, ids=visited, job=job, seconds=time.monotonic()-started,
             revision=revision, trace=finished.trace)
    except HTTPException:
        vault.lock()
    finally:
        if vault.jobs.get(job.id) is task:
            vault.jobs.pop(job.id, None)
            vault.agent_progress.pop(job.id, None)


def _start(state, job: AgentSchedule, *, pending=None, answer=None, create=False):
    v = state.vault
    if job.id in v.jobs or (not pending and _waiting(v, job.id)):
        raise HTTPException(409, "Resolve the current run in Agent Inbox first.")
    graph = engine.BackgroundGraph.model_validate_json(job.graph)
    item = Delivery(job=job.id, name=job.name, project=job.project)
    if pending:
        item.id, item.created = pending.id, pending.created
    now = time.time()

    def claim(data):
        if create:
            data.agent_schedules.insert(0, job)
        current = find(data.agent_schedules, job.id)
        if pending:
            data.inbox.remove(find(data.inbox, pending.id))
        elif current.enabled and current.due <= now:
            advance(current, now)
        data.inbox.insert(0, item)
        _trim(v, data, claiming=item.id)

    v.commit(claim)
    v.agent_progress[job.id] = (item.id, "Queued on this Mac")
    v.jobs[job.id] = asyncio.create_task(_perform(state, job, graph, item,
                                                 pending.checkpoint if pending else None, answer))


def tick_agents(state, now):
    v = state.vault
    for job in sorted(v.data.agent_schedules, key=lambda j: j.due):
        if job.enabled and job.due <= now and not _waiting(v, job.id):
            try:
                _start(state, job)
            except (HTTPException, ValidationError):
                # Stop the clock instead of repeatedly attempting an unsafe write.
                v.lock()
            return


def _create(state, cmd: Create):
    vault = state.vault
    now = time.time()
    if not cmd.approved:
        raise HTTPException(422, "Review the workflow and approve the encrypted snapshot.")
    if cmd.due and not now - 60 < cmd.due < now + 10 * 366 * 86400:
        raise HTTPException(422, "Choose a future time within ten years.")
    if len(vault.data.agent_schedules) >= MAX_JOBS:
        raise HTTPException(422, "Remove an old schedule first. The vault holds up to 30 agent schedules.")
    if len(cmd.graph.encode()) > MAX_GRAPH_BYTES:
        raise HTTPException(413, "Reduce the workflow to 64 KiB.")
    try:
        graph = engine.BackgroundGraph.model_validate_json(cmd.graph)
        engine.validate_config(graph, cmd.source, cmd.project, cmd.memory, vault, cmd.tools)
        if cmd.grants and public_scope(graph) != cmd.grants:
            raise HTTPException(422, "The public requests or limits changed. Review them again.")
        job = AgentSchedule(id=uid(), name=cmd.name, graph=cmd.graph, source=cmd.source,
                            project=cmd.project, memory=cmd.memory, online=bool(cmd.grants), tools=cmd.tools,
                            due=cmd.due or now, repeat=cmd.repeat)
    except engine.BackgroundError as exc:
        raise HTTPException(422, str(exc)) from None
    except (ValueError, RecursionError, TypeError):
        raise HTTPException(422, "Check the workflow, connections, skill choices and public inputs.") from None
    if job.due <= now:
        _start(state, job, create=True)
    else:
        vault.commit(lambda data: data.agent_schedules.insert(0, job))
    _log(vault, "completed", action="schedule", graph=graph, ids=[s.id for s in graph.steps], job=job)
    return {"id": job.id}


def _answer(state, cmd: Respond):
    v = state.vault
    item = find(v.data.inbox, cmd.id)
    if item.status not in WAITING or item.revision != cmd.revision:
        raise HTTPException(409, "That request changed or was already answered. Refresh the Inbox.")
    if ((item.status == "choice" and cmd.answer not in ("yes", "no"))
            or (item.status in ("tool", "online") and cmd.answer != "approve")
            or not cmd.answer.strip()):
        raise HTTPException(422, "Review the pending request before continuing.")
    _start(state, find(v.data.agent_schedules, item.job), pending=item, answer=cmd.answer)


def _manage(state, cmd: ManageJob):
    v = state.vault
    job = find(v.data.agent_schedules, cmd.id)
    if cmd.op == "run":
        _start(state, job)
        return
    if cmd.op == "enable" and job.completed:
        raise HTTPException(409, "This schedule has finished. Use Run now for a new run.")

    def update(data):
        target = find(data.agent_schedules, job.id)
        if cmd.op == "remove":
            data.agent_schedules.remove(target)
            data.inbox = [i for i in data.inbox if i.job != job.id or
                          (i.status not in WAITING and not _active(v, i))]
        else:
            target.enabled = cmd.op == "enable"
            if cmd.op == "pause":
                for item in data.inbox:
                    if item.job == job.id and (item.status in WAITING or _active(v, item)):
                        _stop(item, "Schedule paused.")
        _trim(v, data)
    v.commit(update)
    if cmd.op != "enable":
        cancel_job(v, job.id)


def _stop(item: Delivery, detail: str):
    item.status, item.detail = "stopped", detail
    item.checkpoint, item.text, item.trace = {}, "", []
    item.updated, item.revision = time.time(), uid()
    item.read = True


def _modify(state, cmd: ReadItem):
    v = state.vault
    item = find(v.data.inbox, cmd.id)
    if cmd.op == "detail":
        return _delivery(v, item, full=True)
    if cmd.op in ("archive", "delete") and (_active(v, item) or item.status in WAITING):
        raise HTTPException(409, "Stop or finish this workflow first.")
    if cmd.op == "stop" and not (_active(v, item) or item.status in WAITING):
        raise HTTPException(409, "That run has already finished.")

    def update(data):
        target = find(data.inbox, cmd.id)
        if cmd.op == "stop":
            _stop(target, "Stopped by you.")
        elif cmd.op == "delete":
            data.inbox.remove(target)
        elif cmd.op == "read":
            target.read = True
        else:
            target.archived = cmd.op == "archive"
            target.read = True
        _trim(v, data)
    v.commit(update)
    if cmd.op == "stop":
        cancel_job(v, item.job)
        job = find(v.data.agent_schedules, item.job)
        _log(v, "stopped", graph=engine.BackgroundGraph.model_validate_json(job.graph),
             ids=[s["id"] for s in item.trace], job=job)
    return {"ok": True}


@router.post("")
async def inbox(request: Request):
    from .api import read_body
    state = request.app.state
    try:
        cmd = COMMAND.validate_json(await read_body(request, 2 * 1024 * 1024))
    except ValidationError:
        raise HTTPException(422, "Check the schedule, time and input lengths.") from None
    v: Vault = state.vault
    v.check(request.headers.get("x-fold-session", ""), touch=cmd.op not in ("list", "detail", "count"))
    if isinstance(cmd, ListItems):
        return _counts(v) if cmd.op == "count" else _snapshot(v, cmd.query)
    if isinstance(cmd, Create):
        return _create(state, cmd)
    if isinstance(cmd, Respond):
        _answer(state, cmd)
    elif isinstance(cmd, ManageJob):
        _manage(state, cmd)
    else:
        return _modify(state, cmd)
    return {"ok": True}
