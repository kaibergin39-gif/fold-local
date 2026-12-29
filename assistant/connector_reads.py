"""One-time approvals and disposable workers for opt-in metadata readers."""

import asyncio
import hashlib
import secrets
import sys
import time
from pathlib import Path

import anyio
from fastapi import HTTPException, Request
from pydantic import BaseModel, ValidationError

from .connectors import parse as parse


def _fingerprint(payload: BaseModel) -> bytes:
    # Separate actions even if two request classes have identical field names.
    kind = type(payload)
    data = f"{kind.__module__}.{kind.__name__}\0" + payload.model_dump_json()
    return hashlib.sha256(data.encode()).digest()


def issue(request: Request, tab: str, payload: BaseModel) -> str:
    """Hold only a short-lived fingerprint, replacing earlier consent prompts in this tab."""
    state = request.app.state
    if not hasattr(state, "read_reviews"):
        state.read_reviews = {}
    pending = state.read_reviews
    now = time.monotonic()
    for key, (_, _, until) in list(pending.items()):
        if until <= now:
            pending.pop(key)
    if tab not in pending and len(pending) >= 64:
        pending.pop(next(iter(pending)))
    ticket = secrets.token_hex(24)
    pending[tab] = (ticket, _fingerprint(payload), now + 300)
    return ticket


def consume(request: Request, tab: str, payload: BaseModel, ticket: str) -> None:
    approval = getattr(request.app.state, "read_reviews", {}).pop(tab, None)
    if (not approval or approval[0] != ticket or approval[1] != _fingerprint(payload)
            or approval[2] <= time.monotonic()):
        raise HTTPException(403, "The review expired or changed. Review the outgoing request again.")


async def run_reader[T: BaseModel](worker: Path, job: BaseModel, output: type[T], timeout: float = 10) -> T:
    """Only callers choose the executable and script. Job data travels over stdin."""
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-B", str(worker.resolve()),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env={}, cwd="/",
    )
    try:
        try:
            async with asyncio.timeout(timeout):
                raw, _ = await child.communicate(job.model_dump_json().encode())
            if child.returncode:
                raise HTTPException(502, "The metadata reader stopped unexpectedly.")
            return output.model_validate_json(raw)
        except TimeoutError:
            raise HTTPException(504, "The metadata request timed out.") from None
        except ValidationError:
            raise HTTPException(502, "The metadata reader returned an unexpected result.") from None
    finally:
        if child.returncode is None:
            with anyio.CancelScope(shield=True):
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.communicate()
