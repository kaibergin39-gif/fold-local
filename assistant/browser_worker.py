"""One disposable browser job. Only the pinned HTTPS reader can fetch page data."""

import asyncio
import json
import re
import signal
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import playwright
from playwright.async_api import Error as BrowserError, Route, TimeoutError as BrowserTimeout, async_playwright

from .browser_links import links, require_cli
from .web_fetch import Page, RateLimited, WebError, fetch, validate_url
from .web_lookup import BrowserResult, Failure, MAX_PAGE_TEXT, WebRequest, WebSource
from .web_text import extract_page

_ROOT = Path(__file__).resolve().parents[1]
# Chromium is offline. Fulfill just the initial document and a bounded set
# of anonymous, same-origin requests. No browser headers or cookies go out.
_DATA = {"application/json", "text/plain", "text/html", "application/xhtml+xml"}
_TYPES = {
    "script": {"application/javascript", "text/javascript", "application/x-javascript",
               "text/ecmascript", "application/ecmascript"},
    "stylesheet": {"text/css"}, "xhr": _DATA, "fetch": _DATA,
}
_POLICY = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
           "connect-src 'self'; base-uri 'self'; form-action 'none'; frame-src 'none'; "
           "worker-src 'none'; sandbox allow-scripts allow-same-origin")
_MAX_RESOURCES = 24
_RESOURCE_BYTES = 6_000_000
_INCOMPLETE = re.compile(r"(?:^|please |must |need to )enable javascript|javascript (?:is )?required|"
                         r"^loading[.… ]*$", re.I)


class BrowserReader:
    def __init__(self, document: Page):
        self.document = document
        self.origin = urlsplit(document.url).netloc
        self.remaining = _RESOURCE_BYTES
        self.slots = asyncio.Semaphore(3)
        self.seen: set[str] = set()
        self.started = False
        self.stopped = False

    async def resource(self, method: str, kind: str, address: str) -> Page | None:
        if method != "GET" or kind not in _TYPES:
            return None
        url = validate_url(address)
        if (urlsplit(url).netloc != self.origin or url in self.seen or url == self.document.url
                or len(self.seen) >= _MAX_RESOURCES):
            return None
        self.seen.add(url)
        async with self.slots:
            if self.stopped or self.remaining <= 0:
                return None
            # Reserve before yielding. Failures forfeit their allowance.
            reserved = min(self.remaining, 2_000_000)
            self.remaining -= reserved
            page = await asyncio.to_thread(fetch, url, max_bytes=reserved,
                                           origin=self.origin, allowed=_TYPES[kind])
            size = len(page.text.encode())
            if size <= reserved:
                self.remaining += reserved - size
                return page
        return None

    async def route(self, route: Route):
        request = route.request
        try:
            if (not self.started and request.resource_type == "document" and request.method == "GET"
                    and request.frame.parent_frame is None):
                # Chromium normalizes dot segments, quotes and Unicode. Serve
                # only the already reviewed, pinned document on this first load.
                self.started = True
                page = self.document
            else:
                page = await self.resource(request.method, request.resource_type, request.url)
            if page is not None:
                await route.fulfill(status=200, body=page.text.encode(), headers={
                    "content-type": page.mime + "; charset=utf-8",
                    "content-security-policy": _POLICY, "cache-control": "no-store",
                    "referrer-policy": "no-referrer", "x-content-type-options": "nosniff",
                })
                return
        except (WebError, BrowserError):
            pass
        try:
            await route.abort()
        except BrowserError:
            pass  # The tab was already disposed.


def _shell() -> Path:
    # Setup installs only the headless build into a Fold-owned directory.
    location = _ROOT / ".tools/browsers"
    manifest = Path(playwright.__file__).parent / "driver/package/browsers.json"
    versions = json.loads(manifest.read_text())["browsers"]
    revision = next(v["revision"] for v in versions if v["name"] == "chromium-headless-shell")
    shell = location / f"chromium_headless_shell-{revision}/chrome-headless-shell-mac-arm64/chrome-headless-shell"
    if not shell.is_file():
        raise WebError("Playwright needs its browser. Run Setup.command and restart Fold.")
    return shell


