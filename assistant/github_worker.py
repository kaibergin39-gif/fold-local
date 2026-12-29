"""Anonymous GitHub search, fixed to two non-redirecting reads of one public repository."""

import json
import re
import ssl
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

import certifi
from pydantic import BaseModel, ConfigDict, Field, field_validator

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant.web_fetch import _PinnedHTTPS, _read

HOST = "api.github.com"
LIMIT = 10
_REPO = r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9._-]{1,100}$"


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Query(Data):
    repository: str = Field(pattern=_REPO)
    end: date
    days: int = Field(ge=1, le=31)

    @field_validator("repository")
    @classmethod
    def check_repository(cls, value):
        if value.split("/")[1] in (".", ".."):
            raise ValueError("Check the repository.")
        return value

    @field_validator("end")
    @classmethod
    def check_end(cls, value):
        if not date(2008, 1, 1) <= value <= datetime.now(UTC).date():
            raise ValueError("Check the end date.")
        return value

    @property
    def start(self) -> date:
        return self.end - timedelta(days=self.days - 1)

    def paths(self) -> list[str]:
        return ["/search/issues?" + urlencode({
            "q": f"repo:{self.repository} {filters}:{self.start}..{self.end}",
            "sort": "updated", "order": "desc", "per_page": LIMIT,
        }) for filters in ("is:pr is:merged merged", "is:issue is:open created")]


class Entry(Data):
    number: int = Field(gt=0, le=2**53-1)
    title: str = Field(min_length=1, max_length=256)
    date: date
    action: Literal["merged", "closed", "opened"]


class Section(Data):
    total: int = Field(ge=0)
    partial: bool
    items: list[Entry] = Field(max_length=LIMIT)


class Result(Data):
    merged: Section
    issues: Section


def _entry(raw: dict, query: Query, merged: bool) -> Entry:
    expected = f"https://{HOST}/repos/{query.repository}"
    if raw["repository_url"].lower() != expected.lower():
        raise ValueError
    if merged:
        if raw["state"] != "closed" or not isinstance(raw["pull_request"], dict):
            raise ValueError
        # Some search responses omit merged_at. Never present closed_at as the merge date.
        action = "merged" if "merged_at" in raw["pull_request"] else "closed"
        timestamp = raw["pull_request"].get("merged_at", raw.get("closed_at"))
    else:
        if raw["state"] != "open" or "pull_request" in raw:
            raise ValueError
        action, timestamp = "opened", raw["created_at"]
    if not timestamp.endswith("Z"):
        raise ValueError
    when = datetime.fromisoformat(timestamp).date()
    if not query.start <= when <= query.end:
        raise ValueError
    title = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069\ud800-\udfff]", " ", raw["title"])
    title = " ".join(title.split())
    return Entry(number=raw["number"], title=title if len(title) <= 256 else title[:255]+"…",
                 date=when, action=action)


def _section(payload: dict, query: Query, merged: bool) -> Section:
    if not isinstance(payload["items"], list):
        raise ValueError
    items = {}
    for raw in payload["items"][:LIMIT]:
        try:
            item = _entry(raw, query, merged)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        items[item.number] = item
    result = Section(total=payload["total_count"], partial=payload["incomplete_results"],
                     items=list(items.values()))
    if len(items) != min(result.total, LIMIT) or len(payload["items"]) != len(items):
        result.partial = True
    return result


def _get(path: str) -> dict:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=certifi.where())
    with closing(_PinnedHTTPS(HOST, 443, timeout=5, context=context)) as client:
        client.request("GET", path, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "FoldLocalReader/0.1",
            "X-GitHub-Api-Version": "2026-03-10", "Connection": "close",
        })
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError
            page = _read(response, path, max_bytes=1_500_000)
            if page.mime != "application/json":
                raise ValueError
            return json.loads(page.text)


def read(query: Query) -> Result:
    pulls, issues = query.paths()
    return Result(merged=_section(_get(pulls), query, True), issues=_section(_get(issues), query, False))


if __name__ == "__main__":
    try:
        job = Query.model_validate_json(sys.stdin.buffer.read(2048))
        sys.stdout.buffer.write(read(job).model_dump_json().encode())
    except Exception:
        # The parent maps missing output to a fixed error. Never echo search
        # responses, exception strings or repository names on the error path.
        sys.exit(1)
