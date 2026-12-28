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
from .vault import Archive, Document, Project, Record, Schedule, Vault, find

router = APIRouter(prefix="/api/projects")


class Unlock(Record):
    passphrase: str = Field(min_length=12, max_length=512)
    create: bool


class Command(Record):
    op: Literal["list", "choices", "lock", "new", "rename", "delete", "read", "add", "edit", "remove", "forget",
                "search", "ask", "schedule", "run", "pause", "resume", "unschedule", "background"]
    project: str = Field(default="", max_length=32)
    item: str = Field(default="", max_length=32)
    name: str = Field(default="", max_length=255)
    text: str = Field(default="", max_length=INDEX_LIMIT)
    kind: Literal["memory", "chat", "reminder", "ask", "meeting", "brief", "edit"] = "memory"
    due: float = Field(default=0, allow_inf_nan=False)
    repeat: Literal["once", "daily", "weekly"] = "once"
    enabled: bool = False


async def parse(request, cls, limit):
    from .api import read_body
    try:
        return cls.model_validate_json(await read_body(request, limit))
    except ValidationError:
        raise HTTPException(422, "Check the fields and try again.") from None


def snapshot(v: Vault):
    return {"background": v.background, "projects": [
        {"id": p.id, "name": p.name, "answers": p.answers,
         "items": [{"id": d.id, "name": d.name, "kind": d.kind, "added": d.added,
                    "size": len(d.text)} for d in p.items],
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
    return {**snapshot(v), "token": token}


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
    data = v.check(token, touch=op not in ("list", "choices"))
    if op == "lock":
        v.lock()
        return {"locked": True}
    if op == "choices":
        return {"semantic": embeddings.installed(), "projects": [
            {"id": p.id, "name": p.name, "files": sum(d.kind != "memory" for d in p.items),
             "memories": sum(d.kind == "memory" for d in p.items)} for p in data.projects]}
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
        add_item(v, pid, Document(name=clean(cmd.name, 120), text=clean(cmd.text, INDEX_LIMIT), kind=cmd.kind))
        return snapshot(v)
    if op == "run":
        start_job(state, pid, find(project.schedules, cmd.item))
        return snapshot(v)

    cancel = []

    def change(d: Archive):
        p = find(d.projects, pid)
        if op == "rename":
            p.name = clean(cmd.name, 80)
        elif op == "delete":
            cancel.extend(s.id for s in p.schedules)
            d.projects.remove(p)
        elif op == "forget":
            p.answers.remove(find(p.answers, cmd.item))
        elif op in ("remove", "edit"):
            item = find(p.items, cmd.item)
            if op == "edit":
                if item.kind != "memory":
                    raise HTTPException(422, "Only personal memory can be edited.")
                item.name = clean(cmd.name, 120)
                item.text = clean(cmd.text, INDEX_LIMIT)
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
