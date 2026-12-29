"""Authenticated local project operations. Access is scoped to an unlocked session."""
import asyncio
import time
from typing import Literal
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, ValidationError

from .agent import packet
from .documents import INDEX_LIMIT, MAX_FILE_BYTES, extract_text
from .library import answer
from .schedules import cancel_job, start_job
from .retrieval import ProjectView
from . import embeddings, vector_cache
from .vault import (Archive, Commitment, Document, Project, Record, ReviewedTask,
                    Schedule, TaskFields, Vault, find)

router = APIRouter(prefix="/api/projects")


class Unlock(Record):
    passphrase: str = Field(min_length=12, max_length=512)
    create: bool


class Command(Record):
    op: Literal["list", "choices", "workspace", "lock", "new", "rename", "delete", "read", "add", "edit", "remove", "forget",
                "search", "ask", "schedule", "run", "retry", "pause", "resume", "unschedule", "background",
                "commitments", "change_action", "remove_action", "remind"]
    project: str = Field(default="", max_length=32)
    item: str = Field(default="", max_length=32)
    name: str = Field(default="", max_length=255)
    text: str = Field(default="", max_length=INDEX_LIMIT)
    kind: Literal["memory", "chat", "reminder", "ask", "meeting", "brief", "edit"] = "memory"
    memory_type: Literal["fact", "style", "reference"] = "fact"
    requires_memory: bool = False
    revision: str = Field(default="", max_length=128)
    rows: list[ReviewedTask] = Field(default_factory=list, max_length=20)
    fields: TaskFields | None = None
    version: int = Field(default=0, ge=0)
    due: float = Field(default=0, allow_inf_nan=False)
    repeat: Literal["once", "daily", "weekly"] = "once"
    enabled: bool = False


async def parse(request, cls, limit):
    from .api import read_body
    try:
        return cls.model_validate_json(await read_body(request, limit))
    except ValidationError:
        raise HTTPException(422, "Check the fields and try again.") from None


def item_info(d: Document):
    return {"id": d.id, "name": d.name, "kind": d.kind, "added": d.added,
            "requires_memory": d.requires_memory, "size": len(d.text)}


def snapshot(v: Vault):
    return {"background": v.background, "projects": [
        {"id": p.id, "name": p.name, "answers": p.answers, "commitments": p.commitments,
         "items": [{**item_info(d), "memory_type": d.memory_type} for d in p.items],
         "schedules": [{**s.model_dump(), "running": s.id in v.jobs} for s in p.schedules]}
        for p in v.data.projects]}


@router.get("/status")
async def status(request: Request):
    return {"exists": request.app.state.vault.path.exists()}


@router.post("/unlock")
async def unlock(request: Request):
    v: Vault = request.app.state.vault
    payload = await parse(request, Unlock, 4096)
    if not payload.passphrase.strip():
        raise HTTPException(422, "Use a passphrase of at least 12 characters.")
    token = await v.unlock(payload.passphrase, payload.create)
    return {**snapshot(v), "token": token, "activity_mode": v.data.activity_mode,
            "activity_revision": v.data.activity_revision, "activity_titles": v.data.activity_titles}


def clean(value, size):
    if not value.strip() or len(value.strip()) > size:
        raise HTTPException(422, f"Enter between 1 and {size:,} characters.")
    return value.strip()


def add_item(v, pid, item):
    def write(data):
        project = find(data.projects, pid)
        if len(project.items) >= 200:
            raise HTTPException(422, "Up to 200 items fit in one project.")
        if any(d.text == item.text for d in project.items):
            raise HTTPException(409, "This text is already in the project.")
        project.items.insert(0, item)
    v.commit(write)
    v.indexes.pop(pid, None)


def reminder_text(task: Commitment):
    return " · ".join(field for field in [task.task, task.owner, task.due] if field)


