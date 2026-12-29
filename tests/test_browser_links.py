"""Agent Browser sees a temporary CDP endpoint and returns untrusted links."""

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from assistant.browser_links import _rank, links
from assistant.web_fetch import WebError

PAGE = "https://example.org/products"
ENDPOINT = "ws://127.0.0.1:47200/devtools/browser/e0188a10-2412-4015-8af1-f64edcb2e09a"


def snapshot(*pairs):
    refs, lines = {}, []
    for i, (name, url) in enumerate(pairs, 1):
        refs[f"e{i}"] = {"name": name, "role": "link"}
        lines.append(f"- link {json.dumps(name)} [ref=e{i}, url={url}]")
    return {"origin": PAGE, "snapshot": "\n".join(lines), "refs": refs}


class LinkTests(unittest.TestCase):
    def test_comparison_covers_distinct_topics_before_other_references(self):
        data = snapshot(("All new documents", PAGE + "/news"),
                        ("Language reference", PAGE + "/reference/index.html"),
                        ("Library reference", PAGE + "/library/index.html"),
                        ("Tutorial", PAGE + "/tutorial/index.html"))
        self.assertEqual(_rank(data, PAGE, "Compare the tutorial and standard library reference. Cite both documents.")[:2],
                         [PAGE + "/library/index.html", PAGE + "/tutorial/index.html"])

    def test_prefers_link_name_over_path_and_deduplicates_fragments(self):
        data = snapshot(
            ("Details", PAGE + "/pricing"), ("Pricing", PAGE + "/fees#one"),
            ("Pricing", PAGE + "/fees#two"), ('Pricing "plans"', PAGE + "/plans"),
            ("Support", PAGE + "/help"),
        )
        data["snapshot"] += ' hint="id:help"'
        self.assertEqual(_rank(data, PAGE, "Compare prices and plans"),
                         [PAGE + "/plans", PAGE + "/fees", PAGE + "/pricing"])
        self.assertEqual(_rank(data, PAGE, "Support"), [PAGE + "/help"])
        self.assertEqual(_rank(data, PAGE, "What products are available?"), [])

    def test_rejects_external_actions_and_non_link_refs(self):
        targets = (
            PAGE + "#pricing", "https://other.example.org/pricing", "https://example.org.bad.org/",
            "https://user@example.org/", "https://example.org:8080/", "http://example.org/",
            "http://localhost/", "https://127.0.0.1/", "javascript:alert()", "file:///tmp/pricing",
            PAGE + "/cart", PAGE + "/login", PAGE + "/%64elete", PAGE + "?action=logout",
            PAGE + "/brochure.pdf?x=3", PAGE + "/foo",
        )
        data = snapshot(*[("Pricing", target) for target in targets], ("Buy pricing", PAGE + "/x"))
        data["refs"][f"e{len(targets)}"]["role"] = "button"
        data["snapshot"] += f'\n- link "Pricing" [ref=e777, url={PAGE}/missing]'
        self.assertEqual(_rank(data, PAGE, "pricing"), [])

    def test_never_follows_lookalike_reference_in_name_or_a_different_tab(self):
        data = snapshot((f'Pricing" [ref=e1, url={PAGE}/fake]', PAGE + "/real"))
        self.assertEqual(_rank(data, PAGE, "pricing"), [PAGE + "/real"])
        with self.assertRaises(WebError):
            _rank(data, PAGE + "/new", "pricing")


class CLITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("assistant.browser_links._CLI", Path(__file__)))
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec"))

    @staticmethod
    def child(data):
        body = json.dumps({"success": True, "data": data}).encode()
        return Mock(returncode=0, wait=AsyncMock(return_value=0),
                    stdout=Mock(readline=AsyncMock(return_value=body)))

    async def test_only_local_address_and_fixed_operations_reach_ephemeral_cli(self):
        self.spawn.side_effect = [
            self.child({"disabled": True}), self.child(snapshot(("Pricing", PAGE + "/cost"))),
            self.child({"closed": True}),
        ]
        with patch.dict("os.environ", {"PRIVATE_KEY": "private value"}):
            self.assertEqual(await links(ENDPOINT, PAGE, "price comparison"), [PAGE + "/cost"])
        disable, inspect, close = self.spawn.call_args_list
        self.assertEqual(disable.args[-2:], ("stream", "disable"))
        self.assertEqual(inspect.args[-5:], ("--cdp", ENDPOINT, "snapshot", "-i", "--urls"))
        self.assertEqual(close.args[-1], "close")
        for call in self.spawn.call_args_list:
            for secret in ("private value", PAGE, "price comparison"):
                self.assertNotIn(secret, str(call))
            env = call.kwargs["env"]
            self.assertEqual(env["HOME"], env["AGENT_BROWSER_SOCKET_DIR"])
            self.assertEqual(env["HOME"], call.kwargs["cwd"])
            self.assertFalse(Path(env["HOME"]).exists())
            self.assertEqual(env["AGENT_BROWSER_NO_VERSION_CHECK"], "1")

    async def test_never_attaches_to_an_external_browser(self):
        for bad in (ENDPOINT.replace("127.0.0.1", "example.org"), ENDPOINT + "?extra", "9222", "auto"):
            with self.assertRaises(WebError):
                await links(bad, PAGE, "pricing")
        self.spawn.assert_not_called()

    async def test_close_on_errors_and_cancellation(self):
        for failure in (ValueError("private response"), asyncio.CancelledError()):
            child = self.child({})
            child.returncode = None
            child.stdout.readline.side_effect = failure
            child.communicate = AsyncMock()
            self.spawn.side_effect = [self.child({"disabled": True}), child, self.child({"closed": True})]
            with self.assertRaises(WebError if isinstance(failure, ValueError) else asyncio.CancelledError) as error:
                await links(ENDPOINT, PAGE, "pricing")
            self.assertNotIn("private response", str(error.exception))
            child.kill.assert_called_once()
            child.communicate.assert_awaited_once()
            self.assertEqual(self.spawn.call_args.args[-1], "close")
