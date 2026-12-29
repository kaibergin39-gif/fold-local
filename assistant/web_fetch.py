"""Stateless HTTPS reads for Fold's disposable online worker."""

import http.client
import re
import socket
import ssl
import zlib
from contextlib import closing
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import certifi


class WebError(ValueError):
    """Only static, user-facing messages. Never include a URL or response."""


class RateLimited(WebError):
    """The provider returned HTTP 429."""


class NoPageText(WebError):
    """A successfully downloaded document had no extractable text."""


@dataclass(frozen=True)
class Page:
    url: str
    text: str
    mime: str


_INVALID = "Use a public HTTPS link without credentials or a custom port."
_BLOCKED = "Only public web addresses are allowed."
_MAX_URL = 8192
_MAX_REDIRECTS = 4
_DOWNLOAD_BYTES = 2_000_000
_HTML_BYTES = 6_000_000
_USER_AGENT = "FoldLocalReader/0.1 (personal on-device assistant; user-requested public page reads)"
_MIME = {"text/html", "text/plain", "application/xhtml+xml", "application/json"}
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LOCAL_SUFFIXES = {"localhost", "local", "internal", "lan", "home", "onion", "arpa", "invalid", "test"}
_V6_UNICAST = ip_network("2000::/3")
# Some IANA special-purpose networks have globally reachable exceptions.
_SPECIAL = tuple(map(ip_network, (
    "192.0.0.0/24", "192.31.196.0/24", "192.52.193.0/24", "192.88.99.0/24",
    "192.175.48.0/24", "2001::/23", "2002::/16", "2620:4f:8000::/48", "3fff::/20",
)))


def _public(ip: IPv4Address | IPv6Address) -> None:
    if not ip.is_global or ip.is_multicast or any(ip in block for block in _SPECIAL):
        raise WebError(_BLOCKED)
    # Also excludes mapped IPv4, scoped addresses and NAT64 translation prefixes.
    if isinstance(ip, IPv6Address) and (ip.scope_id or ip not in _V6_UNICAST):
        raise WebError(_BLOCKED)


def validate_url(url: str) -> str:
    """Canonicalize without resolving DNS. The worker validates answers at connect time."""
    if not isinstance(url, str) or len(url) > _MAX_URL or re.search(r"[\\\x00-\x20\x7f-\x9f]", url):
        raise WebError(_INVALID)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "https" or not host or "%" in host:
            raise WebError(_INVALID)
        authority = f"[{host}]" if ":" in host else host
        if parts.netloc.lower() not in (authority, authority + ":443"):
            raise WebError(_INVALID)
        host = host.removesuffix(".").encode("idna").decode("ascii").lower()
        try:
            ip = ip_address(host)
        except ValueError:
            labels = host.split(".")
            suffix = labels[-1]
            if (len(host) > 253 or len(labels) < 2 or not all(_LABEL.fullmatch(s) for s in labels)
                    or not (suffix.isalpha() or suffix.startswith("xn--")) or suffix in _LOCAL_SUFFIXES):
                raise WebError(_INVALID) from None
        else:
            _public(ip)
            host = f"[{ip}]" if ip.version == 6 else str(ip)
        safe = "/!$&'()*+,=:@;-%"
        result = urlunsplit(("https", host, quote(parts.path or "/", safe),
                             quote(parts.query, safe + "?"), ""))
        if len(result) > _MAX_URL:
            raise WebError(_INVALID)
        return result
    except WebError:
        raise
    except ValueError:
        raise WebError(_INVALID) from None


