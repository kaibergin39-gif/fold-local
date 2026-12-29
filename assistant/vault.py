"""One local, passphrase-protected archive. No plain-text database or recovery secret."""
import asyncio
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .activity import Entry as ActivityEntry, Mode as ActivityMode

MAGIC = b"FOLD\x01"
MAX_BYTES = 32 * 1024 * 1024
IDLE_SECONDS = 1800


def uid() -> str:
    return uuid4().hex


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Document(Record):
    id: str = Field(default_factory=uid)
    name: str
    text: str
    kind: Literal["file", "memory", "chat"]
    memory_type: Literal["fact", "style", "reference"] = "fact"
    requires_memory: bool = False
    added: float = Field(default_factory=time.time)


class Passage(Record):
    document: str
    name: str
    section: int
    excerpt: str


class Answer(Record):
    id: str = Field(default_factory=uid)
    created: float = Field(default_factory=time.time)
    question: str
    text: str
    sources: list[Passage] = []
    failed: bool = False


class TaskFields(Record):
    task: str = Field(min_length=1, max_length=320)
    owner: str | None = Field(default=None, max_length=120)
    due: str | None = Field(default=None, max_length=120)
    completed: bool = False


class ReviewedTask(TaskFields):
    source: str | None = Field(default=None, max_length=600)
    slot: int = Field(ge=0, lt=20)


class Commitment(ReviewedTask):
    """Only fields from a deliberate save, with immutable source information."""
    id: str = Field(default_factory=uid)
    title: str = Field(min_length=1, max_length=255)
    revision: str = Field(min_length=1, max_length=128)
    saved: float = Field(default_factory=time.time)
    version: int = 1


class Schedule(Record):
    id: str = Field(default_factory=uid)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["reminder", "ask", "meeting", "brief", "edit"]
    text: str = Field(min_length=1, max_length=24000)
    due: float
    repeat: Literal["once", "daily", "weekly"]
    enabled: bool = True
    completed: bool = False
    failure: str = ""
    failed_at: float = 0.0
    failed_due: bool = False
    commitment_id: str = ""
    results: list[Answer] = []


class Project(Record):
    id: str = Field(default_factory=uid)
    name: str
    items: list[Document] = []
    commitments: list[Commitment] = []
    answers: list[Answer] = []
    schedules: list[Schedule] = []


SkillId = Annotated[str, Field(pattern=r"^(?:superpowers/[a-z][a-z0-9-]{0,95}|(?:tab|vault)/[0-9a-f]{32})$")]
VaultSkillId = Annotated[str, Field(pattern=r"^vault/[0-9a-f]{32}$")]
MAX_SKILL_BYTES = 24 * 1024


class Skill(Record):
    id: SkillId
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(max_length=1024)
    instructions: str

    @field_validator("name", "description", "instructions")
    @classmethod
    def plain_text(cls, value, info):
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", value):
            raise ValueError("Unsupported control character")
        if info.field_name != "description" and not value.strip():
            raise ValueError("Blank skill field")
        if info.field_name == "instructions":
            if len(value.encode()) > MAX_SKILL_BYTES:
                raise ValueError("Skill exceeds 24 KiB")
            return value.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        return " ".join(value.split())


TemplateId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class AgentTemplate(Record):
    id: TemplateId
    name: str = Field(min_length=1, max_length=80)
    graph: str

    @field_validator("name")
    @classmethod
    def label(cls, value):
        if not value.strip() or re.search(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", value):
            raise ValueError("Invalid workflow name")
        return value.strip()


class AgentSchedule(AgentTemplate):
    """An explicitly approved, immutable workflow snapshot with mutable timing."""
    source: str = ""
    tools: dict[str, dict] = {}
    project: str = ""
    memory: bool = False
    online: bool = False
    due: float
    repeat: Literal["once", "daily", "weekly"]
    enabled: bool = True
    completed: bool = False


class Delivery(Record):
    id: str = Field(default_factory=uid)
    job: str
    name: str
    project: str = ""
    created: float = Field(default_factory=time.time)
    updated: float = Field(default_factory=time.time)
    status: Literal["running", "online", "choice", "review", "tool", "done", "stopped", "failed"] = "running"
    revision: str = Field(default_factory=uid)
    text: str = ""
    detail: str = ""
    checkpoint: dict = {}
    trace: list[dict] = []
    read: bool = False
    archived: bool = False


class Archive(Record):
    projects: list[Project] = []
    # Keep the original archive format until a skill or workflow is explicitly saved.
    skills: list[Skill] = Field(default_factory=list, exclude_if=lambda items: not items)
    activity_mode: ActivityMode = Field(default="session", exclude_if=lambda mode: mode == "session")
    activity_titles: bool = Field(default=False, exclude_if=lambda enabled: not enabled)
    activity_revision: int = Field(default=0, exclude_if=lambda n: not n)
    activity: list[ActivityEntry] = Field(default_factory=list, exclude_if=lambda items: not items)
    skill_defaults: list[VaultSkillId] = Field(default_factory=list, max_length=3, exclude_if=lambda ids: not ids)
    agent_templates: list[AgentTemplate] = Field(default_factory=list, exclude_if=lambda items: not items)
    agent_schedules: list[AgentSchedule] = Field(default_factory=list, exclude_if=lambda items: not items)
    inbox: list[Delivery] = Field(default_factory=list, exclude_if=lambda items: not items)


def find(items, key):
    for item in items:
        if item.id == key:
            return item
    raise HTTPException(404, "This item no longer exists. Reopen Projects.")


def derive(secret: str, salt: bytes) -> AESGCM:
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65536)
    return AESGCM(kdf.derive(secret.encode("utf-8")))


