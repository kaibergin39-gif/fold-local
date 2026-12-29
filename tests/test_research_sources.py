"""Exercise the research boundary with a fake worker, never the network."""

import asyncio
import unittest
from unittest.mock import call, patch

from pydantic import ValidationError

from assistant import research_sources as rs
from assistant.web_fetch import NoPageText, RateLimited, WebError
from assistant.web_lookup import WebRequest, WebSource


JOB = dict(topic=" Node.js v1.2 ", searches=2, pages=2, approved=True)


def hit(path, text="Snippet"):
    return WebSource(title="A result", url="https://example.org/" + path, text=text)


def budget(**changes):
    return rs.ResearchSources(rs.ResearchRequest(**{**JOB, **changes}))


class RequestTests(unittest.TestCase):
    def test_strict_limits_frozen_and_explicit_approval(self):
        self.assertEqual(budget().job.topic, "Node.js v1.2")
        for topic, searches, pages in [("ABC", 1, 0), ("A" * 400, 4, 8)]:
            job = budget(topic=topic, searches=searches, pages=pages).job
            with self.assertRaises(ValidationError):
                job.pages = 3
        with self.assertRaises(ValidationError):
            rs.ResearchRequest(topic="A topic", searches=1, pages=0)
        for key, value in [
            ("approved", False), ("approved", 1), ("approved", "true"), ("extra", True),
            ("searches", 0), ("searches", 5), ("searches", True), ("searches", "2"),
            ("pages", -1), ("pages", 9), ("pages", 1.0), ("topic", " ab "), ("topic", "a" * 401),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                budget(**{key: value})

    def test_public_terms_only(self):
        for value in (None, 42, "  ", "Topic\n", "\tNext", "A\x00B", "A\u202eB", "read HtTpS://example.org",
                      "See www.example.org", "//example.org", "file:///tmp", "ftp://example.org"):
            self.assertFalse(rs.valid_query(value))
            with self.assertRaises(ValidationError):
                budget(topic=value)
        self.assertTrue(rs.valid_query(" Node.js v1.2 "))
        self.assertTrue(rs.valid_query("A" * 300))
        self.assertFalse(rs.valid_query("A" * 301))


class ResearchSourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.worker = self.enterContext(patch.object(rs, "run_lookup", return_value=[hit("a"), hit("b")]))
        self.enterContext(patch.object(rs, "_next_search", 0))
        self.clock = self.enterContext(patch.object(rs, "monotonic", side_effect=iter(range(10, 100, 2))))

    async def test_only_requested_results_can_be_read_once(self):
        sources = budget()
        with self.assertRaises(WebError):
            await sources.read(1)
        for value in ["", "http://example.org", "too\nmany", "A" * 301]:
            with self.assertRaises(WebError):
                await sources.search(value)
        self.assertEqual((sources.queries, sources.unread()), ([], []))
        self.worker.assert_not_awaited()
        self.assertIsNone(await sources.search("  Node.js   reports  "))
        with self.assertRaises(WebError):
            await sources.search("NODE.JS reports")
        self.assertEqual((sources.queries, sources.searches_used), (["Node.js reports"], 1))
        for index in (0, -1, 3, 1.0, True, "1", "https://example.org/a"):
            with self.assertRaises(WebError):
                await sources.read(index)
        self.assertEqual(sources.unread(), [1, 2])
        self.assertEqual(sources.pages_used, 0)
        self.worker.return_value = [hit("b", "Page")]
        self.assertIsNone(await sources.read(2))
        with self.assertRaises(WebError):
            await sources.read(2)
        self.assertEqual(sources.unread(), [1])
        self.assertEqual(self.worker.await_args_list, [
            call(WebRequest(kind="search", value="Node.js reports")),
            call(WebRequest(kind="page", value="https://example.org/b")),
        ])

    async def test_zero_page_budget(self):
        sources = budget(pages=0)
        await sources.search("query")
        with self.assertRaises(WebError):
            await sources.read(1)
        self.assertEqual((sources.pages_used, self.worker.await_count), (0, 1))

    async def test_render_requires_a_failed_text_read_and_new_budget(self):
        rendered = hit("a", "Dates and fares").model_copy(update={"browser": "render"})
        with patch.object(rs, "run_browser", return_value=([rendered], 1)) as browser:
            for mode in ("static", "render"):
                store = budget(browser=mode)
                await store.search("ferries")
                with self.assertRaises(WebError):
                    await store.browse(1)
                with patch.object(rs, "run_lookup", side_effect=NoPageText("sensitive exception")):
                    errors = await store.read_pages([1])
                    self.assertNotIn("sensitive", str(errors))
                with self.assertRaises(WebError):
                    await store.browse(1, extra_pages=1)
                if mode == "render":
                    await store.browse(1)
                    self.assertEqual(store.pages_used, 2)
                    self.assertEqual(store.sources[0].text, rendered.text)
                with self.assertRaises(WebError):
                    await store.browse(1)
            browser.assert_awaited_once_with(WebRequest(kind="page", value=rendered.url, browser="render"),
                                             extra_pages=0)

    async def test_navigation_keeps_citations_stable_and_releases_only_unused_slots(self):
        store = budget(browser="navigate", pages=5)
        await store.search("ferries")
        rendered = [hit(path, "Full " + path).model_copy(update={"browser": "navigate"})
                    for path in ("a", "b", "c")]
        with patch.object(rs, "run_browser", return_value=(rendered, 3)) as browser:
            for index, extra in [(1, True), (2, 3), (3, 0), (False, 1), (-1, 2)]:
                with self.assertRaises(WebError):
                    await store.browse(index, extra_pages=extra)
            await store.browse(1, extra_pages=2)
            self.assertEqual(store.unread(), [])
            self.assertEqual(store.origins, [1, 1, 1])
            self.assertEqual([s.url for s in store.evidence([2, 1])], [s.url for s in rendered])
            with self.assertRaises(WebError):
                await store.browse(2)
            self.worker.return_value = [hit("c"), hit("d")]
            await store.search("another")
            self.assertEqual(store.unread(), [4])
            self.assertEqual(store.origins, [1, 1, 1, 2])
            browser.return_value = ([hit("d").model_copy(update={"browser": "navigate"})], 1)
            with self.assertRaises(WebError):
                await store.browse(4, extra_pages=2)
            await store.browse(4, extra_pages=1)
            self.assertEqual(store.pages_used, 4)

    async def test_browser_failure_keeps_the_full_reservation_without_leaking_details(self):
        for result in (([hit("a")], 0), ([hit("a")], 3), ([hit("a"), hit("b")], 1),
                       ([WebSource(title="Offsite", url="https://elsewhere.org/", text="other")], 1),
                       WebError("private failure")):
            store = budget(browser="navigate")
            await store.search("ferries")
            with patch.object(rs, "run_browser", side_effect=[result]), self.assertRaises(WebError) as error:
                await store.browse(1, extra_pages=1)
            self.assertNotIn("private", str(error.exception))
            self.assertEqual(store.pages_used, 2)
            self.assertFalse(any(s.read for s in store.sources))

    async def test_browser_cancellation_and_concurrent_reads_cannot_reopen_the_budget(self):
        store = budget(browser="navigate")
        await store.search("ferries")
        started = asyncio.Event()

        async def hold(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()

        with patch.object(rs, "run_browser", side_effect=hold) as browser:
            pending = asyncio.create_task(store.browse(1, extra_pages=1))
            await asyncio.wait_for(started.wait(), 1)
            with self.assertRaises(WebError):
                await store.browse(2)
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            self.assertEqual(store.pages_used, 2)
            with self.assertRaises(WebError):
                await store.browse(2)
            browser.assert_awaited_once()

    async def test_paired_reads_reserve_both_slots_and_keep_redirect_order(self):
        sources = budget()
        await sources.search("query")
        second = asyncio.Event()

        async def read(request):
            self.assertEqual(sources.pages_used, 2)
            if request.value.endswith("/a"):
                await second.wait()
                return [hit("b", "First requested, last returned")]
            second.set()
            return [hit("b", "Canonical page")]

        self.worker.side_effect = read
        errors = await asyncio.wait_for(sources.read_pages([1, 2]), 1)
        self.assertEqual(errors, [])
        self.assertEqual([e.text for e in sources.evidence([1, 2])], ["Canonical page"])
        self.assertEqual(sources.unread(), [])

    async def test_failed_or_invalid_pair_does_not_spend_extra_attempts(self):
        sources = budget(pages=1)
        await sources.search("query")
        for pair in ([1, 1], [1, 99], [1, 2], [1, True], []):
            with self.assertRaises(WebError):
                await sources.read_pages(pair)
        self.assertEqual((sources.pages_used, self.worker.await_count), (0, 1))
        sources = budget()
        await sources.search("query")
        self.worker.side_effect = [OSError("internal failure"), [hit("b", "Page B")]]
        errors = await sources.read_pages([1, 2])
        self.assertEqual(len(errors), 1)
        self.assertNotIn("internal failure", str(errors[0]))
        self.assertEqual([s.read for s in sources.sources], [False, True])
        self.assertEqual(sources.pages_used, 2)

    async def test_cancelling_a_pair_stops_both_workers_without_refund(self):
        sources = budget()
        await sources.search("query")
        both_started = asyncio.Event()
        active = set()

        async def read(request):
            active.add(request.value)
            try:
                if len(active) == 2:
                    both_started.set()
                await asyncio.Event().wait()
            finally:
                active.discard(request.value)

        self.worker.side_effect = read
        pair = asyncio.create_task(sources.read_pages([1, 2]))
        await asyncio.wait_for(both_started.wait(), 1)
        pair.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pair
        self.assertEqual(active, set())
        self.assertEqual((sources.pages_used, sources.unread()), (2, []))

    async def test_navigation_only_page_keeps_its_original_snippet(self):
        source = hit("video", "Ferry service changes for commuters. " * 4)
        self.worker.side_effect = [[source], [hit("video", "More videos About")]]
        session = budget(pages=1)
        await session.search("ferries")
        with self.assertRaisesRegex(WebError, "Kept the search excerpt"):
            await session.read(1)
        self.assertEqual(session.pages_used, 1)
        self.assertFalse(session.sources[0].read)
        self.assertEqual(session.sources[0].text, source.text)
        self.assertEqual(session.unread(), [])

    async def test_metadata_only_page_is_not_treated_as_an_article(self):
        description = "Page description (metadata only)\n\n" + "Upcoming events. " * 20
        self.worker.side_effect = [[hit("event", "Search preview")], [hit("event", description)]]
        session = budget(pages=1)
        await session.search("events")
        with self.assertRaisesRegex(WebError, "Kept the search excerpt"):
            await session.read(1)
        self.assertEqual(session.pages_used, 1)
        self.assertFalse(session.sources[0].read)
        self.assertEqual(session.sources[0].text, "Search preview")

    async def test_canonical_urls_redirects_and_stable_citations(self):
        self.worker.side_effect = [
            [hit("a"), hit("a#part"), hit("b"), hit("c")],
            [hit("final#first", "Full A")],
            [hit("c#second", "Full C")],
            [hit("a"), hit("final"), hit("b"), hit("c"), hit("d")],
        ]
        sources = budget()
        await sources.search("first")
        self.assertEqual(sources.unread(), [1, 2, 3])
        await sources.read(1)
        await sources.read(2)
        await sources.search("second")
        self.assertEqual([(s.url.rsplit("/", 1)[-1], s.text, s.read) for s in sources.sources], [
            ("final", "Full A", True), ("b", "Snippet", False), ("c", "Full C", True), ("d", "Snippet", False),
        ])
        self.assertEqual(sources.unread(), [4])
        self.assertEqual((sources.searches_used, sources.pages_used), (2, 2))
        self.assertEqual(self.worker.await_count, 4)

    async def test_failed_calls_consume_budget_and_hide_details(self):
        self.worker.side_effect = [OSError("secret"), [hit("a"), hit("b")], WebError("secret")]
        sources = budget(pages=1)
        with self.assertRaises(WebError) as failed:
            await sources.search("secret")
        self.assertNotIn("secret", str(failed.exception))
        await sources.search("second")
        with self.assertRaises(WebError) as failed:
            await sources.read(1)
        self.assertNotIn("secret", str(failed.exception))
        with self.assertRaises(WebError):
            await sources.search("third")
        with self.assertRaises(WebError):
            await sources.read(2)
        self.assertEqual(sources.queries, ["secret", "second"])
        self.assertEqual((sources.searches_used, sources.pages_used), (2, 1))
        self.assertEqual(sources.unread(), [2])
        self.assertEqual(self.worker.await_count, 3)

    async def test_redirect_alias_and_mirror_do_not_become_independent_sources(self):
        text = "Tickets are available from the timetable office. " * 4
        self.worker.side_effect = [[hit("alias"), hit("canonical"), hit("mirror", text)],
                                   [hit("canonical", text)]]
        sources = budget()
        await sources.search("timetables")
        await sources.read(1)
        self.assertEqual(sources.evidence([1, 2, 3]), [sources.sources[1]])
        self.assertTrue(sources.sources[1].read)

    async def test_blank_worker_text_never_enters_the_report(self):
        self.worker.side_effect = [[hit("blank", "  "), hit("ok")], [hit("ok", "  ")]]
        sources = budget()
        await sources.search("timetables")
        self.assertEqual(len(sources.sources), 1)
        with self.assertRaises(WebError):
            await sources.read(1)
        self.assertFalse(sources.sources[0].read)

    async def test_limit_is_distinguishable_without_leaking_worker_message(self):
        self.worker.side_effect = RateLimited("secret details")
        sources = budget()
        with self.assertRaises(RateLimited) as caught:
            await sources.search("secret")
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(sources.searches_used, 1)
        self.worker.assert_awaited_once()

    async def test_concurrent_attempts_and_cancellation_do_not_reopen_budget(self):
        active = asyncio.Event()

        async def pending(_):
            active.set()
            await asyncio.Event().wait()

        sources = budget(pages=1)
        await sources.search("first")
        self.worker.side_effect = pending
        for method, first, second in [(sources.search, "second", "third"), (sources.read, 1, 2)]:
            active.clear()
            task = asyncio.create_task(method(first))
            await asyncio.wait_for(active.wait(), 1)
            for other in (first, second):
                with self.assertRaises(WebError):
                    await method(other)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            with self.assertRaises(WebError):
                await method(second)
        self.assertEqual((sources.searches_used, sources.pages_used), (2, 1))
        self.assertEqual(sources.unread(), [2])
        self.assertEqual(self.worker.await_count, 3)

    async def test_concurrent_jobs_share_search_interval(self):
        now = 10
        starts = []

        async def advance(delay):
            nonlocal now
            wake = now + delay
            await asyncio.sleep(0)
            now = max(now, wake)

        async def record(_):
            starts.append(now)
            return [hit("a")]

        self.worker.side_effect = record
        self.clock.side_effect = lambda: now
        sources = budget()
        with patch.object(rs, "sleep", advance):
            await asyncio.gather(sources.search("one"), sources.search("two"), budget().search("three"))
        self.assertEqual(starts, [10, 11, 12])

    async def test_cancelling_during_rate_limit_still_reserves_attempt(self):
        entered = asyncio.Event()

        async def wait(_):
            entered.set()
            await asyncio.Event().wait()

        sources = budget(searches=1)
        with patch.object(rs, "_next_search", 50), patch.object(rs, "sleep", wait):
            task = asyncio.create_task(sources.search("new"))
            await asyncio.wait_for(entered.wait(), 1)
            self.assertEqual((sources.searches_used, sources.queries), (1, ["new"]))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.worker.assert_not_awaited()
