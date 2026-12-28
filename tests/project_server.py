"""Ephemeral Playwright server. Never read or write the user's vault or start a model."""
import asyncio
import socket
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import uvicorn
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from assistant import api
from assistant.local_only import restrict_network
from assistant.schedules import run_clock
from assistant.vault import Vault


async def answer(messages, info):
    assert not info.function_tools
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
        "points": [{"source": 1, "statement": "Mina owns the handover.", "quote": "Mina owns the handover."}]
    })])


@asynccontextmanager
async def startup(app):
    with tempfile.TemporaryDirectory() as tmp:
        app.state.vault = Vault(Path(tmp) / 'test.fold')
        app.state.slot = asyncio.Lock()
        app.state.model = SimpleNamespace(state="ready")
        app.state.stopping = False
        app.state.agent = Agent(FunctionModel(answer))
        clock = asyncio.create_task(run_clock(app.state))
        try:
            yield
        finally:
            app.state.stopping = True
            clock.cancel()
            await asyncio.gather(clock, return_exceptions=True)
            app.state.vault.lock()


if __name__ == "__main__":
    restrict_network()
    api.app.router.lifespan_context = startup
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        api.AUTHORITY = f"127.0.0.1:{sock.getsockname()[1]}"
        print("http://" + api.AUTHORITY, flush=True)
        uvicorn.Server(uvicorn.Config(api.app, log_level="error", access_log=False)).run(sockets=[sock])
