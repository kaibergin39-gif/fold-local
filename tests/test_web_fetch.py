"""Use real HTTP parsing over memory buffers. No network or DNS."""

import gzip
import io
import os
import socket
import ssl
import unittest
from unittest.mock import patch

from assistant.web_fetch import Page, RateLimited, WebError, fetch, validate_url


def addresses(*ips):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM,
             socket.IPPROTO_TCP, "", (ip, 443)) for ip in ips]


def response(headers="Content-Type: text/html", body=b"ok", status=200):
    return io.BytesIO(f"HTTP/1.1 {status} Status\r\n{headers}\r\n\r\n".encode() + body)


class WebFetchTests(unittest.TestCase):
    def setUp(self):
        self.lookup = self.enterContext(patch("socket.getaddrinfo", return_value=addresses("1.1.1.1")))
        self.socket = self.enterContext(patch("socket.socket"))
        self.raw = self.socket.return_value.__enter__.return_value
        self.wrap = self.enterContext(patch.object(ssl.SSLContext, "wrap_socket", autospec=True))
        self.wire = self.wrap.return_value

    def test_syntax_is_canonical_and_offline(self):
        self.assertEqual(validate_url("HTTPS://ExAmPle.COM.:443#local"), "https://example.com/")
        self.assertEqual(validate_url("https://café.fr/é?q=%20&n=2#local"),
                         "https://xn--caf-dma.fr/%C3%A9?q=%20&n=2")
        self.assertEqual(validate_url("https://[2606:4700:4700::1111]:443/"),
                         "https://[2606:4700:4700::1111]/")
        for url in [
            "http://example.org", "//example.org", "file:///tmp/x", "https://", "https://a.com:",
            "https://name:secret@example.org/", "https://@example.org/", "https://a.com:80/",
            "https://[::1", "https://[::1]example.org", "https://[2606:4700:4700::1111%lo0]",
            "https://a.com\r\nX-Secret: true", "https://a.com\\@b.com", "https://a.com/" + "a" * 8192,
            "https://printer", "https://x.localhost", "https://x.local", "https://x.internal",
            "https://127.1", "https://0x7f000001", "https://2130706433", "https://%31.2.3.4",
        ]:
            with self.subTest(url=url[:60]), self.assertRaises(WebError):
                validate_url(url)
        self.lookup.assert_not_called()
        self.socket.assert_not_called()

    def test_rejects_special_literals_and_mixed_dns_answers(self):
        for ip in ("0.0.0.0", "10.1.2.3", "127.0.0.1", "100.64.0.1", "169.254.169.254",
                   "172.20.1.2", "192.168.1.2", "192.0.0.9", "192.0.2.4", "198.18.0.1",
                   "224.1.1.1", "240.1.2.3", "::", "::1", "fe80::1", "fd00::1", "ff02::1",
                   "::ffff:127.0.0.1", "::ffff:8.8.8.8", "64:ff9b::a00:1", "2002:7f00:1::",
                   "2001:db8::1", "2001::a", "3fff::1"):
            host = f"[{ip}]" if ":" in ip else ip
            with self.subTest(ip=ip):
                with self.assertRaises(WebError):
                    validate_url(f"https://{host}/")
                self.lookup.return_value = addresses("1.1.1.1", ip)
                with self.assertRaises(WebError):
                    fetch("https://example.com")
        self.socket.assert_not_called()

    def test_pins_tls_to_verified_hostname_without_proxies(self):
        self.lookup.side_effect = [addresses("1.1.1.1"), addresses("127.0.0.1")]
        self.wire.makefile.return_value = response("Content-Type: Text/Plain; charset=windows-1252", b"caf\xe9")
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.test", "ALL_PROXY": "http://proxy.test"}):
            page = fetch("https://Example.com:443/path?p=1#fragment")
        self.assertEqual(page, Page("https://example.com/path?p=1", "café", "text/plain"))
        self.lookup.assert_called_once_with("example.com.", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        self.raw.connect.assert_called_once_with(("1.1.1.1", 443))
        self.raw.settimeout.assert_called_once_with(5)
        self.assertEqual(self.wrap.call_args.kwargs["server_hostname"], "example.com")
        context = self.wrap.call_args.args[0]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        request = self.wire.sendall.call_args.args[0]
        self.assertIn(b"GET /path?p=1 HTTP/1.1\r\nHost: example.com\r\n", request)
        self.assertIn(b"Accept-Encoding: gzip, identity\r\n", request)
        self.assertIn(b"User-Agent: FoldLocalReader/", request)
        self.assertNotIn(b"fragment", request)
        self.assertNotIn(b"Authorization", request)

    def test_browser_resources_negotiate_only_the_allowed_types_on_each_hop(self):
        for mime, allowed in [
                ("text/css", {"text/css"}),
                ("text/javascript", {"application/javascript", "text/javascript"}),
                ("application/json", {"application/json", "text/plain", "text/html", "application/xhtml+xml"})]:
            with self.subTest(mime=mime):
                self.wire.sendall.reset_mock()
                self.wire.makefile.side_effect = [
                    response("Location: /asset", status=302), response("Content-Type: " + mime)]
                page = fetch("https://example.org/start", origin="example.org", allowed=allowed)
                self.assertEqual(page.mime, mime)
                self.assertEqual(self.wire.sendall.call_count, 2)
                for call in self.wire.sendall.call_args_list:
                    self.assertIn(("Accept: " + ", ".join(sorted(allowed)) + "\r\n").encode(), call.args[0])

    def test_redirects_resolve_again_without_forwarding_state(self):
        self.wire.makefile.side_effect = [
            response("Location: ../public\r\nSet-Cookie: token=private", status=302),
            response("Location: //other.org/page", status=308),
            response("Content-Type: application/xhtml+xml", b"<p>Text</p>"),
        ]
        page = fetch("https://example.org/dir/test?token=private")
        self.assertEqual(page, Page("https://other.org/page", "<p>Text</p>", "application/xhtml+xml"))
        self.assertEqual([call.args[0] for call in self.lookup.call_args_list],
                         ["example.org.", "example.org.", "other.org."])
        for call in self.wire.sendall.call_args_list[1:]:
            self.assertNotIn(b"private", call.args[0])
            self.assertNotIn(b"Cookie:", call.args[0])
            self.assertNotIn(b"Referer:", call.args[0])

    def test_rechecks_redirects_including_same_host(self):
        for target in ("http://example.org", "https://x.com:3000", "//127.0.0.1", "/next"):
            self.lookup.side_effect = [addresses("1.1.1.1"), addresses("127.0.0.1")]
            self.wire.makefile.return_value = response(f"Location: {target}", status=301)
            self.raw.reset_mock()
            with self.subTest(target=target), self.assertRaises(WebError):
                fetch("https://example.org")
            self.raw.connect.assert_called_once_with(("1.1.1.1", 443))

    def test_loop_is_bounded(self):
        self.wire.makefile.side_effect = lambda *a, **kw: response("Location: /", status=307)
        with self.assertRaises(WebError):
            fetch("https://example.org")
        self.assertEqual(self.lookup.call_count, 5)

    def test_status_mime_and_bounded_body(self):
        self.wire.makefile.return_value = response("Content-Type: application/json", b"{}")
        self.assertEqual(fetch("https://example.org", max_bytes=2).text, "{}")
        self.wire.makefile.return_value = response("Content-Type: text/html\r\nTransfer-Encoding: chunked",
                                                  b"2\r\nok\r\n2\r\n!!\r\n0\r\n\r\n")
        self.assertEqual(fetch("https://example.org", max_bytes=4).text, "ok!!")
        for reply in [
            response(status=403), response("X-Empty: yes"), response("Content-Type: image/png"),
            response("Content-Type: text/html\r\nContent-Encoding: gzip"),
            response("Content-Type: text/html\r\nContent-Type: application/octet-stream"),
            response("Content-Type: text/html\r\nContent-Length: 10000"),
            response("Content-Type: text/html\r\nContent-Length: 7"),
            response(body=b"012345678"),
            response("Content-Type: text/html\r\nTransfer-Encoding: chunked", b"9\r\n012345678\r\n0\r\n\r\n"),
        ]:
            self.wire.makefile.return_value = reply
            with self.assertRaises(WebError):
                fetch("https://example.org", max_bytes=8)
        self.wire.makefile.return_value = response(status=429)
        with self.assertRaises(RateLimited):
            fetch("https://example.org")

    def test_no_private_details_in_errors(self):
        for error in (TimeoutError("secret"), ssl.SSLError("secret"), socket.gaierror("secret")):
            self.wrap.side_effect = error
            with self.assertRaises(WebError) as caught:
                fetch("https://example.org/?q=secret")
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn("example.org", str(caught.exception))

    def test_decodes_gzip_and_respects_both_explicit_limits(self):
        headers = "Content-Type: text/html; charset=windows-1252\r\nContent-Encoding: GZip"
        article = b"caf\xe9" * 16
        compressed = gzip.compress(article)
        self.wire.makefile.return_value = response(headers, compressed)
        page = fetch("https://example.org", max_bytes=64)
        self.assertEqual(page.text, "café" * 16)
        for body in (gzip.compress(article + b"!"), gzip.compress(b"x" * 500_000), gzip.compress(bytes(range(63)))):
            self.wire.makefile.return_value = response(headers, body)
            with self.assertRaisesRegex(WebError, "too large"):
                fetch("https://example.org", max_bytes=64)

    def test_bad_compression_never_returns_a_partial_article(self):
        headers = "Content-Type: text/html\r\nContent-Encoding: gzip"
        compressed = gzip.compress(b"partial article")
        for body in (b"secret", compressed[:-1], compressed + compressed, compressed + b"secret"):
            self.wire.makefile.return_value = response(headers, body)
            with self.assertRaisesRegex(WebError, "invalid compressed page"):
                fetch("https://example.org")
        for other in ("br", "gzip, identity", "gzip\r\nContent-Encoding: gzip"):
            self.wire.makefile.return_value = response("Content-Type: text/html\r\nContent-Encoding: " + other,
                                                       compressed)
            with self.assertRaisesRegex(WebError, "unsupported compression"):
                fetch("https://example.org")

    @patch("assistant.web_fetch._DOWNLOAD_BYTES", 64)
    @patch("assistant.web_fetch._HTML_BYTES", 128)
    def test_larger_articles_still_have_hard_wire_and_decode_limits(self):
        html = "Content-Type: text/html"
        compressed = html + "\r\nContent-Encoding: gzip"
        wiki = "https://en.wikipedia.org/wiki/Article"
        self.wire.makefile.return_value = response(html, b"A" * 128)
        self.assertEqual(fetch(wiki).text, "A" * 128)
        self.wire.makefile.return_value = response(compressed, gzip.compress(b"A" * 128))
        self.assertEqual(fetch("https://example.org").text, "A" * 128)
        for url, headers, body in [
            (wiki, html, b"A" * 129), (wiki, compressed, gzip.compress(b"A" * 129)),
            (wiki, compressed, gzip.compress(bytes(range(80)))),
            (wiki, "Content-Type: text/plain", b"x" * 65),
            ("https://notwikipedia.org", html, b"x" * 65),
            ("https://en.wikipedia.org.example.org", html, b"x" * 65),
        ]:
            self.wire.makefile.return_value = response(headers, body)
            with self.assertRaisesRegex(WebError, "too large"):
                fetch(url)
        self.wire.makefile.return_value = response(html, b"A" * 65)
        with self.assertRaisesRegex(WebError, "too large"):
            fetch(wiki, max_bytes=64)
        self.wire.makefile.side_effect = [
            response("Location: https://example.org/new", status=302),
            response(html, b"A" * 65),
        ]
        with self.assertRaisesRegex(WebError, "too large"):
            fetch(wiki)

    def test_site_errors_are_distinct_and_never_echo_content(self):
        for code, message in [(401, "refused"), (403, "refused"), (404, "not found"),
                              (410, "not found"), (503, "unavailable")]:
            self.wire.makefile.return_value = response(body=b"secret", status=code)
            with self.assertRaisesRegex(WebError, message) as caught:
                fetch("https://example.org/?q=secret")
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn("example.org", str(caught.exception))
