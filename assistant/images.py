"""Validate image requests, run the MLX worker and release it before resuming chat."""

import asyncio
import json
import os
import secrets
import sys
from typing import Literal

import anyio
from pydantic import BaseModel, ConfigDict, Field

from .image_weights import snapshot
from .runtime import OFFLINE

DIMENSIONS = {
    "draft": {"square": (512, 512), "landscape": (640, 416), "portrait": (416, 640)},
    "standard": {"square": (768, 768), "landscape": (960, 640), "portrait": (640, 960)},
    "large": {"square": (1024, 1024), "landscape": (1216, 832), "portrait": (832, 1216)},
}


class ImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    prompt: str = Field(min_length=1, max_length=1600)
    shape: Literal["square", "landscape", "portrait"] = "square"
    size: Literal["draft", "standard", "large"] = "draft"
    seed: int | None = Field(default=None, ge=0, le=2**32-1)
    reference: str | None = Field(default=None, min_length=16, max_length=6_990_508)

    def job(self):
        width, height = DIMENSIONS[self.size][self.shape]
        return dict(prompt=self.prompt, reference=self.reference, width=width, height=height,
                    seed=self.seed if self.seed is not None else secrets.randbits(32))


def installed():
    try:
        snapshot()
        return True
    except (OSError, ValueError):
        return False


async def render(job: ImageRequest):
    # The child has no request data on its command line, and writes no images to disk.
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "assistant.image_worker", env={**os.environ, **OFFLINE},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=8 * 1024 * 1024,
    )
    try:
        child.stdin.write((json.dumps(job.job()) + "\n").encode())
        await child.stdin.drain()
        while line := await child.stdout.readline():
            event = json.loads(line)
            yield event
            if "image" in event or "error" in event:
                return
        raise RuntimeError("Image worker closed unexpectedly")
    finally:
        with anyio.CancelScope(shield=True):
            child.stdin.close()
            # communicate drains output even if the client stopped mid-PNG.
            if child.returncode is None:
                try:
                    child.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(child.communicate(), timeout=4)
                except TimeoutError:
                    child.kill()
                    await child.communicate()
