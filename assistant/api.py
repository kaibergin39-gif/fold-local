"""Loopback HTTP boundary. Chat history belongs to the calling tab."""

import asyncio
from contextlib import AsyncExitStack, aclosing, asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import unquote

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from pydantic_ai.exceptions import ModelHTTPError

from .agent import Chat, build_agent, complete, packet
from .agent_decision import DecisionRequest, decision_response
from .direct import direct_answer
from .office import PROGRESS
from .documents import MAX_FILE_BYTES, extract_text
from .images import ImageRequest, installed, render
from .research import research
from .research_sources import ResearchRequest
from .retrieval import ProjectView, clarify_ids, follow_up, missing_evidence
from .runtime import HOST, MODEL, LocalModel
from . import activity, projects, workflows, connectors, voice, skills, scan, sheet_api
from . import mac_imports, library_checks, github_brief, agent_templates, agent_jobs
from .schedules import run_clock
from .vault import Vault

PORT = 8765
AUTHORITY = f"{HOST}:{PORT}"
DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
VAULT_FILE = Path.home() / "Library" / "Application Support" / "Fold" / "projects.fold"


async def start_text():
    # Each launch gets a fresh port, key and client. Never reuse an old port.
    model = LocalModel()
    app.state.model = model
    try:
        await app.state.stack.enter_async_context(model.running())
        app.state.agent = build_agent(model)
    except Exception:
        model.state = "error"
        raise


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.stack = AsyncExitStack()
    application.state.slot = asyncio.Lock()
    application.state.research_gate = asyncio.Lock()
    application.state.stopping = False
    application.state.vault = Vault(VAULT_FILE)
    clock = asyncio.create_task(run_clock(application.state))
    try:
        await start_text()
        yield
    finally:
        # Uvicorn may begin lifespan shutdown before cancelled requests finish.
        application.state.stopping = True
        clock.cancel()
        jobs = list(application.state.vault.jobs.values())
        application.state.vault.lock()
        await asyncio.gather(clock, *jobs, return_exceptions=True)
        async with application.state.slot:
            await application.state.stack.aclose()


class DeviceStream(StreamingResponse):
    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # A disconnect during send can leave the generator suspended at
            # yield, holding the device slot until garbage collection.
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    headers = request.headers
    if headers.get("host") != AUTHORITY or headers.get("origin") not in (None, f"http://{AUTHORITY}"):
        return PlainTextResponse("Use the local Fold address.", 403)
    if request.method == "POST" and headers.get("x-fold") != "1":
        return PlainTextResponse("Open Fold to make this request.", 403)
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "img-src 'self' blob:; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        ),
        "Cross-Origin-Resource-Policy": "same-origin",
        "Referrer-Policy": "no-referrer",
        "X-DNS-Prefetch-Control": "off",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
    })
    return response


async def read_body(request: Request, limit: int) -> bytes:
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > limit:
            raise HTTPException(413, "That input is too large. Try a shorter document or chat.")
        buf.extend(chunk)
    return bytes(buf)


@app.get("/api/status")
async def status():
    return {"app": "fold", "model": MODEL, "state": app.state.model.state}


@app.get("/api/image/status")
async def image_status():
    return {"installed": await asyncio.to_thread(installed)}


async def generate_image(job: ImageRequest):
    # An image run holds the same device lock as a text run. Checkpoint the
    # actual user-visible events, never the prompt or the model's reasoning.
    try:
        async with app.state.slot:
            if app.state.stopping:
                return
            yield packet(progress={"label": "Pausing Neutrino-2", "detail": "Freeing memory for FLUX.3"})
            try:
                with anyio.CancelScope(shield=True):
                    app.state.model.state = "rendering"
                    await app.state.stack.aclose()
                yield packet(progress={"label": "Starting FLUX.3 Klein"})
                async with aclosing(render(job)) as events:
                    async for event in events:
                        if "error" in event:
                            yield packet(**event)
                            return
                        yield packet(**event)
            finally:
                # This also runs when the user stops the render or closes a tab.
                if not app.state.stopping:
                    with anyio.CancelScope(shield=True):
                        await start_text()
        yield packet(done=True)
    except Exception as exc:
        print(f"Image generation failed ({type(exc).__name__})", flush=True)
        yield packet(error="The image worker stopped. Close memory-heavy apps and try a smaller image.")


