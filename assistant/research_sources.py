"""One approved research job. Only search results can become page requests."""

import re
from asyncio import gather, sleep
from time import monotonic
from typing import Literal
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .web_fetch import RateLimited, WebError
from .web_lookup import WebRequest, WebSource, run_lookup


_LINK = re.compile(r"//|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):", re.I)


def _terms(value: str, limit: int) -> bool:
    return (isinstance(value, str) and 1 <= len(value.strip()) <= limit
            and value.isprintable() and not _LINK.search(normalize("NFKC", value)))


def valid_query(value: str) -> bool:
    return _terms(value, 300)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)
    topic: str = Field(min_length=3, max_length=400)
    searches: int = Field(ge=1, le=4)
    pages: int = Field(ge=0, le=8)
    approved: bool
    mode: Literal["standard", "deep"] = "standard"

    @field_validator("topic", mode="before")
    @classmethod
    def check_topic(cls, value):
        if not _terms(value, 400):
            raise ValueError("Enter a research topic without links or control characters.")
        return value.strip()

    @field_validator("approved")
    @classmethod
    def require_approval(cls, value):
        if not value:
            raise ValueError("Review and approve the research budget first.")
        return value


class Evidence(WebSource):
    read: bool = False


# Shared across jobs on the local server's event loop. Waiters recheck the
# deadline when they wake so simultaneous searches cannot take the same slot.
_next_search = 0.0


async def _pace_search():
    global _next_search
    while (delay := _next_search - monotonic()) > 0:
        await sleep(delay)
    _next_search = monotonic() + 1


async def _collect(request: WebRequest) -> list[Evidence]:
    page = request.kind == "page"
    try:
        hits = await run_lookup(request)
        if not hits or len(hits) > (1 if page else 5):
            raise ValueError
        hits = [s for s in hits if s.text.strip()]
        if not hits:
            raise ValueError
        return [Evidence(title=s.title, url=s.url, text=s.text, read=page) for s in hits]
    except RateLimited:
        raise RateLimited("The website is limiting requests. Please try again later.") from None
    except Exception:
        # A worker failure must not reflect queries, addresses or page contents.
        if page:
            raise WebError("Could not read that page. Kept the search excerpt.") from None
        raise WebError("The search failed. Try different keywords or continue with existing results.") from None


class ResearchSources:
    def __init__(self, job: ResearchRequest):
        self.job = job
        self.searches_used = self.pages_used = 0
        self.queries: list[str] = []
        self.sources: list[Evidence] = []
        self.origins: list[int] = []
        self._query_keys: set[str] = set()
        self._targets: list[str] = []
        self._known: set[str] = set()
        self._tried: set[int] = set()
        self._aliases: set[int] = set()

    async def search(self, query: str) -> None:
        if not valid_query(query):
            raise WebError("Use up to 300 characters of search terms without links.")
        query = " ".join(query.split())
        key = normalize("NFKC", query).casefold()
        if key in self._query_keys:
            raise WebError("That search was already attempted. Use different keywords.")
        if self.searches_used >= self.job.searches:
            raise WebError("Search budget reached. Continue with existing results.")

        # Reserve before *any* suspension, including the rate limit. Attempts
        # remain spent on cancellation, timeout, empty results or worker failure.
        self.searches_used += 1
        attempt = self.searches_used
        self.queries.append(query)
        self._query_keys.add(key)
        await _pace_search()
        for hit in await _collect(WebRequest(kind="search", value=query)):
            if hit.url not in self._known:
                self._known.add(hit.url)
                self._targets.append(hit.url)
                self.sources.append(hit)
                self.origins.append(attempt)

    def unread(self) -> list[int]:
        return [i for i in range(1, len(self._targets) + 1) if i not in self._tried]

    async def read(self, index: int) -> None:
        errors = await self.read_pages([index])
        if errors:
            raise errors[0]

    async def read_pages(self, indices: list[int]) -> list[WebError]:
        """Reserve both reads up front, then apply redirects in the original order."""
        if not 1 <= len(indices) <= 2 or any(
                type(i) is not int or not 1 <= i <= len(self._targets) for i in indices):
            raise WebError("Choose one or two numbered search results.")
        if self._tried.intersection(indices) or len(set(indices)) != len(indices):
            raise WebError("That page was already attempted. Choose a different result.")
        if self.pages_used + len(indices) > self.job.pages:
            raise WebError("Page budget reached. Continue with existing evidence.")
        self.pages_used += len(indices)
        self._tried.update(indices)
        results = await gather(*(_collect(WebRequest(kind="page", value=self._targets[i - 1]))
                                 for i in indices), return_exceptions=True)
        errors = []
        for index, result in zip(indices, results):
            try:
                if isinstance(result, BaseException):
                    raise result
                self._accept_page(index, result[0])
            except WebError as exc:
                errors.append(exc)
        return errors

    def _accept_page(self, index: int, page: Evidence):
        # A video player or JavaScript shell can return a successful HTTP
        # response with a few navigation labels and no actual article.
        if (page.text.startswith("Page description (metadata only)") or
                (len(page.text.strip()) < 80 and len(self.sources[index - 1].text) > 100)):
            raise WebError("Not enough readable text. Kept the search excerpt.")

        # Preserve the original numbers while ranking, but don't later count
        # a redirect and its destination as two independent sources.
        target = next((i for i, s in enumerate(self.sources, 1) if s.url == page.url), index)
        if index != target:
            self._aliases.add(index)
        self._tried.add(target)
        self._known.add(page.url)
        self.sources[target - 1] = page

    def evidence(self, ranking: list[int]) -> list[Evidence]:
        """Freeze citation order once. Prefer read pages over excerpts and mirrors."""
        read = [i for i, source in enumerate(self.sources, 1) if source.read]
        selected, seen = [], set()
        for i in dict.fromkeys(read + ranking):
            if i in self._aliases:
                continue
            source = self.sources[i - 1]
            key = " ".join(source.text.casefold().split())
            if len(key) >= 100 and key in seen:
                continue
            seen.add(key)
            selected.append(source)
            if len(selected) == 8:
                break
        return selected
