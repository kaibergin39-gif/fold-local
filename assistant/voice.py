"""One private speech request per audio chunk. No persistent microphone data."""

import asyncio
from contextlib import aclosing
from pathlib import Path

import anyio
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .agent import packet
from .voice_weights import PYTHON, installed

router = APIRouter(prefix="/api/voice")
WORKER = Path(__file__).with_name("voice_worker.py")
LANGUAGES = frozenset("auto en de es fr it pt nl pl sv da no fi ja zh ko hi ru uk ar tr".split())
MAX_SECONDS = 300
BYTES_PER_SECOND = 16_000 * 2


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=16_384)


@router.get("/status")
async def status():
    return {"installed": installed()}


async def decode(pcm: bytes, language: str):
    """Stream bounded, validated speech segments. Terminate on every early exit."""
    process = await asyncio.create_subprocess_exec(
        str(PYTHON), "-I", "-B", "-u", str(WORKER), language,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env={},
    )
    try:
        # Worker reads all input before writing. Its input is at most 9.6 MB.
        assert process.stdin and process.stdout
        process.stdin.write(pcm)
        await process.stdin.drain()
        process.stdin.close()
        duration = len(pcm) * 1000 // BYTES_PER_SECOND
        count = 0
        async for line in process.stdout:
            segment = Segment.model_validate_json(line)
            start, end = segment.start, min(segment.end, duration)
            if start >= end or not segment.text.strip():
                continue
            count += len(segment.text)
            if count > 100_000:
                raise ValueError("Transcript too long")
            yield packet(segment={"start": start, "end": end, "text": segment.text})
        if await process.wait() != 0:
            raise RuntimeError("Whisper stopped")
    finally:
        with anyio.CancelScope(shield=True):
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()


@router.post("/transcribe")
async def transcribe(request: Request):
    # Reuse the server's disconnect handling, size checks and shared GPU lock.
    from .api import DeviceStream, read_body

    language = request.headers.get("x-voice-language", "auto")
    if language not in LANGUAGES or request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(422, "Choose a supported language and audio recording.")
    if not installed():
        raise HTTPException(503, "Run Install Voice.command to install local speech recognition.")
    pcm = await read_body(request, MAX_SECONDS * BYTES_PER_SECOND)
    if len(pcm) % 2 or len(pcm) < BYTES_PER_SECOND // 4:
        raise HTTPException(422, "Record at least a second of speech and try again.")

    async def stream():
        try:
            state = request.app.state
            if state.slot.locked():
                yield packet(status="Waiting for another task on this Mac")
            async with state.slot:
                if getattr(state, "stopping", False):
                    return
                yield packet(status="Transcribing on this Mac")
                async with asyncio.timeout(600), aclosing(decode(pcm, language)) as events:
                    async for event in events:
                        yield event
            yield packet(done=True)
        except TimeoutError:
            yield packet(error="Speech recognition timed out. Try a shorter recording.")
        except Exception:
            # Never include audio, local paths or the worker output in errors.
            yield packet(error="Whisper could not finish. Retry or run Install Voice.command again.")

    return DeviceStream(stream(), media_type="application/x-ndjson")
