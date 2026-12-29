"""One reviewed request per turn. The local app has no external sockets."""

import asyncio
import os
import re
import signal
import sys
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from urllib.parse import urlsplit

import anyio
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from .web_fetch import NoPageText, RateLimited, WebError, validate_url

MAX_PAGE_TEXT = 120_000
Browser = Literal["static", "render", "navigate"]


class WebRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["search", "page"]
    value: str = Field(min_length=1, max_length=8192)
    browser: Browser = Field(default="static", exclude_if=lambda v: v == "static")
    focus: str = Field(default="", max_length=180, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def check_value(self):
        if self.browser != "static" and self.kind != "page":
            raise ValueError("Choose a public HTTPS page to use a browser.")
        if self.browser == "navigate":
            if (not self.focus.strip() or not self.focus.isprintable()
                    or re.search(r"//|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):", self.focus, re.I)):
                raise ValueError("Enter a short goal without links.")
        elif self.focus:
            raise ValueError("Only link navigation takes a goal.")
        if not self.value.strip() or self.value != self.value.strip() or not self.value.isprintable():
            raise ValueError("Check the web field.")
        if self.kind == "page":
            validate_url(self.value)
        elif len(self.value) > 300 or "://" in self.value or self.value.startswith("//"):
            raise ValueError("Use a short search or a single HTTPS address.")
        return self


class WebSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=8192)
    text: str = Field(min_length=1, max_length=MAX_PAGE_TEXT)
    browser: Browser = Field(default="static", exclude_if=lambda v: v == "static")

    @model_validator(mode="after")
    def check_link(self):
        self.url = validate_url(self.url)
        return self


class Failure(BaseModel):
    error: str = Field(max_length=240)
    rate_limited: bool = False
    no_text: bool = False


_RESPONSE = TypeAdapter(Annotated[list[WebSource], Field(min_length=1, max_length=5)] | Failure)


async def run_lookup(job: WebRequest) -> list[WebSource]:
    if job.browser != "static":
        return (await run_browser(job))[0]
    # No inherited API keys, proxy settings, browser cookies, prompts or files.
    # Only the reviewed web field travels over stdin, never the command line.
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-m", "assistant.web_worker",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env={"PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"},
    )
    try:
        try:
            async with asyncio.timeout(18):
                raw, _ = await child.communicate(job.model_dump_json().encode())
        except TimeoutError:
            raise WebError("The web request timed out. Try again or choose a different page.") from None
        try:
            result = _RESPONSE.validate_json(raw)
        except ValidationError:
            raise WebError("The web reader stopped unexpectedly. Please try again.") from None
        if isinstance(result, Failure):
            if result.rate_limited:
                raise RateLimited(result.error)
            if result.no_text:
                raise NoPageText(result.error)
            raise WebError(result.error)
        if (job.kind == "page" and len(result) != 1) or (
                job.kind == "search" and any(len(s.text) > 500 for s in result)):
            raise WebError("The web reader returned an unexpected result.")
        return result
    finally:
        if child.returncode is None:
            with anyio.CancelScope(shield=True):
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.communicate()


class BrowserResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sources: list[WebSource] = Field(min_length=1, max_length=3)
    attempts: int = Field(ge=1, le=3)


_BROWSER_RESPONSE = TypeAdapter(BrowserResult | Failure)
# Only one Chromium process tree at a time, even during concurrent research.
_browser_slot = asyncio.Lock()


async def run_browser(job: WebRequest, *, extra_pages: int = 2) -> tuple[list[WebSource], int]:
    """Spend only the requested page allocation. Never pass private chat context."""
    if job.browser == "static" or job.kind != "page" or type(extra_pages) is not int or not 0 <= extra_pages <= 2:
        raise WebError("Review the browser request and page limit.")
    limit = 1 + (extra_pages if job.browser == "navigate" else 0)
    async with _browser_slot:
        with TemporaryDirectory(prefix="fold-", dir="/tmp", ignore_cleanup_errors=True) as home:
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "assistant.browser_worker", str(limit),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, start_new_session=True,
                env={"PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "HOME": home, "TMPDIR": home,
                     "PATH": "/usr/bin:/bin", "DO_NOT_TRACK": "1"},
            )
            try:
                async with asyncio.timeout(12 + 15 * limit):
                    raw, _ = await child.communicate(job.model_dump_json().encode())
            except TimeoutError:
                raise WebError("Browser time limit reached. Try a simpler page or use the standard reader.") from None
            finally:
                if child.returncode is None:
                    with anyio.CancelScope(shield=True):
                        # Give the worker time to detach Agent Browser, then reap
                        # its entire private process group if the page is stuck.
                        try:
                            child.terminate()
                            await asyncio.wait_for(child.communicate(), 1.5)
                        except (TimeoutError, ProcessLookupError):
                            try:
                                os.killpg(child.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            await child.communicate()
    try:
        result = _BROWSER_RESPONSE.validate_json(raw)
    except ValidationError:
        raise WebError("The browser stopped unexpectedly. Check the browser installation.") from None
    if isinstance(result, Failure):
        raise (RateLimited if result.rate_limited else WebError)(result.error)
    origin = urlsplit(validate_url(job.value)).netloc
    if (not len(result.sources) <= result.attempts <= limit
            or any(urlsplit(s.url).netloc != origin or s.browser != job.browser for s in result.sources)
            or len({s.url for s in result.sources}) != len(result.sources)):
        raise WebError("The browser returned unexpected sources.")
    return result.sources, result.attempts
