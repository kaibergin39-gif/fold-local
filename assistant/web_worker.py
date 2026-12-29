"""Disposable internet worker. No agent, document reader, or chat access."""

import json
import re
import sys
from urllib.parse import urlencode, urlsplit

from .web_fetch import NoPageText, RateLimited, WebError, fetch, validate_url
from .web_lookup import MAX_PAGE_TEXT, WebRequest, WebSource

SEARCH_URL = "https://api.mwmbl.org/api/v2/search/"


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069]", " ", value)
    return " ".join(text.split())[:limit]


def _shortlist(query: str, hits: list[WebSource]) -> list[WebSource]:
    """Prefer a variety of relevant pages over repeated results from one site."""
    terms = set(re.findall(r"\w{2,}", query.casefold()))
    if len(hits) <= 5 or not terms:
        return hits[:5]
    ranked = []
    for pos, hit in enumerate(hits):
        title = set(re.findall(r"\w+", hit.title.casefold()))
        # The index often truncates the final word in a result title.
        if hit.title.endswith("…"):
            tail = re.search(r"(\w{4,})…$", hit.title.casefold())
            if tail:
                title.update(word for word in terms if word.startswith(tail[1]))
        body = set(re.findall(r"\w+", hit.text.casefold()))
        site = urlsplit(hit.url)
        coverage = len(terms & (title | body)) / len(terms)
        score = 8 * coverage + 2 * len(terms & title) / len(terms)
        # A discussion about a product is rarely its primary reference.
        if re.search(r"/(forums?|issues|pull|tags?|topics?|videos?)/", site.path):
            score -= 2
        ranked.append((score - pos / 8, site.hostname.removeprefix("www."), hit))
    chosen, seen = [], set()
    while ranked and len(chosen) < 5:
        best = max(ranked, key=lambda row: row[0] - 3 * (row[1] in seen))
        ranked.remove(best)
        chosen.append(best[2])
        seen.add(best[1])
    return chosen


def _search(query: str) -> list[WebSource]:
    page = fetch(SEARCH_URL + "?" + urlencode({"q": query}), max_bytes=500_000)
    try:
        data = json.loads(page.text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise WebError("Mwmbl did not return usable search results. Try a public HTTPS link.")
    sources = []
    seen = set()
    for hit in data["results"]:
        if not isinstance(hit, dict):
            continue
        try:
            url = validate_url(hit.get("url"))
        except WebError:
            continue
        text = _clean(hit.get("content"), 500)
        if url in seen or not text:
            continue
        title = _clean(hit.get("title"), 200) or urlsplit(url).hostname[:200]
        sources.append(WebSource(title=title, url=url, text=text))
        seen.add(url)
        if len(sources) == 40:
            break
    if not sources:
        raise WebError("Mwmbl found no usable results. Try fewer keywords or paste a public HTTPS link.")
    return _shortlist(query, sources)


def lookup(job: WebRequest) -> list[WebSource]:
    if job.kind == "search":
        return _search(job.value)

    from .web_text import extract_page
    page = fetch(job.value)
    title, text = extract_page(page.text, page.mime, limit=MAX_PAGE_TEXT)
    if not text:
        raise NoPageText("No readable page text was available. Try rendering the page with Playwright.")
    return [WebSource(title=title or urlsplit(page.url).hostname[:200], url=page.url, text=text)]


if __name__ == "__main__":
    try:
        job = WebRequest.model_validate_json(sys.stdin.buffer.read(65536))
        payload = [s.model_dump() for s in lookup(job)]
    except WebError as exc:
        payload = {"error": str(exc), "rate_limited": isinstance(exc, RateLimited),
                   "no_text": isinstance(exc, NoPageText)}
    except Exception:
        payload = {"error": "The web lookup failed. Check your connection or try a different page."}
    print(json.dumps(payload))