def update_actions(project: Project, cmd: Command, cancel: list[str]):
    if cmd.op == "commitments":
        if not cmd.rows or len(project.commitments) + len(cmd.rows) > 500:
            raise HTTPException(422, "Select actions to save. Up to 500 fit in one project.")
        revision = clean(cmd.revision, 128)
        used = {c.slot for c in project.commitments if c.revision == revision}
        batch = []
        for row in cmd.rows:
            if row.slot in used:
                raise HTTPException(409, "An action is already saved. Check the Actions tab.")
            used.add(row.slot)
            row.task = clean(row.task, 320)
            batch.append(Commitment(**row.model_dump(), title=clean(cmd.name, 255), revision=revision))
        project.commitments[0:0] = batch
        return
    item = find(project.commitments, cmd.item)
    if item.version != cmd.version:
        raise HTTPException(409, "This action changed. Reopen Actions before making another edit.")
    linked = [job for job in project.schedules if job.commitment_id == item.id]
    if cmd.op == "remind":
        if item.completed or not time.time() < cmd.due < time.time() + 10 * 366 * 86400:
            raise HTTPException(422, "Choose an open action and a future date within ten years.")
        if any(not s.completed for s in linked):
            raise HTTPException(409, "This action already has a reminder. Manage it in Schedules.")
        if len(project.schedules) >= 20:
            raise HTTPException(422, "Up to 20 tasks fit in one project.")
        project.schedules.insert(0, Schedule(name=item.task[:80], kind="reminder", repeat="once",
                                              text=reminder_text(item), due=cmd.due, commitment_id=item.id))
        return
    if cmd.op == "remove_action":
        project.commitments.remove(item)
    else:
        if cmd.fields is None:
            raise HTTPException(422, "Provide the reviewed action.")
        item.task = clean(cmd.fields.task, 320)
        item.owner, item.due, item.completed = cmd.fields.owner, cmd.fields.due, cmd.fields.completed
        item.version += 1
    for job in linked:
        if cmd.op == "remove_action" or (item.completed and not job.completed):
            project.schedules.remove(job)
            cancel.append(job.id)
        elif not job.completed:
            job.name, job.text = item.task[:80], reminder_text(item)


@router.post("/index")
async def index_file(request: Request):
    from .api import read_body
    v: Vault = request.app.state.vault
    token = request.headers.get("x-fold-session", "")
    pid = request.headers.get("x-project", "")
    find(v.check(token).projects, pid)
    name = clean(unquote(request.headers.get("x-filename", "")), 255)
    raw = await read_body(request, MAX_FILE_BYTES)
    try:
        text = await asyncio.to_thread(extract_text, name, raw, limit=INDEX_LIMIT)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    v.check(token)
    add_item(v, pid, Document(name=name, text=text, kind="file"))
    return snapshot(v)


def _ask(state, view, query):
    v = view.vault
    from .api import DeviceStream

    async def stream():
        try:
            yield packet(progress="Searching the project locally")
            hits = await view.search(query, overview=True)
            passages = hits.passages
            mode = "meaning and keywords" if hits.semantic else "keywords only"
            yield packet(progress=f"Found {len(passages)} passages · {mode}", passages=[p.model_dump() for p in passages])
            if not passages:
                yield packet(error="No matching passages. Try a name, keyword or file title.")
                return
            if state.slot.locked():
                yield packet(progress="Waiting for another task on this Mac")
            async with state.slot:
                view.check()
                if state.model.state != "ready" or state.stopping:
                    yield packet(error="Wait for Neutrino-2 to be ready.")
                    return
                yield packet(progress="Writing and checking source quotes")
                result = await answer(state.agent, query, passages)
            view.check()

            def remember(data):
                current = find(data.projects, view.project.id)
                if not {p.document for p in passages} <= {i.id for i in current.items}:
                    raise HTTPException(409, "A source changed. Ask again.")
                current.answers = [result, *current.answers[:29]]
            v.commit(remember)
            yield packet(done=True, answer=result.model_dump())
        except HTTPException as exc:
            yield packet(error=exc.detail)
        except Exception:
            yield packet(error="The model couldn't finish. Check the passages or try a shorter question.")
    return DeviceStream(stream(), media_type="application/x-ndjson")


