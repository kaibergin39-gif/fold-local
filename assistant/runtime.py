"""One private, offline Fermion child per Fold server."""

import asyncio
import os
import secrets
import signal
import socket
import sys
import threading
from contextlib import asynccontextmanager

import httpx2

from .local_only import HOST, restrict_network

MODEL = "neutrino-2"
OFFLINE = {
    "HF_HUB_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "FERMION_NO_UPDATE_CHECK": "1",
    "FERMION_NO_PREFIX_AUTOWARM": "1",
    "FERMION_NO_REQUEST_LOG": "1",
    "FERMION_CONV_CACHE_SLOTS": "",
    "COLLIDER_NO_PREFIX_CACHE": "1",
}


def serve() -> None:
    restrict_network()
    from fermion.cli import main

    # Deliver the secret through a pipe, keeping it off the process command line.
    key = sys.stdin.readline().strip()
    if not key:
        raise SystemExit("Missing local model credentials")

    def monitor_parent():
        sys.stdin.read()
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=monitor_parent, daemon=True).start()
    sys.argv = [
        "fermion", "serve", MODEL, "--host", HOST, "--port", sys.argv[1],
        # A URL-safe random key may begin with a dash. Bind it to the option
        # so argparse cannot misinterpret it as another command-line flag.
        f"--api-key={key}", "--ctx", "32k", "--effort", "none",
        "--max-new-ceiling", "4096",
    ]
    main()


class LocalModel:
    def __init__(self):
        self.state = "loading"
        self.key = secrets.token_urlsafe(32)
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://{HOST}:{self.port}/v1"

    async def monitor(self, child: asyncio.subprocess.Process):
        try:
            # Verify the right model is actually serving before accepting prompts.
            async with asyncio.timeout(150):
                while child.returncode is None:
                    try:
                        response = await self.client.get(
                            self.url + "/models", timeout=2,
                            headers={"Authorization": f"Bearer {self.key}"},
                        )
                        response.raise_for_status()
                        if not any(item["id"] == MODEL for item in response.json()["data"]):
                            break
                        self.state = "ready"
                        break
                    except httpx2.TransportError:
                        await asyncio.sleep(.35)
            if self.state == "ready":
                await child.wait()
        except (TimeoutError, httpx2.HTTPError, KeyError, ValueError):
            pass
        self.state = "error"

    @asynccontextmanager
    async def running(self):
        async with httpx2.AsyncClient(trust_env=False, follow_redirects=False, timeout=180) as self.client:
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "assistant.runtime", str(self.port),
                env={**os.environ, **OFFLINE}, stdin=asyncio.subprocess.PIPE,
            )
            child.stdin.write((self.key + "\n").encode())
            monitor = asyncio.create_task(self.monitor(child))
            try:
                yield self
            finally:
                # Notify the child even if shutdown interrupts the first await.
                child.stdin.close()
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
                if child.returncode is None:
                    try:
                        await asyncio.wait_for(child.wait(), 4)
                    except TimeoutError:
                        try:
                            child.kill()
                        except ProcessLookupError:
                            pass
                        await child.wait()


if __name__ == "__main__":
    serve()