@app.post("/api/image")
async def create_image(request: Request):
    try:
        job = ImageRequest.model_validate_json(await read_body(request, 7 * 1024 * 1024))
    except ValidationError:
        raise HTTPException(422, "Check the image description, dimensions, reference and seed.") from None
    if not await asyncio.to_thread(installed):
        raise HTTPException(503, "Run Install Images.command to install the FLUX.3 weights on this Mac.")
    if app.state.slot.locked() or app.state.model.state != "ready":
        raise HTTPException(409, "Wait for the current model operation to finish and try again.")
    return DeviceStream(generate_image(job), media_type="application/x-ndjson")


@app.post("/api/read")
async def read_document(request: Request):
    # Raw bytes keep multipart parsers from spooling private documents to disk.
    name = unquote(request.headers.get("x-filename", ""))
    if not name or len(name) > 255:
        raise HTTPException(400, "Choose a file with a shorter name.")
    data = await read_body(request, MAX_FILE_BYTES)
    try:
        text = await asyncio.to_thread(extract_text, name, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"name": name, "text": text}


class ResearchModel:
    """Reserve the device for inference only. HTTP reads never hold the model lock."""

    def __init__(self, state):
        self.state = state
        self.options = {}

    @contextmanager
    def override(self, **options):
        previous, self.options = self.options, {**self.options, **options}
        try:
            yield
        finally:
            self.options = previous

    async def run(self, *args, **kwargs):
        async with self.state.slot:
            if self.state.stopping or self.state.model.state != "ready":
                raise RuntimeError("Model unavailable")
            # Image generation may have replaced the text agent during a page read.
            agent = self.state.agent
            with agent.override(**self.options):
                return await agent.run(*args, **kwargs)


@app.post("/api/research")
async def start_research(request: Request):
    try:
        job = ResearchRequest.model_validate_json(await read_body(request, 8192))
    except ValidationError:
        raise HTTPException(422, "Enter a public topic and approve the search and page limits.") from None
    if app.state.model.state != "ready":
        raise HTTPException(503, "Wait for Neutrino-2 to be ready and approve the run again.")
    if app.state.slot.locked() or app.state.research_gate.locked():
        raise HTTPException(409, "Wait for the current model operation to finish.")

    async def generate():
        try:
            if app.state.research_gate.locked():
                yield packet(error="Another research run is active. Review the budget and try again.")
                return
            async with app.state.research_gate:
                if app.state.stopping or app.state.model.state != "ready":
                    yield packet(error="The model is restarting. Review the budget and try again.")
                    return
                async with aclosing(research(ResearchModel(app.state), job)) as events:
                    async for part in events:
                        yield part
        except Exception as exc:
            print(f"Research stopped ({type(exc).__name__})", flush=True)
            yield packet(error="Research stopped before the report was ready. Review the sources or try again.")

    return DeviceStream(generate(), media_type="application/x-ndjson")


@app.post("/api/agent/decide")
async def agent_decide(request: Request):
    try:
        job = DecisionRequest.model_validate_json(await read_body(request, 128 * 1024))
    except ValidationError:
        raise HTTPException(422, "Use a question up to 1,000 characters and input up to 20,000 characters.") from None
    if app.state.stopping or app.state.model.state != "ready":
        raise HTTPException(503, "Wait for the local model to be ready.")
    return DeviceStream(decision_response(app.state, job), media_type="application/json")


