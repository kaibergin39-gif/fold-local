"""Public GitHub metadata tests. All remote data and transports are synthetic."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx2
from fastapi import FastAPI

from assistant import github_brief, github_worker


QUERY = {"repository": "Example/move-board", "end": "2025-03-03", "days": 7}
REVIEW = {"tab": "a" * 32, "query": QUERY}
BASE = {
    "repository_url": "https://api.github.com/repos/example/move-board",
    "number": 45, "state": "open", "title": "Handle\nlate deliveries",
    "body": "Discarded response body", "user": {"login": "ignored-user"},
    "html_url": "https://unrelated.invalid/anything",
    "created_at": "2025-02-25T00:00:00Z",
}
PULL = {**BASE, "number": 88, "state": "closed", "pull_request": {"merged_at": "2025-03-03T23:59:59Z"}}


def results(*items):
    return {"total_count": len(items), "incomplete_results": False, "items": list(items)}


def sample_read():
    query = github_worker.Query.model_validate_json(json.dumps(QUERY))
    with patch.object(github_worker, "_get", side_effect=[results(PULL), results(BASE)]) as get:
        actual = github_worker.read(query)
    return actual, get


class WorkerTests(unittest.TestCase):
    def test_only_bounded_public_searches_and_whitelisted_metadata(self):
        actual, get = sample_read()
        self.assertEqual(len(get.call_args_list), 2)
        for call, kind in zip(get.call_args_list, ("is:pr is:merged merged", "is:issue is:open created")):
            path = urlsplit(call.args[0])
            self.assertEqual(path.path, "/search/issues")
            self.assertEqual(parse_qs(path.query), {
                "q": [f"repo:Example/move-board {kind}:2025-02-25..2025-03-03"],
                "per_page": ["10"], "sort": ["updated"], "order": ["desc"],
            })
        self.assertEqual(actual.merged.items[0].action, "merged")
        self.assertEqual(actual.issues.items[0].title, "Handle late deliveries")
        self.assertFalse(actual.issues.partial)
        self.assertFalse(actual.merged.partial)
        for value in ("Discarded", "ignored-user", "unrelated.invalid"):
            self.assertNotIn(value, actual.model_dump_json())

    def test_filters_wrong_repository_scope_date_and_kind_and_marks_incomplete(self):
        job = github_worker.Query.model_validate_json(json.dumps(QUERY))
        payload = results(BASE, BASE, PULL, {**BASE, "repository_url": "https://api.github.com/repos/other/repo"},
                          {**BASE, "created_at": "2025-02-24T23:59:59Z"}, {**BASE, "number": True})
        section = github_worker._section(payload, job, False)
        self.assertTrue(section.partial)
        self.assertEqual(len(section.items), 1)
        self.assertEqual(section.items[0].number, 45)
        missing = {**PULL, "pull_request": {"merged_at": None}}
        self.assertFalse(github_worker._section(results(missing), job, True).items)
        incomplete = {**results(), "incomplete_results": True}
        self.assertTrue(github_worker._section(incomplete, job, False).partial)

    def test_no_redirect_following_or_credentials(self):
        with patch.object(github_worker, "_PinnedHTTPS") as connection:
            client = connection.return_value
            client.getresponse.return_value.__enter__.return_value.status = 302
            with self.assertRaises(ValueError):
                github_worker._get("/search/issues?q=example")
        self.assertEqual(connection.call_args.args, ("api.github.com", 443))
        client.request.assert_called_once()
        self.assertEqual(client.request.call_args.args, ("GET", "/search/issues?q=example"))
        headers = client.request.call_args.kwargs["headers"]
        self.assertEqual(set(headers), {"Accept", "Connection", "User-Agent", "X-GitHub-Api-Version"})


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(github_brief.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), trust_env=False,
            base_url="http://127.0.0.1/api/connectors/github/",
        ))

    async def test_exact_urls_and_single_use_authorization(self):
        with patch.object(github_brief, "run_reader", return_value=sample_read()[0]) as worker:
            review = await self.client.post("review", json=REVIEW)
            self.assertEqual(review.status_code, 200, review.text)
            approval = review.json()
            self.assertEqual(approval["start"], "2025-02-25")
            self.assertEqual(len(approval["urls"]), 2)
            self.assertTrue(all(u.startswith("https://api.github.com/search/issues?") for u in approval["urls"]))
            worker.assert_not_called()
            data = {**REVIEW, "ticket": approval["ticket"]}
            self.assertEqual((await self.client.post("run", json=data)).status_code, 200)
            self.assertEqual((await self.client.post("run", json=data)).status_code, 403)
            worker.assert_awaited_once()
            self.assertEqual(approval["urls"], ["https://api.github.com"+p for p in worker.call_args.args[1].paths()])

    async def test_malformed_and_changed_requests_never_leave_the_process(self):
        with patch.object(github_brief, "run_reader") as worker:
            for values in ({"repository": "owner/private repo:other/x"}, {"repository": "https://user/name"},
                           {"repository": "owner/.."}, {"repository": "other/name#tag"}, {"days": 32},
                           {"token": "private text"}, {"days": False}, {"end": "2025-02-31"}):
                result = await self.client.post("review", json={**REVIEW, "query": {**QUERY, **values}})
                self.assertEqual(result.status_code, 422)
                self.assertNotIn("private text", result.text)
            for changed in ({"tab": "b"*32}, {"query": {**QUERY, "days": 6}},
                            {"query": {**QUERY, "repository": "other/repo"}}):
                reply = (await self.client.post("review", json=REVIEW)).json()
                data = {**REVIEW, **changed, "ticket": reply["ticket"]}
                self.assertEqual((await self.client.post("run", json=data)).status_code, 403)
            worker.assert_not_called()
