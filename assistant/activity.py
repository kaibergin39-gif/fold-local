"""Encrypted usage metadata and separately opted-in, editable task titles."""

import re
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from .connectors import Tool

router = APIRouter(prefix="/api/activity")
CAP = 500
Mode = Literal["session", "vault", "paused"]
Node = Literal["start", "write", "project", "tool", "specialist", "web", "research", "decision", "review", "output"]
Status = Literal["completed", "failed", "stopped", "waiting"]
Action = Literal[
    "chat", "actions", "web_search", "web_page", "web_followup", "research", "deep", "image",
    "voice", "document", "project", "project_search", "project_ask", "index", "memory", "skills",
    "meeting", "edit", "brief", "evaluate", "mcp", "scan", "github", "crossref", "zotero", "mac",
    "agent", "background", "schedule", "scheduled_task",
]
Intent = Literal[
    "", "summarize", "compare", "draft", "plan", "explain", "question", "translate", "calculate",
    "analyze", "brainstorm", "rewrite", "extract", "reminder", "search", "update", "save", "remove",
    "create", "retry", "pause", "resume", "import", "ask", "meeting", "brief", "edit",
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Event(Record):
    # This schema is deliberately closed. Never accept arbitrary descriptions,
    # connector arguments, error strings or user/model text in automatic events.
    action: Action
    status: Status
    intent: Intent = ""
    seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)
    kinds: list[Node] = Field(default_factory=list, max_length=20)
    tools: list[Tool] = Field(default_factory=list, max_length=20)
    project: bool = False
    memory: bool = False
    skills: int = Field(default=0, ge=0, le=60)
    attachment: bool = False
    think: bool = False
    approval: Literal["", "once", "remember", "granted", "deny", "scheduled", "run"] = ""
    searches: int = Field(default=0, ge=0, le=1000)
    pages: int = Field(default=0, ge=0, le=1000)
    browser: Literal["render", "navigate", ""] = Field(default="", exclude_if=lambda v: not v)


class Entry(Event):
    id: str = Field(default_factory=lambda: uuid4().hex)
    created: float = Field(default_factory=time.time)
    label: str = ""


class ListLog(Record):
    op: Literal["list"]


class SelectMode(Record):
    op: Literal["mode"]
    mode: Mode


class Titles(Record):
    op: Literal["titles"]
    enabled: bool
    revision: int = Field(ge=0)


class Append(Record):
    op: Literal["record"]
    revision: int = Field(ge=0)
    event: Event
    title: str = Field(default="", max_length=80)


class Label(Record):
    op: Literal["label"]
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    label: str = Field(max_length=80)

    @field_validator("label")
    @classmethod
    def validate_label(cls, value):
        if not value.isprintable():
            raise ValueError("Invalid label")
        return value.strip()


class Clear(Record):
    op: Literal["clear"]


COMMAND = TypeAdapter(Annotated[ListLog | SelectMode | Titles | Append | Label | Clear, Field(discriminator="op")])

TITLE_ACTIONS = {"chat", "research", "deep", "web_search", "web_page", "web_followup",
                 "agent", "background", "schedule", "scheduled_task"}
SENSITIVE = re.compile(
    r"password|passwd|passphrase|secret|credential|token|bearer|private key|api[ -]?key|"
    r"access key|login|authorization|\b(?:pin|pwd|otp|key|auth|www|http|https|ftp|ssh|sk|ghp|gho)\b|"
    r"\d{5}|[a-z0-9-]{24}|[a-z0-9]{3,}\d+[a-z0-9]{3,}", re.I)


def safe_title(text: str) -> str:
    # Keep this conservative and in sync with activityLog.ts. Discard the whole
    # line on URL, credential or identifier indicators, even beyond the cut-off.
    first = re.split(r"[\n\r\u2028\u2029]", text, 1)[0].strip().removesuffix(".")
    if not first or SENSITIVE.search(first) or any(
        not (c.isalpha() or c.isdecimal() or c in " ,?!'’-") for c in first
    ):
        return ""
    return " ".join(first.split())[:80].strip()


def _append(vault, event: Event, title=""):
    label = safe_title(title) if vault.data.activity_titles and event.action in TITLE_ACTIONS else ""
    entry = Entry(**event.model_dump(), label=label)

    def write(data):
        data.activity = [entry, *data.activity[:CAP - 1]]

    vault.commit(write)
    return entry


def record_background(vault, status, *, kinds=(), tools=(), seconds=0, project=False,
                      memory=False, skills=0, action="background", intent="", revision=None,
                      searches=0, pages=0, title=""):
    """Logging must never change the result of a scheduled task or extend its vault session."""
    if not vault.data or vault.data.activity_mode != "vault":
        return
    if revision is not None and revision != vault.data.activity_revision:
        return
    try:
        _append(vault, Event(action=action, status=status, kinds=list(kinds), tools=list(tools),
                             seconds=round(seconds, 2), project=project, memory=memory, skills=skills,
                             approval="scheduled", intent=intent, searches=searches, pages=pages), title)
    except (HTTPException, ValidationError, TypeError):
        # The task may itself have filled the vault. Do not retry on every tick.
        return


@router.post("")
async def manage(request: Request):
    from .api import read_body
    try:
        cmd = COMMAND.validate_json(await read_body(request, 4096))
    except ValidationError:
        raise HTTPException(422, "Check the activity settings and try again.") from None
    vault = request.app.state.vault
    token = request.headers.get("x-fold-session", "")
    archive = vault.check(token, touch=not isinstance(cmd, (Append, ListLog)))
    if isinstance(cmd, (Append, Titles)):
        if archive.activity_mode != "vault" or archive.activity_revision != cmd.revision:
            raise HTTPException(409, "Activity settings changed. Refresh the activity log.")
    if isinstance(cmd, Append):
        if cmd.title and (not archive.activity_titles or cmd.event.action not in TITLE_ACTIONS
                          or safe_title(cmd.title) != cmd.title):
            raise HTTPException(422, "This task title cannot be recorded.")
        return {"entry": _append(vault, cmd.event, cmd.title)}
    if not isinstance(cmd, ListLog):
        def change(data):
            if isinstance(cmd, Label):
                for entry in data.activity:
                    if entry.id == cmd.id:
                        entry.label = cmd.label
                        return
                raise HTTPException(404, "This activity is no longer available.")
            # Ignore pending log writes after a clear, pause, or change of mode.
            data.activity_revision += 1
            if isinstance(cmd, SelectMode):
                data.activity_mode = cmd.mode
                data.activity_titles = False
            elif isinstance(cmd, Titles):
                data.activity_titles = cmd.enabled
            else:
                data.activity = []
        vault.commit(change)
    return {"mode": vault.data.activity_mode, "revision": vault.data.activity_revision,
            "titles": vault.data.activity_titles, "entries": vault.data.activity}
