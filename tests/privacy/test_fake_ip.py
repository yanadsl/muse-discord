"""Synthetic DNS compatibility must remain tightly scoped."""
import ast
import ipaddress
import os
import pathlib
import re
import socket
import tempfile
import unittest
import urllib.parse

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"discord_fake_ip_attachment", "is_discord_fake_ip", "_fetch_addrs",
         "embed_host_allowed"}
CODE = compile(ast.Module(body=[n for n in TREE.body
    if isinstance(n, ast.FunctionDef) and n.name in NAMES],
    type_ignores=[]), str(SOURCE), "exec")


class FakeIP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.flag = pathlib.Path(self.tmp.name) / "flag"
        self.addresses = ["198.18.45.118"]
        class DNS:
            IPPROTO_TCP = socket.IPPROTO_TCP
            def getaddrinfo(_, host, port, **kw):
                return [(None, None, None, None, (a, port))
                        for a in self.addresses]
        self.ns = {"os": os, "re": re, "urllib": urllib,
                   "ipaddress": ipaddress, "socket": DNS(),
                   "DISCORD_FAKE_IP_FLAG": str(self.flag),
                   "DISCORD_FAKE_IP_NET": ipaddress.ip_network("198.18.0.0/15"),
                   "EMBED_MEDIA_HOST_SUFFIXES": ("discordapp.com",
                                               "discordapp.net", "tenor.com")}
        exec(CODE, self.ns)
        self.url = "https://cdn.discordapp.com/attachments/123/456/a.png?ex=x&is=y&hm=z"

    def fetch(self, url=None, allow=True):
        return self.ns["_fetch_addrs"](url or self.url, allow_fake=allow)

    def test_requires_opt_in(self):
        self.assertIsNone(self.fetch())
        self.flag.touch()
        self.assertEqual(self.fetch(), self.addresses)
        self.assertIsNone(self.fetch(allow=False))

    def test_exact_hosts_and_paths(self):
        self.flag.touch()
        for url in ("https://evil.discordapp.com/attachments/123/456/a.png",
                    "https://media.tenor.com/a.gif",
                    "https://media.discordapp.net/external/a",
                    "https://cdn.discordapp.com:444/attachments/123/456/a.png",
                    "https://user@cdn.discordapp.com/attachments/123/456/a.png",
                    "https://cdn.discordapp.com/attachments/123/456/%2fetc"):
            self.assertIsNone(self.fetch(url), url)

    def test_other_private_and_mixed_addresses(self):
        self.flag.touch()
        for addresses in (["127.0.0.1"], ["169.254.169.254"],
                          ["10.0.0.1"], ["198.18.45.118", "10.0.0.1"],
                          ["198.18.45.118", "8.8.8.8"]):
            self.addresses = addresses
            self.assertIsNone(self.fetch())

    def test_public_unchanged(self):
        self.addresses = ["8.8.8.8"]
        self.assertEqual(self.fetch(allow=False), self.addresses)


if __name__ == "__main__":
    unittest.main()
