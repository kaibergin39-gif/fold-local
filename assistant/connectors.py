"""Approved, tab-scoped use of Fold's bundled MCP servers over local stdio."""

import asyncio
import hashlib
import os
import secrets
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_ai import ToolOutput
from pydantic_ai.usage import UsageLimits

from .mcp_office import SERVER_FOR, SERVERS, Call


router = APIRouter(prefix="/api/connectors")
Tool = Literal["shift_deadline", "count_weekdays", "find_passages", "summarize_csv",
               "profile_sheet", "group_sheet", "compare_sheets", "compare_documents", "read_scan",
               "find_project_passages", "overlap_hours", "calendar_gaps", "mail_summary"]
_IDLE_SECONDS = 30 * 60


class Session(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    tab: str = Field(pattern=r"^[a-f0-9]{32}$")


class Review(Session):
    call: Call


class Run(Review):
    ticket: str = Field(pattern=r"^[a-f0-9]{48}$")
    decision: Literal["once", "remember", "granted", "deny"]


class Revoke(Session):
    tool: Tool


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=600, pattern=r"\S")
    today: date | None = None
    automatic: bool = False


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Tool | None
    start: date | None = None
    end: date | None = None
    days: int | None = Field(default=None, ge=-3650, le=3650)
    phrase: str | None = Field(default=None, max_length=128)
    key: str | None = Field(default=None, max_length=80)
    value: str | None = Field(default=None, max_length=80)
    source_zone: str | None = Field(default=None, max_length=64)
    target_zone: str | None = Field(default=None, max_length=64)


@dataclass
class Tab:
    touched: float
    grants: dict[str, bytes] = field(default_factory=dict)
    revisions: dict[str, int] = field(default_factory=dict)
    activity: deque = field(default_factory=lambda: deque(maxlen=24))
    pending: tuple[str, bytes, float] | None = None

    def log(self, tool: str, action: str) -> None:
        self.activity.appendleft({"tool": tool, "action": action, "time": int(time.time())})

    def snapshot(self):
        return {"grants": sorted(self.grants), "activity": list(self.activity)}


def sessions(request: Request):
    state = request.app.state
    if not hasattr(state, "connector_tabs"):
        state.connector_tabs = {}
        state.connector_workers = asyncio.Semaphore(2)
    tabs: dict[str, Tab] = state.connector_tabs
    now = time.monotonic()
    for key in list(tabs):
        if now - tabs[key].touched >= _IDLE_SECONDS:
            del tabs[key]
    return tabs


def current(request: Request, key: str) -> Tab:
    tabs = sessions(request)
    if key not in tabs and len(tabs) >= 64:
        del tabs[min(tabs, key=lambda k: tabs[k].touched)]
    now = time.monotonic()
    tab = tabs.setdefault(key, Tab(now))
    tab.touched = now
    return tab


def scope(call: Call) -> bytes:
    # Reuse a tool's date grant with new dates. For file tools bind the
    # complete ordered selection, including both sheet names and edited OCR.
    if call.tool in ("shift_deadline", "count_weekdays", "overlap_hours"):
        return b"dates"
    return hashlib.sha256(call.model_dump_json(exclude={"phrase"}).encode()).digest()


def fingerprint(call: Call) -> bytes:
    return hashlib.sha256(call.model_dump_json().encode()).digest()


async def parse[T: BaseModel](request: Request, model: type[T], limit: int = 1024) -> T:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, "Shorten the connector request.")
        body.extend(chunk)
    try:
        return model.model_validate_json(body)
    except ValidationError:
        if len(body) > 160_000:
            raise HTTPException(413, "Shorten the connector request.") from None
        raise HTTPException(422, "Check the selected tool, values and date order.") from None


