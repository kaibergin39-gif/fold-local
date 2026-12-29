"""Opt-in local Zotero metadata and individually reviewed public DOI checks."""

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, field_validator

from .connector_reads import consume, issue, parse, run_reader
from .reference_worker import CROSSREF, Lookup, RequestData, Result, Search, reference


router = APIRouter(prefix="/api/connectors/research")
_WORKER = Path(__file__).with_name("reference_worker.py")


class Review(RequestData):
    tab: str = Field(pattern=r"^[a-f0-9]{32}$")
    dois: list[str] = Field(min_length=1, max_length=5)

    @field_validator("dois")
    @classmethod
    def identifiers(cls, entries):
        if len(set(d.casefold() for d in entries)) != len(entries):
            raise ValueError("Duplicate identifier.")
        return [Lookup(doi=entry).doi for entry in entries]


class Approved(Review):
    ticket: str = Field(pattern=r"^[a-f0-9]{48}$")


@router.post("/zotero")
async def zotero(request: Request):
    job = await parse(request, Search, 2048)
    result = await run_reader(_WORKER, job, Result, timeout=5)
    if result.status != "ok":
        raise HTTPException(503, "Open Zotero and enable its local API in Advanced settings, or use a CSL JSON export.")
    return {"items": result.items}


@router.post("/import")
async def imported(request: Request):
    # A user-selected CSL JSON export also works without Zotero or its local API.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 1024 * 1024:
            raise HTTPException(413, "Choose a CSL JSON export up to 1 MiB.")
        raw.extend(chunk)
    try:
        items = json.loads(raw)
    except (ValueError, RecursionError):
        items = None
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise HTTPException(422, "Choose a CSL JSON array with up to 100 references.")
    records = [r for item in items if (r := reference(item))]
    if not records:
        raise HTTPException(422, "This file has no readable reference titles.")
    return {"items": records}


@router.post("/review")
async def review(request: Request):
    selection = await parse(request, Review, 4096)
    return {
        "ticket": issue(request, selection.tab, selection),
        "urls": ["https://" + CROSSREF + Lookup(doi=d).path for d in selection.dois],
    }


@router.post("/crossref")
async def crossref(request: Request):
    approval = await parse(request, Approved, 4096)
    selection = Review(tab=approval.tab, dois=approval.dois)
    consume(request, approval.tab, selection, approval.ticket)
    state = request.app.state
    if not hasattr(state, "crossref_lock"):
        state.crossref_lock = asyncio.Lock()
    if state.crossref_lock.locked():
        raise HTTPException(409, "A Crossref check is in progress. Review again when it finishes.")
    records = []
    async with state.crossref_lock:
        # One request per approved DOI, single threaded. Never retry or follow redirects.
        limited = False
        for index, doi in enumerate(selection.dois):
            if limited:
                records.append({"doi": doi, "status": "skipped"})
                continue
            if index:
                await asyncio.sleep(1)
            if await request.is_disconnected():
                break
            try:
                result = await run_reader(_WORKER, Lookup(doi=doi), Result)
            except HTTPException:
                result = Result(status="unavailable")
            limited = result.status == "limited"
            match = result.items[0] if result.items else None
            if result.status == "ok" and match and match.doi.casefold() == doi.casefold():
                records.append({"doi": doi, "status": "ok", "item": match})
            else:
                status = result.status if result.status != "ok" else "unavailable"
                records.append({"doi": doi, "status": status})
    return {"records": records}
