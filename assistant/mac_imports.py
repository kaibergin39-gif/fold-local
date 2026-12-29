"""One-day EventKit imports. No account discovery or OS prompts on startup."""

import asyncio
import hashlib
import os
import platform
import secrets
import signal
import sys
import time
from contextlib import suppress
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .connectors import Session, Tab, current, parse, sessions

router = APIRouter(prefix="/api/connectors/mac")
_REQUIREMENTS = "This import needs macOS 14 or later and Xcode Command Line Tools with a recent SDK."
_ERRORS = {
    2: "macOS access was denied. Review Privacy & Security in System Settings or use a file export.",
    3: "Enter the exact name of one On My Mac calendar or list. Synced accounts are excluded.",
    5: "Choose another day. This import skips days when the clocks change.",
    6: "Could not read the selected local list.",
}


class Selection(Session):
    source: Literal["calendar", "reminders"]
    day: date = Field(ge=date(1970, 1, 1), le=date(2099, 12, 31))
    name: str = Field(pattern=r"^[^/\\\x00-\x1f]+$", min_length=1, max_length=100)

    def payload(self) -> bytes:
        return self.model_dump_json(include={"source", "name", "day"}).encode()

    def fingerprint(self) -> bytes:
        return hashlib.sha256(b"mac-import\0" + self.payload()).digest()


class Decision(Selection):
    ticket: str = Field(pattern=r"^[a-f0-9]{48}$")
    decision: Literal["once", "deny"]
    acknowledged: bool


class Interval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start: int = Field(ge=0, le=1439)
    end: int = Field(ge=1, le=1440)


class Titles(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    titles: list[str] = Field(max_length=20)
    more: bool


def _clock(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def _summarize(job: Selection, data: bytes) -> str:
    if len(data) > 48_000:
        raise ValueError
    if job.source == "calendar":
        intervals = TypeAdapter(list[Interval]).validate_json(data)
        if len(intervals) > 144 or any(row.start >= row.end for row in intervals):
            raise ValueError
        busy = [f"{_clock(row.start)}–{_clock(row.end)}" for row in intervals]
        return "\n".join([f"Calendar · {job.day} · Mac local time · One local calendar",
                          *(busy or ["No busy times returned for this calendar."])])
    tasks = Titles.model_validate_json(data)
    titles = ["• " + " ".join(task.split())[:180] for task in tasks.titles]
    return "\n".join([f"Reminders due · {job.day} · One local list",
                      *(titles or ["No incomplete reminders due in this list."]),
                      *(["Showing only the first 20."] if tasks.more else [])])


async def _process(*args: str, folder: str, data: bytes = b"") -> tuple[int, bytes]:
    # No user-supplied paths, shell, captured logs or inherited model credentials.
    process = await asyncio.create_subprocess_exec(
        *args, cwd=folder, env={"PATH": "/usr/bin:/bin"}, start_new_session=True,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await process.communicate(data)
        return process.returncode, output
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()


async def _read(job: Selection, request: Request, tab: Tab) -> bytes:
    if sys.platform != "darwin" or int(platform.mac_ver()[0].split(".")[0]) < 14:
        raise HTTPException(503, _REQUIREMENTS)
    # Embed the macOS permission purpose strings in a dedicated local helper.
    # Only the program is temporary. Input and output never pass through files.
    with TemporaryDirectory(prefix="fold-import-") as folder:
        source = Path(__file__).resolve().with_suffix(".swift")
        executable = str(Path(folder) / "FoldImport")
        code, _ = await _process(
            "/usr/bin/swiftc", "-parse-as-library", "-target", "arm64-apple-macosx14.0", str(source),
            "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist",
            "-Xlinker", str(source.with_suffix(".plist")), "-o", executable, folder=folder,
        )
        if code:
            raise HTTPException(503, _REQUIREMENTS)
        # Compiling the helper can take a few seconds. Recheck just before
        # anything that can prompt for macOS access, and cancel on dismissal.
        if await request.is_disconnected() or sessions(request).get(job.tab) is not tab:
            raise HTTPException(409, "Import cancelled.")
        task = asyncio.create_task(_process(executable, folder=folder, data=job.payload()))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=0.25)
                if await request.is_disconnected() or sessions(request).get(job.tab) is not tab:
                    raise HTTPException(409, "Import cancelled.")
            code, result = await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if code:
            raise HTTPException(422, _ERRORS.get(code, "macOS could not complete this read. Try a file export."))
        return result


@router.post("/review")
async def review(request: Request):
    job = await parse(request, Selection)
    if not job.name.strip():
        raise HTTPException(422, "Enter a calendar or list name.")
    ticket = secrets.token_hex(24)
    current(request, job.tab).pending = (ticket, job.fingerprint(), time.monotonic() + 300)
    return {"ticket": ticket}


@router.post("/run")
async def run(request: Request):
    job = await parse(request, Decision, 2048)
    tab = current(request, job.tab)
    pending, tab.pending = tab.pending, None
    if (pending is None or pending[0] != job.ticket or pending[1] != job.fingerprint()
            or pending[2] <= time.monotonic()):
        raise HTTPException(403, "Review this import again. The selection changed or the review expired.")
    if job.decision == "deny":
        return {}
    if not job.acknowledged:
        raise HTTPException(403, "Review the macOS permission before importing.")
    workers = request.app.state.connector_workers
    if workers.locked():
        raise HTTPException(409, "Wait for the current tool to finish, then review again.")
    try:
        async with workers, asyncio.timeout(90):
            data = await _read(job, request, tab)
            if sessions(request).get(job.tab) is not tab:
                raise HTTPException(409, "Import cancelled.")
            return {"text": _summarize(job, data)}
    except TimeoutError:
        raise HTTPException(504, "The Mac import timed out. Review the request and retry.") from None
    except OSError:
        raise HTTPException(503, _REQUIREMENTS) from None
    except ValueError:
        raise HTTPException(502, "Could not read this import. No result was saved.") from None
