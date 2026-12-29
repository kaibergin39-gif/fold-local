"""Use Agent Browser's interactive accessibility snapshot to choose public links.

The CLI can only inspect an existing disposable Chromium target. The browser
worker owns all navigation, destination checks, network access and budgeting.
"""

import asyncio
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from .passages import terms
from .web_fetch import WebError, validate_url

_CLI = (Path(__file__).resolve().parents[1] / "web/node_modules/@agent-browser"
        / "cli-darwin-arm64/bin/agent-browser")
_ENDPOINT = re.compile(r"ws://127\.0\.0\.1:([1-9]\d{0,4})/devtools/browser/"
                       r"[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}", re.ASCII | re.I)
_FAILED = "Agent Browser could not inspect the page. Try rendering it without following links."
_LINK = re.compile(r'- link ("(?:[^"\\]|\\.)*") \[ref=(e\d+), url=(https://\S+)\](?: hint=".*")?')
_ACTION = re.compile(
    r"(?<![a-z0-9])(?:log[\s_-]?(?:in|out)|sign[\s_-]?(?:in|out|up)|auth|register|account|"
    r"checkout|cart|basket|add|buy|purchase|pay|delete|remove|cancel|edit|save|update|submit|"
    r"confirm|accept|subscribe|unsubscribe|download|upload|share|vote|like|join|donate|"
    r"redirect|token|password|reset|revoke|transfer|send|destroy|oauth)(?![a-z0-9])", re.I)
_FILE = re.compile(r"\.(?:pdf|zip|gz|tar|dmg|pkg|exe|docx?|xlsx?|pptx?|jpe?g|png|mp[34])$", re.I)
_GENERIC = {"find", "look", "browse", "visit", "check", "information", "view", "link", "links",
            "open", "show", "search", "click", "compare", "pages", "about", "latest", "cite", "both",
            "relevant", "sources", "documents", "each", "read", "report", "only", "please"}


def _term(word: str) -> str:
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "is", "us")):
        word = word[:-1]
    return "pricing" if word in {"cost", "price", "pricing"} else word


def _words(text: str) -> set[str]:
    return {_term(w) for w in terms(text) - _GENERIC}


def _rank(data: dict, origin_url: str, focus: str) -> list[str]:
    """Only real link refs in the current document qualify. Preserve ties in DOM order."""
    origin = validate_url(origin_url)
    if validate_url(data.get("origin")) != origin:
        raise WebError(_FAILED)
    snapshot, refs = data.get("snapshot"), data.get("refs", {})
    if not isinstance(snapshot, str) or not isinstance(refs, dict):
        raise WebError(_FAILED)
    wanted = _words(focus)
    host = urlsplit(origin).netloc
    scores: dict[str, tuple[float, set[str]]] = {}
    for line in snapshot.split("\n"):
        if not (match := _LINK.fullmatch(line.strip())):
            continue
        quoted, key, href = match.groups()
        ref = refs.get(key)
        if not isinstance(ref, dict) or ref.get("role") != "link":
            continue
        try:
            name = json.loads(quoted)
            url = validate_url(href)
        except ValueError:
            continue
        target = urlsplit(url)
        if name != ref.get("name") or url == origin or target.netloc != host:
            continue
        path = unquote(target.path)
        if _FILE.search(path) or _ACTION.search(name + " " + path + " " + unquote(target.query)):
            continue
        # A shared site prefix like /python/docs/ should not turn every link into a match.
        slug = re.sub(r"/index\.html?$", "", path.rstrip("/")).rsplit("/", 1)[-1]
        label = _words(name)
        matches = wanted & label
        path_matches = wanted & _words(slug)
        score = 3 * len(matches) + len(path_matches) + len(matches) / max(1, len(label))
        if score:
            if url not in scores or score > scores[url][0]:
                scores[url] = score, matches | path_matches
    # A two-link allowance is more useful when it covers both halves of
    # a comparison than when both links repeat the same half.
    ranked, covered = [], set()
    while scores and len(ranked) < 10:
        best = max(scores, key=lambda u: scores[u][0] + 3 * len(scores[u][1] - covered))
        ranked.append(best)
        covered.update(scores.pop(best)[1])
    return ranked


async def _command(env: dict[str, str], *args: str) -> dict:
    child = await asyncio.create_subprocess_exec(
        str(_CLI), "--session", "fold", "--json", *args, cwd=env["HOME"], env=env,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=1_000_000,
    )
    try:
        async with asyncio.timeout(5):
            line = await child.stdout.readline()
            result = json.loads(line)
            if (await child.wait() or not isinstance(result, dict) or result.get("success") is not True
                    or not isinstance(result.get("data"), dict)):
                raise WebError(_FAILED)
            return result["data"]
    finally:
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
            await child.communicate()


def require_cli():
    if not _CLI.is_file():
        raise WebError("Agent Browser is missing. Run Setup.command and restart Fold.")


async def links(endpoint: str, origin_url: str, focus: str) -> list[str]:
    """Inspect one temporary tab. Only the local CDP address goes on the command line."""
    match = _ENDPOINT.fullmatch(endpoint)
    if not match or int(match[1]) > 65535:
        raise WebError(_FAILED)
    require_cli()
    try:
        with TemporaryDirectory(prefix="ab-") as home:
            # Separate HOME, socket directory and cwd prevent user or project config
            # discovery. Idle expiry also covers a worker killed before disconnect.
            env = {
                "HOME": home, "TMPDIR": home, "AGENT_BROWSER_SOCKET_DIR": home,
                "AGENT_BROWSER_IDLE_TIMEOUT_MS": "6000", "AGENT_BROWSER_DEFAULT_TIMEOUT": "4000",
                "AGENT_BROWSER_NO_VERSION_CHECK": "1", "AGENT_BROWSER_NO_WEBMCP": "1",
                "AGENT_BROWSER_RESTORE_SAVE": "never", "AGENT_BROWSER_AUTOSAVE_INTERVAL_MS": "0",
                "DO_NOT_TRACK": "1",
            }
            try:
                # Disable the daemon's preview listener before attaching to the page.
                status = await _command(env, "--cdp", endpoint, "stream", "disable")
                if status.get("disabled") is not True:
                    raise WebError(_FAILED)
                data = await _command(env, "--cdp", endpoint, "snapshot", "-i", "--urls")
                return _rank(data, origin_url, focus)
            finally:
                # This detaches the CLI from external CDP. Playwright owns Chromium.
                await _command(env, "close")
    except (OSError, ValueError, RecursionError):
        raise WebError(_FAILED) from None