def save(path: Path, header: bytes, cipher: AESGCM, data: Archive, create=False):
    raw = data.model_dump_json().encode()
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Vault is full. Remove older documents or reports and try again.")
    nonce = secrets.token_bytes(12)
    protected = header + nonce + cipher.encrypt(nonce, raw, header)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(protected)
            tmp.flush()
            os.fsync(tmp.fileno())
            if create:
                os.link(tmp.name, path)
            else:
                os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def open_archive(path: Path, secret: str, create: bool):
    if create:
        if path.exists():
            raise HTTPException(409, "A vault exists. Use your existing passphrase to unlock it.")
        header = MAGIC + secrets.token_bytes(16)
        data = Archive()
        cipher = derive(secret, header[len(MAGIC):])
        save(path, header, cipher, data, create=True)
    else:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 128)
        n = len(MAGIC) + 16
        if not raw.startswith(MAGIC) or len(raw) < n + 28:
            raise InvalidTag
        header = raw[:n]
        cipher = derive(secret, header[len(MAGIC):])
        data = Archive.model_validate_json(cipher.decrypt(raw[n:n+12], raw[n+12:], header))
    return data, cipher, header


class Vault:
    """All state transitions occur on the app event loop, writes are copy-on-write."""
    def __init__(self, path: Path):
        self.path = path
        self.gate = asyncio.Lock()
        self.retrieval_gate = asyncio.Lock()
        self.sessions: dict[str, float] = {}
        self.jobs: dict[str, asyncio.Task] = {}
        self.agent_progress: dict[str, tuple[str, str]] = {}
        self.indexes = {}
        self.data: Archive | None = None
        self.cipher = None
        self.header = None
        self.background = False
        self.generation = 0

    async def unlock(self, secret: str, create: bool) -> str:
        async with self.gate:
            generation = self.generation
            try:
                data, cipher, header = await asyncio.to_thread(open_archive, self.path, secret, create)
            except (InvalidTag, ValidationError, ValueError):
                raise HTTPException(403, "Could not unlock. Check the passphrase or restore a valid backup.") from None
            except OSError:
                raise HTTPException(503, "Fold could not open the vault on this Mac.") from None
            if self.generation != generation or (self.data is not None and header != self.header):
                raise HTTPException(409, "The vault changed. Please unlock again.")
            if self.data is None:
                self.data, self.cipher, self.header = data, cipher, header
            token = secrets.token_urlsafe(32)
            self.sessions[token] = time.monotonic() + IDLE_SECONDS
            return token

    def lock(self):
        self.sessions.clear()
        self.background = False
        self.generation += 1
        self.data = self.cipher = self.header = None
        self.indexes.clear()
        for task in self.jobs.values():
            task.cancel()
        self.jobs.clear()
        self.agent_progress.clear()

    def expire(self):
        now = time.monotonic()
        for token in list(self.sessions):
            if self.sessions[token] <= now:
                del self.sessions[token]
        if self.data and not self.sessions and not self.background:
            self.lock()

    def check(self, token: str, *, touch=True) -> Archive:
        self.expire()
        if not self.data or token not in self.sessions:
            raise HTTPException(401, "Unlock your vault to continue.")
        if touch:
            self.sessions[token] = time.monotonic() + IDLE_SECONDS
        return self.data

    def commit(self, change):
        # Serialized on this process's event loop. There is no await between
        # validation, atomic replacement and publication, even on cancellation.
        updated = self.data.model_copy(deep=True)
        result = change(updated)
        try:
            save(self.path, self.header, self.cipher, updated)
        except OSError:
            raise HTTPException(503, "Could not save your vault. Check free space and permissions.") from None
        self.data = updated
        return result