@app.post("/api/chat")
async def chat(request: Request):
    try:
        data = Chat.model_validate_json(await read_body(request, 512 * 1024))
    except ValidationError as exc:
        if any(e["loc"][:1] == ("web",) for e in exc.errors(include_input=False)):
            raise HTTPException(422, "Use a public HTTPS link or a search up to 300 characters.") from None
        if any("Estimated context limit" in e["msg"] for e in exc.errors(include_input=False)):
            raise HTTPException(422, "This text may exceed the model’s context. Shorten it or split the attachment.") from None
        if any(e["loc"][:1] == ("skills",) or "Skills are available" in e["msg"]
               for e in exc.errors(include_input=False)):
            raise HTTPException(422, "Choose up to three valid skills for local chat only.") from None
        # Keep Pydantic from reflecting document text in validation errors.
        raise HTTPException(422, "Check your message or start a shorter chat. The limit is 64,000 characters.") from None
    token = request.headers.get("x-fold-session", "")
    view = ProjectView(app.state.vault, data.project.id, token) if data.project else None
    selected = skills.resolve(data.skills, app.state.vault, token) if data.skills else []
    saved = [s for s in selected if s.id.startswith("vault/")]
    try:
        prefix = data.skill_prompt(selected) if selected else ""
    except ValueError:
        raise HTTPException(422, "These skills and messages exceed the model’s context. Remove a skill or shorten the chat.") from None

    def check_saved():
        if saved:
            current = app.state.vault.check(token, touch=False).skills
            if any(s not in current for s in saved):
                raise HTTPException(409, "A selected skill was removed. Select skills again.")

    if app.state.model.state != "ready":
        raise HTTPException(503, "Neutrino-2 is unavailable. Check the model status and retry.")

    async def generate():
        try:
            if not (data.agent_step or view or selected or data.web or data.page_context or data.mode != "chat"):
                latest = data.messages[-1]
                direct = direct_answer(latest.text, latest.file.text if latest.file else None)
                if direct:
                    tool, answer = direct
                    yield packet(progress=PROGRESS[tool])
                    yield packet(text=answer)
                    yield packet(done=True)
                    return
            queued = app.state.slot.locked()
            if queued:
                yield packet(progress={"label": "Waiting for another task on this Mac",
                                       "detail": "Fold will start automatically when the model is free."})
            async with app.state.slot:
                if app.state.model.state != "ready":
                    yield packet(error="Neutrino-2 is restarting. Retry when the green dot appears.")
                    return
                if queued:
                    yield packet(progress={"label": "Working locally"})
                options = {}
                if view:
                    view.check()
                    yield packet(progress={"label": "Searching this project", "detail": "On this Mac"})
                    query = follow_up(data.messages)
                    hits = await view.search(query, memory=data.project.memory,
                                             overview=True, chat=True)
                    context = hits.context(view.project)
                    yield packet(projectContext=context)
                    view.check()
                    message = (clarify_ids(query, hits.passages) if hits.passages
                               else missing_evidence(data.messages, data.project.memory))
                    if message:
                        if data.agent_step:
                            yield packet(error="Check the project sources or ask a more specific project question.")
                            return
                        yield packet(text=message)
                        view.check()
                        yield packet(done=True)
                        return
                    method = "Meaning and keywords" if hits.semantic else "Keywords only"
                    yield packet(progress={"label": "Writing a reply", "detail": method})
                    view.check()
                    options["context"] = context
                if prefix:
                    check_saved()
                    options["skill_prompt"] = prefix
                async with aclosing(complete(app.state.agent, data, **options)) as events:
                    async for part in events:
                        check_saved()
                        if view:
                            view.check()
                        yield part
        except HTTPException as exc:
            yield packet(error=exc.detail, locked=exc.status_code == 401)
        except ModelHTTPError as exc:
            if exc.status_code in (400, 413):
                yield packet(error="The model couldn't fit this chat. Start a new chat or shorten the attachment.")
            else:
                yield packet(error="Neutrino-2 could not finish this reply. Please retry.")
        except Exception as exc:
            # No exception bodies or conversation content in logs.
            print(f"Generation failed ({type(exc).__name__})", flush=True)
            yield packet(error="The local model stopped responding. Retry or restart Fold.")

    return DeviceStream(generate(), media_type="application/x-ndjson")


for group in (activity, agent_jobs, projects, workflows, connectors, voice, skills, sheet_api, scan,
              mac_imports, library_checks, github_brief, agent_templates):
    app.include_router(group.router)
app.mount("/", StaticFiles(directory=DIST, html=True, check_dir=False), name="browser")