@router.post("/manage")
async def manage(request: Request):
    state = request.app.state
    v: Vault = state.vault
    token = request.headers.get("x-fold-session", "")
    cmd = await parse(request, Command, 1500_000)
    op = cmd.op
    data = v.check(token, touch=op not in ("list", "choices", "workspace"))
    if op == "lock":
        v.lock()
        return {"locked": True}
    if op == "choices":
        return {"semantic": embeddings.installed(), "projects": [
            {"id": p.id, "name": p.name, **({"empty": True} if not p.items else {}),
             "files": sum(d.kind != "memory" and not d.requires_memory for d in p.items),
             "memories": sum((d.kind == "memory" and d.memory_type != "reference") or d.requires_memory
                             for d in p.items)} for p in data.projects]}
    if op == "list":
        return snapshot(v)
    if op == "background":
        v.background = cmd.enabled
        return snapshot(v)
    if op == "new":
        if len(data.projects) >= 50:
            raise HTTPException(422, "Up to 50 projects fit in one vault.")
        project = Project(name=clean(cmd.name, 80))
        v.commit(lambda d: d.projects.insert(0, project))
        return snapshot(v)

    pid = cmd.project
    project = find(data.projects, pid)
    if op == "workspace":
        # The chat home page needs labels and status only, even when jobs have results.
        return {
            "id": pid,
            "items": [item_info(d) for d in project.items if d.kind in ("file", "chat")],
            "schedules": [{"id": s.id, "name": s.name, "due": s.due, "enabled": s.enabled,
                           "completed": s.completed, "running": s.id in v.jobs} for s in project.schedules],
            "agents": [{"id": a.id, "name": a.name, "enabled": a.enabled}
                       for a in data.agent_schedules if a.project == pid],
        }
    if op == "read":
        return find(project.items, cmd.item)
    if op in ("search", "ask"):
        query = clean(cmd.text, 1200)
        view = ProjectView(v, pid, token)
        if op == "search":
            hits = await view.search(query)
            return {"passages": hits.passages, "semantic": hits.semantic}
        return _ask(state, view, query)
    if op == "add":
        if cmd.kind not in ("memory", "chat"):
            raise HTTPException(422, "Choose a note or chat.")
        add_item(v, pid, Document(name=clean(cmd.name, 120), text=clean(cmd.text, INDEX_LIMIT), kind=cmd.kind,
                                  memory_type=cmd.memory_type if cmd.kind == "memory" else "fact",
                                  requires_memory=cmd.kind == "chat" and cmd.requires_memory))
        return snapshot(v)
    if op in ("run", "retry"):
        job = find(project.schedules, cmd.item)
        if op == "run" and job.failure:
            raise HTTPException(409, "Retry the failed run first.")
        start_job(state, pid, job, retry=op == "retry")
        return snapshot(v)

    cancel = []

    def change(d: Archive):
        p = find(d.projects, pid)
        # A run can combine multiple private sources. Invalidate dependent
        # checkpoints and deliveries when a source is removed or corrected.
        if op in ("edit", "remove", "delete"):
            cancel.extend(job.id for job in d.agent_schedules if job.project == pid)
            # Keep completed results that did not use this source. Pending
            # checkpoints bind to the previous project scope and cannot resume.
            d.inbox = [
                run for run in d.inbox if run.project != pid or
                (op != "delete" and run.status in ("done", "stopped", "failed") and
                 all(cmd.item not in row.get("documents", ()) for row in run.trace))
            ]
            if op == "delete":
                d.agent_schedules = [job for job in d.agent_schedules if job.project != pid]
        if op == "rename":
            p.name = clean(cmd.name, 80)
        elif op == "delete":
            cancel.extend(s.id for s in p.schedules)
            d.projects.remove(p)
        elif op == "forget":
            p.answers.remove(find(p.answers, cmd.item))
        elif op in ("commitments", "change_action", "remove_action", "remind"):
            update_actions(p, cmd, cancel)
        elif op in ("remove", "edit"):
            item = find(p.items, cmd.item)
            if op == "edit":
                if item.kind != "memory":
                    raise HTTPException(422, "Only personal memory can be edited.")
                item.name = clean(cmd.name, 120)
                item.text = clean(cmd.text, INDEX_LIMIT)
                item.memory_type = cmd.memory_type
            else:
                p.items.remove(item)
            # Remove historical excerpts and answers that cite the removed item.
            def retained(a):
                return all(s.document != cmd.item for s in a.sources)
            p.answers = list(filter(retained, p.answers))
            for job in p.schedules:
                if job.kind == "ask":
                    cancel.append(job.id)
                    job.results = list(filter(retained, job.results))
        elif op == "schedule":
            if cmd.kind in ("memory", "chat") or not time.time() - 60 < cmd.due < time.time() + 10 * 366 * 86400:
                raise HTTPException(422, "Choose a task and the next run within ten years.")
            if len(p.schedules) >= 20:
                raise HTTPException(422, "Up to 20 tasks fit in one project.")
            p.schedules.insert(0, Schedule(name=clean(cmd.name, 80), kind=cmd.kind, repeat=cmd.repeat,
                                         due=cmd.due, text=clean(cmd.text, 1200 if cmd.kind == "ask" else 24000)))
        else:
            task = find(p.schedules, cmd.item)
            if op == "unschedule":
                cancel.append(task.id)
                p.schedules.remove(task)
            elif op == "pause":
                cancel.append(task.id)
                task.enabled = False
            elif op == "resume":
                if cmd.due:
                    if not time.time() - 60 < cmd.due < time.time() + 10 * 366 * 86400:
                        raise HTTPException(422, "Choose a future date within ten years.")
                    task.due = cmd.due
                task.enabled = True
                task.completed = False
            else:
                raise HTTPException(422, "Unknown operation.")
    v.commit(change)
    if op in ("remove", "edit", "delete"):
        v.indexes.pop(pid, None)
        for doc in project.items:
            if op == "delete" or doc.id == cmd.item:
                vector_cache.discard(v, doc.id)
    for key in cancel:
        cancel_job(v, key)
    return snapshot(v)