async def _read(pw, document: Page, job: WebRequest, inspect: bool) -> tuple[WebSource, list[str]]:
    reader = BrowserReader(document)
    flags = ["--disable-background-networking", "--disable-quic", "--disable-extensions",
             "--disable-gpu", "--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=http://fold.invalid:1",
             "--proxy-bypass-list=<-loopback>", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
             "--disable-features=WebTransport,Prerender2,SpeculationRulesPrefetch", "--dns-prefetch-disable"]
    if inspect:
        flags += ["--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0"]
    with TemporaryDirectory(prefix="tab-") as profile:
        context = await pw.chromium.launch_persistent_context(
            profile, executable_path=_shell(), headless=True, chromium_sandbox=True, offline=True,
            accept_downloads=False, service_workers="block", args=flags, timeout=6000,
            ignore_default_args=["--disable-popup-blocking"],
        )
        try:
            await context.route("**/*", reader.route)
            await context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.pages[0]
            page.set_default_timeout(3000)
            await page.goto(document.url, wait_until="domcontentloaded", timeout=9000)
            # Do not let a polling SPA hold the whole research job open.
            try:
                await page.wait_for_load_state("networkidle", timeout=3000)
            except BrowserTimeout:
                pass
            body = page.locator("body")
            # Bound data before returning it over the browser control pipe.
            visible = "(el, limit) => el.innerText.slice(0, limit)"
            for delay in (.3, .6, 1.2):
                initial = (await body.evaluate(visible, 500)).strip()
                if initial and not _INCOMPLETE.search(initial):
                    break
                await asyncio.sleep(delay)
            main = page.locator('main:visible, [role="main"]:visible, article:visible')
            text = await main.first.evaluate(visible, MAX_PAGE_TEXT) if await main.count() == 1 else ""
            if len(text.strip()) < 80:
                text = await body.evaluate(visible, MAX_PAGE_TEXT)
            _, text = extract_page(text, "text/plain", limit=MAX_PAGE_TEXT)
            if not reader.started or not text or (len(text) < 500 and _INCOMPLETE.search(text)):
                raise WebError("This page did not expose readable text. Try another public page.")
            title = " ".join((await page.evaluate("document.title.slice(0, 200)")).split()) or reader.origin[:200]
            candidates = []
            if inspect:
                port, path = (Path(profile) / "DevToolsActivePort").read_text().splitlines()
                candidates = await links(f"ws://127.0.0.1:{port}{path}", page.url, job.focus)
            if urlsplit(validate_url(page.url)).netloc != reader.origin:
                raise WebError("The page tried to leave the approved site.")
            return WebSource(title=title, text=text, url=document.url, browser=job.browser), candidates
        finally:
            reader.stopped = True
            await context.close()


async def browse(job: WebRequest, limit: int) -> BrowserResult:
    if (job.kind != "page" or job.browser == "static" or not 1 <= limit <= 3
            or job.browser == "render" and limit != 1):
        raise WebError("Check the browser scope.")
    start = validate_url(job.value)
    origin = urlsplit(start).netloc
    visited: set[str] = set()
    queue = [start]
    sources = []
    attempts = 0
    async with async_playwright() as pw:
        while queue and attempts < limit:
            url = validate_url(queue.pop(0))
            if url in visited or urlsplit(url).netloc != origin:
                continue
            attempts += 1
            visited.add(url)
            try:
                async with asyncio.timeout(15):
                    document = await asyncio.to_thread(fetch, url, origin=origin)
                    if document.url != url and document.url in visited:
                        continue
                    visited.add(document.url)
                    inspect = attempts < limit and not any(link not in visited for link in queue)
                    source, more = await _read(pw, document, job, inspect)
            except (WebError, BrowserError, TimeoutError):
                if asyncio.current_task().cancelling():
                    raise asyncio.CancelledError
                if not sources:
                    raise
                continue  # Keep the verified earlier pages. A failed read is spent.
            sources.append(source)
            queue.extend(more)
    return BrowserResult(sources=sources, attempts=attempts)


async def main():
    task = asyncio.current_task()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        job = WebRequest.model_validate_json(sys.stdin.buffer.read(65536))
        _shell()
        if job.browser == "navigate":
            require_cli()
        result = await browse(job, int(sys.argv[1]))
    except WebError as exc:
        result = Failure(error=str(exc), rate_limited=isinstance(exc, RateLimited))
    except (TimeoutError, BrowserTimeout):
        result = Failure(error="The browser timed out. Try another page or use the standard reader.")
    except Exception:
        result = Failure(error="Could not render this page. Check the browser installation or try another site.")
    print(result.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