async def invoke(call: Call) -> str:
    """Discover the expected MCP tools and invoke only the approved one."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import TextContent

    group = SERVER_FOR[call.tool]
    config = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", str(Path(__file__).with_name("mcp_office.py").resolve()), group],
        cwd="/",
        env={"HOME": "/", "USER": "", "LOGNAME": "", "SHELL": "", "TERM": "dumb", "PATH": "/usr/bin:/bin"},
    )
    # No user input is ever used to choose a command, address or executable.
    with open(os.devnull, "w") as err:
        async with stdio_client(config, errlog=err) as (read, write), ClientSession(read, write) as client:
            info = await client.initialize()
            tools = (await client.list_tools()).tools
            if (info.serverInfo.name != "Fold " + group or
                    {t.name for t in tools} != {fn.__name__ for fn in SERVERS[group]} or
                    not all(t.annotations and t.annotations.readOnlyHint for t in tools)):
                raise RuntimeError("Unexpected MCP tool discovery.")
            args = call.model_dump(mode="json", exclude={"tool", "name", "other_name"})
            reply = await client.call_tool(call.tool, arguments=args)
            if (reply.isError or len(reply.content) != 1 or not isinstance(reply.content[0], TextContent)
                    or not 1 <= len(reply.content[0].text) <= (24_256 if call.tool == "read_scan" else 8192)):
                raise RuntimeError("Unexpected MCP result.")
            return reply.content[0].text


@router.post("/status")
async def status(request: Request):
    data = await parse(request, Session)
    return current(request, data.tab).snapshot()


@router.post("/review")
async def review(request: Request):
    data = await parse(request, Review, 320_000)
    tab = current(request, data.tab)
    ticket = secrets.token_hex(24)
    tab.pending = (ticket, fingerprint(data.call), time.monotonic() + 300)
    return {"ticket": ticket, "granted": tab.grants.get(data.call.tool) == scope(data.call)}


@router.post("/run")
async def run(request: Request):
    data = await parse(request, Run, 320_000)
    tab = current(request, data.tab)
    pending = tab.pending
    tab.pending = None  # Spend before the first await, including denied or failed attempts.
    call, tool = data.call, data.call.tool
    if (pending is None or data.ticket != pending[0] or pending[1] != fingerprint(call)
            or time.monotonic() >= pending[2]):
        raise HTTPException(403, "This review expired or changed. Review the inputs again.")
    if data.decision == "deny":
        tab.log(tool, "Declined")
        return tab.snapshot()
    if data.decision == "granted" and tab.grants.get(tool) != scope(call):
        raise HTTPException(403, "Review this tool and its inputs again.")
    if request.app.state.connector_workers.locked():
        raise HTTPException(409, "Connectors are busy. Review and retry shortly.")
    # Revocation during a running call must win over its eventual completion.
    revision = tab.revisions.get(tool, 0)
    tab.log(tool, {"granted": "Used permission", "remember": "Approved for tab", "once": "Approved once"}[data.decision])
    try:
        async with request.app.state.connector_workers, asyncio.timeout(18):
            result = await invoke(call)
    except asyncio.CancelledError:
        tab.log(tool, "Stopped")
        raise
    except Exception:
        tab.log(tool, "Failed")
        raise HTTPException(502, "The local MCP server could not complete the request. Review and try again.") from None
    if sessions(request).get(data.tab) is not tab:
        raise HTTPException(409, "Connector permissions have been reset.")
    if data.decision == "remember" and tab.revisions.get(tool, 0) == revision:
        tab.grants[tool] = scope(call)
    tab.log(tool, "Completed")
    return {"result": result, **tab.snapshot()}


@router.post("/revoke")
async def revoke(request: Request):
    data = await parse(request, Revoke)
    tab = current(request, data.tab)
    tab.pending = None
    tab.grants.pop(data.tool, None)
    tab.revisions[data.tool] = tab.revisions.get(data.tool, 0) + 1
    tab.log(data.tool, "Revoked")
    return tab.snapshot()


@router.post("/reset")
async def reset(request: Request):
    data = await parse(request, Session)
    sessions(request).pop(data.tab, None)
    getattr(request.app.state, "read_reviews", {}).pop(data.tab, None)
    return {"activity": [], "grants": []}


@router.post("/draft")
async def draft(request: Request):
    """Propose editable arguments only. Automatic hints never call the model."""
    from .connector_suggestions import INSTRUCTIONS, match_goal

    goal = await parse(request, Goal, 4096)
    today = goal.today or date.today()
    proposal = match_goal(goal.text, today)
    if proposal:
        return Draft.model_validate(proposal)
    if goal.automatic:
        return None

    state = request.app.state
    if state.slot.locked() or state.model.state != "ready":
        raise HTTPException(409, "Wait for the local model or choose the tool manually.")
    try:
        async with state.slot:
            with state.agent.override(tools=[], toolsets=[], native_tools=[]):
                result = await state.agent.run(
                    goal.text, output_type=ToolOutput(Draft, name="suggest_tool", strict=False),
                    instructions=f"Today is {today.isoformat()}. " + INSTRUCTIONS,
                    model_settings={"temperature": 0.1, "max_tokens": 320, "extra_body": {"reasoning_effort": "none"}},
                    usage_limits=UsageLimits(request_limit=2),
                )
        if result.output.tool is not None:
            return result.output
    except Exception:
        raise HTTPException(422, "Fold could not suggest a tool. Choose one below.") from None
    raise HTTPException(422, "No matching local tool. Choose a tool or try another task.")