def _addresses(host: str) -> list[IPv4Address | IPv6Address]:
    try:
        addresses = [ip_address(host)]
    except ValueError:
        # A terminal dot prevents appending a local DNS search suffix.
        answers = socket.getaddrinfo(host + ".", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        addresses = list(dict.fromkeys(ip_address(answer[4][0]) for answer in answers))
    for ip in addresses:
        _public(ip)  # Reject mixed public/private responses before opening any socket.
    return addresses


class _PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Only the numeric address goes to connect(). Host and TLS verification
        # use the original name. No second lookup or proxy configuration.
        for ip in _addresses(self.host)[:4]:
            family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
            with socket.socket(family, socket.SOCK_STREAM) as raw:
                raw.settimeout(self.timeout)
                try:
                    raw.connect((str(ip), 443))
                except OSError:
                    continue
                self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                return
        raise WebError("Could not reach that website.")


def _read(response: http.client.HTTPResponse, url: str, max_bytes: int | None,
          allowed: set[str] = _MIME) -> Page:
    content_type = response.getheader("Content-Type", "").lower()
    mime = content_type.partition(";")[0].strip()
    if mime not in allowed or len(response.headers.get_all("Content-Type", [])) != 1:
        raise WebError("Choose an HTML page or plain text document.")
    encoding = response.getheader("Content-Encoding", "identity").strip().lower()
    if encoding not in ("identity", "gzip"):
        raise WebError("This page uses unsupported compression.")
    # Apply independent download and expansion limits. Search requests set
    # their own smaller cap, which applies both before and after decoding.
    html = mime in ("text/html", "application/xhtml+xml")
    decoded_limit = max_bytes or (_HTML_BYTES if html else _DOWNLOAD_BYTES)
    limit = min(decoded_limit, _DOWNLOAD_BYTES)
    # Large encyclopedia articles can also arrive uncompressed. The host
    # check uses the final, validated URL, never the initial redirect origin.
    host = urlsplit(url).hostname
    if encoding == "identity" and (host == "wikipedia.org" or host.endswith(".wikipedia.org")):
        limit = decoded_limit
    if response.length is not None and response.length > limit:
        raise WebError("That page is too large to read.")
    # A single bounded buffer also caps memory for many tiny HTTP chunks.
    body = bytearray(limit + 1)
    count = response.readinto(body)
    if count > limit:
        raise WebError("That page is too large to read.")
    if response.length:
        raise WebError("The website returned an incomplete page.")
    if encoding == "gzip":
        # A gzip footer alone is not a trusted size. Stop inflating at the
        # first excess byte and reject truncated, corrupt or trailing streams.
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            data = decoder.decompress(memoryview(body)[:count], decoded_limit + 1)
        except zlib.error:
            raise WebError("The website returned an invalid compressed page.") from None
        if len(data) > decoded_limit or decoder.unconsumed_tail:
            raise WebError("That page is too large to read.")
        if not decoder.eof or decoder.unused_data:
            raise WebError("The website returned an invalid compressed page.")
    else:
        data = body[:count]
    # Never allow a remote charset to select arbitrary Python codecs.
    match = re.search(r';\s*charset\s*=\s*"?([a-z0-9_-]+)', content_type)
    charset = match[1] if match else None
    if charset not in ("iso-8859-1", "windows-1252", "shift_jis", "gb18030", "big5"):
        charset = "utf-8-sig"
    return Page(url, data.decode(charset, errors="replace"), mime)


def fetch(url: str, *, max_bytes: int | None = None, origin: str | None = None,
          allowed: set[str] | None = None) -> Page:
    """One bounded GET chain. The worker supervisor separately caps total wall time."""
    if max_bytes is not None and (type(max_bytes) is not int or not 1 <= max_bytes <= _DOWNLOAD_BYTES):
        raise WebError("Invalid page size limit.")
    url = validate_url(url)
    # Some sites negotiate a different response for a script, stylesheet or
    # JSON feed. Use Fold's resource types, never headers from the page.
    if allowed is None:
        accept = "text/html, application/xhtml+xml, text/plain"
        allowed = _MIME
    else:
        accept = ", ".join(sorted(allowed))
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=certifi.where())
        for hop in range(_MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            if origin is not None and parts.netloc != origin:
                raise WebError("The page tried to leave the approved site.")
            target = parts.path + ("?" + parts.query if parts.query else "")
            with closing(_PinnedHTTPS(parts.hostname, port=443, timeout=5, context=context)) as connection:
                connection.request("GET", target, headers={
                    "Accept": accept,
                    "Accept-Encoding": "gzip, identity", "Connection": "close", "User-Agent": _USER_AGENT,
                })
                with connection.getresponse() as response:
                    if response.status == 200:
                        return _read(response, url, max_bytes, allowed)
                    if response.status == 429:
                        raise RateLimited("The website is limiting requests. Please try again later.")
                    if response.status in (401, 403):
                        raise WebError("The site refused access. Try another public source or paste the text.")
                    if response.status in (404, 410):
                        raise WebError("Page not found. Check the link or search for the current page.")
                    if 500 <= response.status <= 599:
                        raise WebError("That website is unavailable. Try again later or choose another source.")
                    if response.status not in (301, 302, 303, 307, 308):
                        raise WebError("That website did not return a readable page.")
                    locations = response.headers.get_all("Location", [])
                    if hop == _MAX_REDIRECTS or len(locations) != 1 or not locations[0]:
                        raise WebError("Could not follow that website's redirects.")
                    url = validate_url(urljoin(url, locations[0]))
    except WebError:
        raise
    except TimeoutError:
        raise WebError("The website took too long to respond. Try again later or use another source.") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise WebError("Could not securely read that website.") from None
