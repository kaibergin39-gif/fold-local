"""Offline tests for the disposable browser and its only network bridge."""

import asyncio
import io
import unittest
from http.client import HTTPResponse
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from assistant import browser_worker as bw
from assistant.browser_links import require_cli
from assistant.web_fetch import Page, WebError, fetch
from assistant.web_lookup import WebRequest, WebSource


SITE = "https://supplier.example"
START = SITE + "/offers"
HTML = Page(START, "<main>Office supplies</main>", "text/html")
RENDER = WebRequest(kind="page", value=START, browser="render")
TRAVERSE = WebRequest(kind="page", value=START, browser="navigate", focus="warranty")


def route(kind, address, method="GET", child=False):
    request = SimpleNamespace(method=method, resource_type=kind, url=address,
                              frame=SimpleNamespace(parent_frame=object() if child else None))
    return SimpleNamespace(request=request, fulfill=AsyncMock(), abort=AsyncMock())


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fetch = self.enterContext(patch.object(bw, "fetch"))

    async def test_only_one_document_and_anonymous_same_origin_data(self):
        reader = bw.BrowserReader(HTML)
        document = route("document", START)
        await reader.route(document)
        response = document.fulfill.await_args.kwargs
        self.assertEqual(response["body"], HTML.text.encode())
        self.assertEqual(response["headers"]["referrer-policy"], "no-referrer")
        self.assertEqual(response["headers"]["cache-control"], "no-store")
        self.assertIn("form-action 'none'", response["headers"]["content-security-policy"])
        for request in [
            route("document", SITE + "/popup"), route("document", SITE + "/iframe", child=True),
            route("fetch", SITE + "/order", "POST"), route("xhr", SITE + "/lines", "DELETE"),
            route("fetch", START), route("image", SITE + "/pixel"), route("worker", SITE + "/worker.js"),
            route("script", "https://cdn.supplier.example/library.js"), route("xhr", "http://supplier.example"),
            route("fetch", "https://127.0.0.1/"), route("fetch", "https://[::1]:8765/"),
            route("stylesheet", "https://intranet.local/style.css"), route("fetch", "https://192.168.1.1"),
        ]:
            with self.subTest(request=request.request):
                await reader.route(request)
                request.abort.assert_awaited_once()
                request.fulfill.assert_not_awaited()
        self.fetch.assert_not_called()
        for kind, mime in [("script", "text/javascript"), ("stylesheet", "text/css"),
                           ("xhr", "application/json"), ("fetch", "text/plain")]:
            url = SITE + "/" + kind
            self.fetch.return_value = Page(url, "body", mime)
            asset = route(kind, url)
            await reader.route(asset)
            self.assertEqual(asset.fulfill.await_args.kwargs["body"], b"body")
            self.assertEqual(self.fetch.call_args.args, (url,))
            options = self.fetch.call_args.kwargs
            self.assertEqual(set(options), {"max_bytes", "origin", "allowed"})
            self.assertIn(mime, options["allowed"])
            self.assertEqual(options["origin"], "supplier.example")
            self.assertLessEqual(options["max_bytes"], 2_000_000)

    async def test_duplicates_and_resource_limits(self):
        with patch.object(bw, "_MAX_RESOURCES", 2):
            reader = bw.BrowserReader(HTML)
            self.fetch.side_effect = lambda url, **kw: Page(url, "ok", "text/plain")
            for path in ("/a", "/a#same", "/b", "/c"):
                await reader.route(route("fetch", SITE + path))
            self.assertEqual([c.args[0] for c in self.fetch.call_args_list], [SITE + "/a", SITE + "/b"])
        with patch.object(bw, "_RESOURCE_BYTES", 3):
            reader = bw.BrowserReader(HTML)
            await reader.route(route("fetch", SITE + "/first"))
            oversized = route("fetch", SITE + "/oversized")
            await reader.route(oversized)
            oversized.abort.assert_awaited_once()
            oversized.fulfill.assert_not_called()
            self.assertEqual(self.fetch.call_args.kwargs["max_bytes"], 1)

    async def test_concurrent_assets_share_a_byte_limit_and_stop_discards_waiting_requests(self):
        reader = bw.BrowserReader(HTML)
        reader.remaining = 4_000_011
        reservations = []
        occupied = asyncio.Event()
        release = asyncio.Event()

        async def hold(fetch, url, *, max_bytes, **kw):
            reservations.append(max_bytes)
            if len(reservations) == 3:
                occupied.set()
            await release.wait()
            return Page(url, "ok", "text/plain")

        with patch.object(bw.asyncio, "to_thread", side_effect=hold):
            batch = asyncio.gather(*(reader.resource("GET", "fetch", f"{SITE}/{i}") for i in range(4)))
            try:
                await asyncio.wait_for(occupied.wait(), 1)
                self.assertEqual(reservations, [2_000_000, 2_000_000, 11])
                self.assertEqual(reader.remaining, 0)
            finally:
                reader.stopped = True
                release.set()
                results = await batch
        self.assertIsNone(results[-1])
        self.assertEqual(len(reservations), 3)
        self.assertEqual(reader.remaining, 4_000_011 - 6)

    async def test_failed_attempts_spend_slots_without_reopening_pages(self):
        detail = SITE + "/terms"
        self.fetch.side_effect = [HTML, WebError("missing"), Page(detail, "Terms", "text/html")]

        async def read(pw, document, job, inspect):
            # Links arrive in rank order, including duplicates of the initial page.
            more = [START + "#again", "https://elsewhere.example/", SITE + "/broken",
                    SITE + "/broken", detail, SITE + "/beyond-budget"]
            return WebSource(url=document.url, title="Offer", text=document.text, browser=job.browser), more

        with patch.object(bw, "async_playwright"), patch.object(bw, "_read", side_effect=read) as renderer:
            result = await bw.browse(TRAVERSE, 3)
        self.assertEqual(result.attempts, 3)
        self.assertEqual([s.url for s in result.sources], [START, detail])
        self.assertEqual([c.args[0] for c in self.fetch.call_args_list], [START, SITE + "/broken", detail])
        self.assertTrue(all(c.kwargs["origin"] == "supplier.example" for c in self.fetch.call_args_list))
        self.assertEqual([c.args[-1] for c in renderer.await_args_list], [True, False])

    async def test_redirect_back_to_visited_page_is_spent_but_not_cited_again(self):
        self.fetch.return_value = HTML
        source = WebSource(url=START, title="Offers", text="Offers", browser="navigate")
        with patch.object(bw, "async_playwright"), \
                patch.object(bw, "_read", return_value=(source, [SITE + "/alias"])) as renderer:
            result = await bw.browse(TRAVERSE, 3)
        renderer.assert_awaited_once()
        self.assertEqual((result.attempts, result.sources), (2, [source]))

    async def test_rejects_unapproved_budgets_before_launch(self):
        with patch.object(bw, "async_playwright") as launch:
            for job, limit in [(WebRequest(kind="page", value=START), 1), (RENDER, 2),
                               (TRAVERSE, 4), (TRAVERSE, 0)]:
                with self.assertRaises(WebError):
                    await bw.browse(job, limit)
            launch.assert_not_called()
        self.fetch.assert_not_called()


