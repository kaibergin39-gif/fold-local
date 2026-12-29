"""Reusable Agent Mode graphs. Saving a graph never grants access or starts a run."""
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, TypeAdapter, ValidationError

from .vault import AgentTemplate, Archive, Record, TemplateId, Vault, uid

router = APIRouter(prefix="/api/agent/templates")
MAX_SAVED = 50
MAX_GRAPH_BYTES = 64 * 1024


class Draft(AgentTemplate):
    id: TemplateId | Literal[""]


class ListTemplates(Record):
    op: Literal["list"]


class Save(Record):
    op: Literal["save"]
    flow: Draft


class Delete(Record):
    op: Literal["delete"]
    id: TemplateId


COMMAND = TypeAdapter(Annotated[ListTemplates | Save | Delete, Field(discriminator="op")])


def _reject_constant(_):
    raise ValueError("Non-finite JSON number")


def _find(saved: list[AgentTemplate], key: str) -> AgentTemplate:
    for template in saved:
        if template.id == key:
            return template
    raise HTTPException(404, "This workflow was deleted. Reopen Agent mode to refresh the list.")


@router.post("")
async def manage(request: Request):
    from .api import read_body
    try:
        # Bound the envelope even if every character is encoded as a JSON escape.
        cmd = COMMAND.validate_json(await read_body(request, 6 * MAX_GRAPH_BYTES + 4096))
    except ValidationError:
        raise HTTPException(422, "Check the workflow and enter a name of up to 80 characters.") from None

    vault: Vault = request.app.state.vault
    token = request.headers.get("x-fold-session", "")
    saved = vault.check(token, touch=not isinstance(cmd, ListTemplates)).agent_templates
    if isinstance(cmd, ListTemplates):
        return {"flows": saved}
    if isinstance(cmd, Delete):
        target = _find(saved, cmd.id)
        vault.commit(lambda data: data.agent_templates.remove(target))
        return {"ok": True}

    flow = cmd.flow
    if len(flow.graph.encode()) > MAX_GRAPH_BYTES:
        raise HTTPException(413, "Reduce the workflow to 64 KiB or less.")
    try:
        # The editor owns versioning and node semantics. Only accept inert JSON.
        if not isinstance(json.loads(flow.graph, parse_constant=_reject_constant), dict):
            raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(422, "Check the workflow format and try again.") from None

    previous = _find(saved, flow.id) if flow.id else None
    if not previous and len(saved) >= MAX_SAVED:
        raise HTTPException(422, f"Up to {MAX_SAVED} workflows fit in your vault.")
    if any(item.id != flow.id and item.name.casefold() == flow.name.casefold() for item in saved):
        raise HTTPException(409, "A workflow with this name already exists.")
    stored = AgentTemplate(id=flow.id or uid(), name=flow.name, graph=flow.graph)

    def write(archive: Archive):
        if previous:
            archive.agent_templates.remove(previous)
        archive.agent_templates.insert(0, stored)

    vault.commit(write)
    return {"flow": stored}
