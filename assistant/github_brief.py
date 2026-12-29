"""Review both public GitHub URLs and spend a tab-bound, single-use ticket."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .connector_reads import consume, issue, parse, run_reader
from .connectors import Session
from .github_worker import HOST, Query, Result

router = APIRouter(prefix="/api/connectors/github")


class Review(Session):
    query: Query


class Run(Review):
    ticket: str = Field(pattern=r"^[a-f0-9]{48}$")


@router.post("/review")
async def review(request: Request):
    data = await parse(request, Review)
    return {
        "ticket": issue(request, data.tab, data.query),
        "start": data.query.start,
        "urls": ["https://" + HOST + path for path in data.query.paths()],
    }


@router.post("/run")
async def run(request: Request):
    data = await parse(request, Run)
    consume(request, data.tab, data.query, data.ticket)
    try:
        return await run_reader(Path(__file__).with_name("github_worker.py"), data.query, Result, timeout=18)
    except HTTPException as error:
        if error.status_code != 502:
            raise
        raise HTTPException(502, "GitHub could not return both searches. Check the public repository name "
                            "or try again later if anonymous requests are limited.") from None