def response(headers, body=b"", status=200):
    wire = Mock()
    wire.makefile.return_value = io.BytesIO(f"HTTP/1.1 {status} Status\r\n{headers}\r\n\r\n".encode() + body)
    parsed = HTTPResponse(wire)
    parsed.begin()
    return parsed


class BrowserFetchTests(unittest.TestCase):
    def test_asset_redirects_remain_same_origin_at_every_hop(self):
        for target in ("https://cdn.example/asset", "//127.0.0.1/a", "http://supplier.example/a"):
            with self.subTest(target=target), patch("assistant.web_fetch._PinnedHTTPS") as connection:
                connection.return_value.getresponse.side_effect = [
                    response("Location: /asset", status=302), response("Location: " + target, status=301)]
                with self.assertRaises(WebError):
                    fetch(START, origin="supplier.example", allowed={"text/javascript"})
                self.assertEqual(connection.call_count, 2)

    def test_asset_mime_and_size_checked_after_same_origin_redirect(self):
        for mime, data in [("text/html", b"no"), ("text/javascript", b"excess")]:
            with self.subTest(mime=mime), patch("assistant.web_fetch._PinnedHTTPS") as connection:
                connection.return_value.getresponse.side_effect = [
                    response("Location: /asset", status=302), response("Content-Type: " + mime, data)]
                with self.assertRaises(WebError):
                    fetch(START, origin="supplier.example", max_bytes=4, allowed={"text/javascript"})


class OfflineChromiumTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            bw._shell()
        except WebError:
            self.skipTest("Run Setup.command to install Fold's Playwright shell.")
        self.fetch = self.enterContext(patch.object(bw, "fetch"))

    async def test_rendered_evidence_uses_only_allowed_assets(self):
        # A real offline Chromium process executes the fixture. The Python
        # reader is replaced with an in-memory site, including every asset.
        assets = {
            START: ("text/html", """<title>Supplier terms</title>
                <link rel="stylesheet" href="/style.css">
                <main><p id="quote">Loading...</p><div class="hidden">Private text</div></main>
                <script src="/quote.js"></script>"""),
            SITE + "/style.css": ("text/css", ".hidden { display: none }"),
            SITE + "/quote.js": ("text/javascript", """
                const popup = window.open('/popup');
                fetch('/order', {method: 'POST'}).catch(() => {});
                fetch('https://elsewhere.example/').catch(() => {});
                fetch('/terms').then(r => r.json()).then(data => {
                    document.querySelector('#quote').textContent =
                        popup ? 'Unexpected popup' : 'Warranty duration is ' + data.months + ' months.';
                });"""),
            SITE + "/terms": ("application/json", '{"months": 24}'),
        }

        def fixture(url, **options):
            mime, data = assets[url]
            return Page(url, data, mime)

        self.fetch.side_effect = fixture
        result = await bw.browse(RENDER, 1)
        source, = result.sources
        self.assertEqual((source.browser, source.title, source.url), ("render", "Supplier terms", START))
        self.assertEqual(source.text, "Warranty duration is 24 months.")
        self.assertCountEqual([c.args[0] for c in self.fetch.call_args_list], assets)

    async def test_unresolved_javascript_shell_cannot_be_cited(self):
        self.fetch.return_value = Page(START, "<main>Loading...</main>", "text/html")
        with self.assertRaisesRegex(WebError, "readable text"):
            await bw.browse(RENDER, 1)
        self.fetch.assert_called_once()

    async def test_actual_agent_browser_snapshot_can_guide_two_hops_offline(self):
        try:
            require_cli()
        except WebError:
            self.skipTest("Run npm ci in web to install Agent Browser.")
        pages = {
            START: """<main>Current offers</main><script>
                document.querySelector('main').innerHTML += '<a href="/terms">Warranty</a>'
                    + '<a href="https://elsewhere.example/">Warranty</a>'
                    + '<a href="/purchase">Buy warranty</a>';
                </script>""",
            SITE + "/terms": '<a href="/policy">Warranty policy</a>',
            SITE + "/policy": '<main>Warranty duration is 24 months.</main>',
        }
        self.fetch.side_effect = lambda url, **kw: Page(url, pages[url], "text/html")
        result = await bw.browse(TRAVERSE, 3)
        self.assertEqual([item.url for item in result.sources], list(pages))
        self.assertEqual([call.args[0] for call in self.fetch.call_args_list], list(pages))
        self.assertEqual(result.sources[-1].text, "Warranty duration is 24 months.")
