"""One fixed-destination bibliographic read. Never follow links, redirects or proxies."""

import http.client
import json
import re
import ssl
import sys
from contextlib import closing
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlencode

import certifi
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant.web_fetch import _PinnedHTTPS, _read


class RequestData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Search(RequestData):
    query: str = Field(min_length=1, max_length=160)

    @field_validator("query")
    @classmethod
    def printable(cls, text):
        if not text.strip() or not text.isprintable():
            raise ValueError("Check the search.")
        return text.strip()


class Lookup(RequestData):
    doi: str = Field(min_length=8, max_length=180, pattern=r"^10\.[0-9]{4,9}/[-a-zA-Z0-9._;()/:]+$")

    @field_validator("doi")
    @classmethod
    def check_path(cls, value):
        if any(s in {"", ".", ".."} for s in value.split("/")):
            raise ValueError("Check the DOI.")
        return value

    @property
    def path(self) -> str:
        # Crossref requires literal forward slashes. Empty or relative segments are rejected above.
        return "/works/" + quote(self.doi, safe="/")


class Reference(RequestData):
    title: str = Field(max_length=280)
    authors: str = Field(max_length=160)
    year: str = Field(max_length=4)
    venue: str = Field(max_length=140)
    doi: str = Field(max_length=180)
    key: str = Field(max_length=8, default="")
    updates: bool = False


class Result(RequestData):
    status: Literal["ok", "missing", "limited", "unavailable"]
    items: list[Reference] = Field(max_length=10, default_factory=list)


_JOB = TypeAdapter(Search | Lookup)
CROSSREF = "api.crossref.org"


def _clean(value: object, limit: int) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    if not isinstance(value, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069\ud800-\udfff]", " ", value)
    return " ".join(text.split())[:limit]


def _year(data: dict) -> str:
    for key in ("published", "issued", "published-online", "published-print"):
        date = data.get(key)
        parts = date.get("date-parts") if isinstance(date, dict) else None
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            value = str(parts[0][0])
            if re.fullmatch(r"[1-9][0-9]{3}", value):
                return value
    match = re.search(r"\b[1-9][0-9]{3}\b", _clean(data.get("date"), 80))
    return match[0] if match else ""


def reference(item: object) -> Reference | None:
    """Whitelist bibliographic fields. Never include abstracts, notes, attachments or URLs."""
    if not isinstance(item, dict):
        return None
    data = item.get("data", item)
    if not isinstance(data, dict) or data.get("itemType") in ("note", "attachment", "annotation"):
        return None
    title = _clean(data.get("title"), 280)
    if not title:
        return None
    authors = []
    creators = data.get("creators", data.get("author"))
    if isinstance(creators, list):
        for person in creators[:10]:
            if isinstance(person, dict):
                last = person.get("lastName") or person.get("family") or person.get("name") or person.get("literal")
                if name := _clean(last, 64):
                    authors.append(name)
    doi = _clean(data.get("DOI"), 181)
    try:
        Lookup(doi=doi)
    except ValueError:
        doi = ""
    key = _clean(item.get("key"), 9)
    return Reference(
        title=title, authors=", ".join(authors)[:160], year=_year(data), doi=doi,
        venue=_clean(data.get("publicationTitle") or data.get("container-title") or data.get("publisher"), 140),
        key=key if re.fullmatch(r"[A-Z0-9]{8}", key) else "",
        updates=bool(data.get("update-to") or data.get("updated-by")),
    )


def read(job: Search | Lookup) -> Result:
    if isinstance(job, Search):
        connection = http.client.HTTPConnection("127.0.0.1", 23119, timeout=3)
        origin = "http://127.0.0.1:23119"
        path = "/api/users/0/items/top?" + urlencode({
            "q": job.query, "qmode": "titleCreatorYear", "format": "json", "limit": 10,
            "itemType": "-attachment || note || annotation",
        })
    else:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=certifi.where())
        connection = _PinnedHTTPS(CROSSREF, 443, timeout=5, context=context)
        origin = "https://" + CROSSREF
        path = job.path
    with closing(connection):
        connection.request("GET", path, headers={
            "Accept": "application/json", "Accept-Encoding": "identity",
            "User-Agent": "FoldLocalReader/0.1 (user-requested metadata checks)", "Connection": "close",
        })
        with connection.getresponse() as response:
            if response.status != 200:
                if isinstance(job, Lookup) and response.status in (404, 410):
                    return Result(status="missing")
                return Result(status="limited" if response.status == 429 else "unavailable")
            page = _read(response, origin + path, max_bytes=1024 * 1024)
            if page.mime != "application/json":
                return Result(status="unavailable")
            data = json.loads(page.text)
    if isinstance(job, Search):
        if isinstance(data, list):
            return Result(status="ok", items=[r for item in data[:10] if (r := reference(item))])
    elif isinstance(data, dict):
        record = reference(data.get("message"))
        if record and record.doi.casefold() == job.doi.casefold():
            return Result(status="ok", items=[record])
    return Result(status="unavailable")


if __name__ == "__main__":
    try:
        result = read(_JOB.validate_json(sys.stdin.buffer.read(4096)))
    except Exception:
        result = Result(status="unavailable")
    sys.stdout.buffer.write(result.model_dump_json().encode())
