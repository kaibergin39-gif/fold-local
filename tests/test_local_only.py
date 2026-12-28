import argparse
import io
import sys
import unittest
from unittest.mock import patch

from assistant.local_only import check_socket
from assistant.runtime import serve


class LocalOnlyTests(unittest.TestCase):
    def test_leading_dash_in_random_model_key_is_a_value(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--api-key", required=True)

        def fake_cli():
            opts, _ = parser.parse_known_args(sys.argv[1:])
            self.assertEqual(opts.api_key, "-sample-key")

        with patch("assistant.runtime.restrict_network"), patch("assistant.runtime.threading.Thread"), \
                patch.object(sys, "stdin", io.StringIO("-sample-key\n")), \
                patch.object(sys, "argv", ["assistant.runtime", "50000"]), \
                patch.dict(sys.modules, {"fermion.cli": type(sys)("fermion.cli")}):
            sys.modules["fermion.cli"].main = fake_cli
            serve()

    def test_loopback_operations(self):
        check_socket("socket.connect", (None, ("127.0.0.1", 8765)))
        check_socket("socket.bind", (None, ("127.0.0.1", 0)))
        check_socket("socket.getaddrinfo", (b"127.0.0.1", 8765))
        check_socket("open", ("/path", "r"))

    def test_block_external_addresses_and_dns(self):
        for event, args in (
            ("socket.connect", (None, ("203.0.113.1", 443))),
            ("socket.bind", (None, ("0.0.0.0", 8765))),
            ("socket.sendto", (None, ("::ffff:192.0.2.1", 53))),
            ("socket.getaddrinfo", ("example.org", 443)),
            ("socket.gethostbyname", ("example.org",)),
        ):
            with self.subTest(event=event), self.assertRaises(PermissionError):
                check_socket(event, args)
