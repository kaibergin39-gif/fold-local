"""Exercise the lookup adapter with synthetic provider responses only."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from assistant import web_worker
from assistant.web_fetch import Page, RateLimited, WebError
from assistant.web_lookup import WebRequest, WebSource


QUERY = "C++ & café"
SEARCH_URL = "https://api.mwmbl.org/api/v2/search/?q=C%2B%2B+%26+caf%C3%A9"
PAGE_URL = "https://example.org/brief?version=2"
PRIVATE = "private response marker"


def hit(url, title="Example", content="A short excerpt."):
    return {"url": url, "title": title, "content": content}


class WebWorkerTests(unittest.TestCase):
    def setUp(self):
        self.fetch = self.enterContext(patch.object(web_worker, "fetch"))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected connection")))
        self.search = WebRequest(kind="search", value=QUERY)
        self.page = WebRequest(kind="page", value=PAGE_URL)

    def assert_only_request(self, url):
        self.fetch.assert_called_once()
        self.assertEqual(self.fetch.call_args.args, (url,))

    def test_search_encodes_one_query_and_never_opens_result_urls(self):
        response = {
            "query": PRIVATE,
            "images": [{"url": "https://example.org/image.png"}],
            "results": [hit("https://example.org/guide", "A guide", "Read the guide.")],
        }
        self.fetch.return_value = Page(SEARCH_URL, json.dumps(response), "application/json")
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            sources = web_worker.lookup(self.search)
        self.assert_only_request(SEARCH_URL)
        self.assertEqual(self.fetch.call_args.kwargs, {"max_bytes": 500_000})
        self.assertEqual(sources, [
            WebSource(title="A guide", url="https://example.org/guide", text="Read the guide."),
        ])
        self.assertEqual(logs.getvalue(), "")

    def test_search_filters_unsafe_urls_before_deduplicating_and_limiting(self):
        results = [hit(url) for url in [
            "http://example.org/", "file:///tmp/notes", "javascript:void(0)", "/relative",
            "https://localhost/", "https://127.0.0.1/", "https://[::1]/", "https://192.168.1.1/",
            "https://printer.local/", "https://user:pass@example.org/", "https://example.org:8080/",
        ]]
        results.extend([
            hit("https://EXAMPLE.org:443/one#top", "First", "First excerpt."),
            hit("https://example.org/one#section", "Duplicate", "Duplicate excerpt."),
            *(hit(f"https://example.org/{i}", f"Page {i}", f"Excerpt {i}.") for i in range(2, 8)),
        ])
        self.fetch.return_value = Page(SEARCH_URL, json.dumps({"results": results}), "application/json")
        self.assertEqual(web_worker.lookup(self.search), [
            WebSource(title="First", url="https://example.org/one", text="First excerpt."),
            *(WebSource(title=f"Page {i}", url=f"https://example.org/{i}", text=f"Excerpt {i}.")
              for i in range(2, 6)),
        ])
        self.assert_only_request(SEARCH_URL)

    def test_search_bounds_and_cleans_untrusted_metadata(self):
        hits = [
            hit("https://example.org/a", "", "  One\u202e\n two  "),
            hit("https://example.org/b", "t" * 250, "x" * 1000),
        ]
        self.fetch.return_value = Page(SEARCH_URL, json.dumps({"results": hits}), "application/json")
        first, second = web_worker.lookup(self.search)
        self.assertEqual((first.title, first.text), ("example.org", "One two"))
        self.assertEqual((len(second.title), len(second.text)), (200, 500))
        self.assert_only_request(SEARCH_URL)

    def test_selects_relevant_results_from_more_than_one_site(self):
        hits = [hit(f"https://news.example/{i}", "Ferry service", "Rates") for i in range(7)]
        hits.extend([hit("https://city.example/ferry", "Ferry service", "City rates"),
                     hit("https://other.example/", "Football", "Local sports")])
        self.fetch.return_value = Page(SEARCH_URL, json.dumps({"results": hits}), "application/json")
        query = WebRequest(kind="search", value="Ferry service")
        sources = web_worker.lookup(query)
        self.assertEqual(len(sources), 5)
        self.assertEqual(sources[1].url, "https://city.example/ferry")
        self.assertFalse(any("Football" in s.title for s in sources))
        self.assert_only_request(web_worker.SEARCH_URL + "?q=Ferry+service")

    def test_invalid_or_empty_search_responses_fail_privately(self):
        for body in [
            PRIVATE, "null", "[]", "{}", '{"results":null}', '{"results":[]}',
            json.dumps({"results": [None, PRIVATE, {}, hit("http://example.org/")]}),
            json.dumps({"results": [hit("https://example.org/", PRIVATE, "   ")]}),
        ]:
            with self.subTest(body=body):
                self.fetch.reset_mock()
                self.fetch.return_value = Page(SEARCH_URL, body, "application/json")
                with self.assertRaises(WebError) as error:
                    web_worker.lookup(self.search)
                self.assert_only_request(SEARCH_URL)
                self.assertNotIn(PRIVATE, str(error.exception))
                self.assertNotIn(QUERY, str(error.exception))

    def test_page_returns_final_url_without_scripts_or_subrequests(self):
        final = "https://example.com/public-report"
        html = f"""<title>Quarterly report</title><main>
            <script src="https://example.org/script.js">{PRIVATE}</script>
            <img src="https://example.org/banner.png"><p>Revenue grew <b>10%</b>.</p>
            </main>"""
        self.fetch.return_value = Page(final, html, "text/html")
        self.assertEqual(web_worker.lookup(self.page), [
            WebSource(title="Quarterly report", url=final, text="Revenue grew 10%."),
        ])
        self.assert_only_request(PAGE_URL)

    def test_blank_pages_raise_safe_errors(self):
        for text, mime in [
            (" \t\n", "text/plain"),
            (f"<title>{PRIVATE}</title><script>hidden</script>", "text/html"),
        ]:
            with self.subTest(mime=mime):
                self.fetch.reset_mock()
                self.fetch.return_value = Page(PAGE_URL, text, mime)
                with self.assertRaises(WebError) as error:
                    web_worker.lookup(self.page)
                self.assert_only_request(PAGE_URL)
                self.assertNotIn(PRIVATE, str(error.exception))
                self.assertNotIn(PAGE_URL, str(error.exception))

    def test_fetch_errors_never_retry_or_fall_back_to_another_service(self):
        for job, url in [(self.search, SEARCH_URL), (self.page, PAGE_URL)]:
            for failure in (WebError("Unavailable."), RateLimited("Try later.")):
                with self.subTest(kind=job.kind, failure=type(failure).__name__):
                    self.fetch.reset_mock()
                    self.fetch.side_effect = failure
                    with self.assertRaises(WebError):
                        web_worker.lookup(job)
                    self.assert_only_request(url)
