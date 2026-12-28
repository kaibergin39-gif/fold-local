"""One reviewed request per turn. The local app has no external sockets."""

import asyncio
import sys
from typing import Annotated, Literal

import anyio
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from .web_fetch import RateLimited, WebError, validate_url

MAX_PAGE_TEXT = 120_000


class WebRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["search", "page"]
    value: str = Field(min_length=1, max_length=8192)

    @model_validator(mode="after")
    def check_value(self):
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

    @model_validator(mode="after")
    def check_link(self):
        self.url = validate_url(self.url)
        return self


class Failure(BaseModel):
    error: str = Field(max_length=240)
    rate_limited: bool = False


_RESPONSE = TypeAdapter(Annotated[list[WebSource], Field(min_length=1, max_length=5)] | Failure)


async def run_lookup(job: WebRequest) -> list[WebSource]:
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
