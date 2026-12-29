"""One-page local OCR preview. Only reviewed text subsequently crosses MCP."""

import asyncio
import base64
import os
import platform
import signal
import sys
from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .documents import MAX_FILE_BYTES, MAX_TEXT_CHARS

router = APIRouter(prefix="/api/connectors")
_MAX_ENCODED = 4 * ((MAX_FILE_BYTES + 2) // 3)
_MAGIC = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".pdf": b"%PDF-"}
_BAD_FILE = "Choose a PNG, JPEG or unlocked PDF up to 5 MiB."
_REQUIREMENTS = "Scan recognition needs macOS 26 or later and Xcode Command Line Tools with the macOS 26 SDK."
_FAILURES = {
    2: _BAD_FILE,
    3: "That page does not exist. Check the page number and try again.",
    4: "Choose an image up to 50 megapixels and 12,000 pixels per side.",
    5: "No text detected. Try a clearer image or another page.",
    6: "Choose a page with up to 24,000 characters or crop the image.",
    7: "Vision could not read this page. Try another scan.",
}


class Scan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+$")
    base64: str = Field(min_length=1)
    page: int = Field(ge=1, le=10_000)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS, pattern=r"\S")
    pages: int = Field(ge=1)
    uncertain: list[int]


async def _recognize(data: bytes, page: int) -> Preview:
    if sys.platform != "darwin" or int(platform.mac_ver()[0].split(".")[0]) < 26:
        raise HTTPException(503, _REQUIREMENTS)
    # No shell, user-supplied paths, temporary documents or inherited app secrets.
    # Swift may take several seconds to build its SDK cache on the first scan.
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/swift", str(Path(__file__).with_name("scan.swift").resolve()), str(page),
            env={"PATH": "/usr/bin:/bin"}, cwd="/", start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise HTTPException(503, _REQUIREMENTS) from None
    try:
        async with asyncio.timeout(45):
            result, _ = await proc.communicate(data)
    except TimeoutError:
        raise HTTPException(504, "The scan timed out. Try a smaller image or another page.") from None
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
    if proc.returncode in _FAILURES:
        raise HTTPException(422, _FAILURES[proc.returncode])
    if proc.returncode:
        raise HTTPException(503, _REQUIREMENTS)
    try:
        return Preview.model_validate_json(result)
    except ValidationError:
        raise HTTPException(502, "Could not read the scan result. Try another page.") from None


@router.post("/scan")
async def scan(request: Request):
    state = request.app.state
    if not hasattr(state, "scan_lock"):
        state.scan_lock = asyncio.Lock()
    if state.scan_lock.locked():
        raise HTTPException(409, "Wait for the current scan to finish.")
    async with state.scan_lock:
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > _MAX_ENCODED + 4096:
                raise HTTPException(413, _BAD_FILE)
            body.extend(part)
        try:
            job = Scan.model_validate_json(body)
            data = base64.b64decode(job.base64, validate=True)
        except ValueError:
            raise HTTPException(422, _BAD_FILE) from None
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, _BAD_FILE)
        suffix = Path(job.name).suffix.lower()
        if suffix not in _MAGIC or not data.startswith(_MAGIC[suffix]):
            raise HTTPException(422, _BAD_FILE)
        if suffix != ".pdf" and job.page != 1:
            raise HTTPException(422, _FAILURES[3])
        preview = await _recognize(data, job.page)
        return {"page": job.page, **preview.model_dump()}
