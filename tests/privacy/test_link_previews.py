"""Verify link-preview flags without credentials or network access."""
import ast
import json
import mimetypes
import os
from pathlib import Path
import tempfile
import time
import urllib.request
import uuid
import unittest

ROOT = Path(__file__).resolve().parents[2]
URLS = "Sources: https://example.com/a and [article](https://example.org/b)"


def definitions(path, funcs, consts, ns):
    """Load the real send functions without starting the monitor or CLI."""
    tree = ast.parse((ROOT / path).read_text())
    nodes = [
        node for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name in funcs)
        or (isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id in consts
                    for t in node.targets))
    ]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns


class LinkPreviews(unittest.TestCase):
    def setUp(self):
        self.posts = []
        self.requests = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "image.png"
        self.file.write_bytes(b"PNG test attachment")

    def monitor(self):
        def post(path, data):
            self.posts.append((path, data))
            return {"id": "501"}

        def rest(req, timeout, **kwargs):
            self.requests.append(req)
            return {"id": "501"}

        return definitions("monitor.py",
            {"send_reply", "send_reply_with_files", "reply_reference"},
            {"SUPPRESS_EMBEDS", "SEND_ALLOWED_MENTIONS", "ATTACH_CTYPES"},
            {"guard_outgoing": lambda data, where: data, "api_post": post,
             "time": time, "os": os, "json": json, "urllib": urllib,
             "API": "https://discord.com/api/v10", "TOKEN": "dummy",
             "headers": lambda: {"User-Agent": "test"},
             "track_send_receipt": lambda channel, nonce: (channel, nonce),
             "_api_call": lambda f: f(), "rest_json": rest})

    def cli(self):
        def api(method, path, data=None):
            self.posts.append((method, path, data))
            if method == "GET":
                return {"id": "501", "flags": 4096, "author": {"id": "999"},
                        "attachments": [{"filename": "image.png"}]}
            return {"id": "501", "name": "source thread"}

        def request(method, path, body, ctype):
            self.requests.append((method, path, body, ctype))
            return {"id": "501", "name": "source thread"}

        return definitions("bin/discord-api.py",
            {"cmd_post", "cmd_thread", "cmd_edit", "api_multipart"},
            {"SUPPRESS_EMBEDS", "ALLOWED_MENTIONS"},
            {"api": api, "_request": request, "guard_target": lambda cid: None,
             "scrub": lambda content: content, "snowflake": lambda value: value,
             "bot_id": lambda: "999", "generated_file": lambda p: p,
             "os": os, "json": json, "uuid": uuid, "mimetypes": mimetypes})

    def payload(self, body):
        start = body.index(b"\r\n\r\n") + 4
        return json.loads(body[start:body.index(b"\r\n", start)])

    def test_plain_reply_keeps_links_and_nonce(self):
        m = self.monitor()
        m["send_reply"]("101", URLS, "201", nonce="abc")
        path, data = self.posts[-1]
        self.assertEqual(path, "/channels/101/messages")
        self.assertEqual(data["content"], URLS)
        self.assertEqual(data["flags"], 4)
        self.assertEqual(data["allowed_mentions"], {"parse": ["users"], "replied_user": True})
        self.assertEqual(data["message_reference"]["message_id"], "201")
        self.assertEqual(data["nonce"], "abc")
        self.assertTrue(data["enforce_nonce"])

    def test_standalone_reply(self):
        m = self.monitor()
        m["send_reply"]("101", URLS)
        self.assertEqual(self.posts[-1][1]["flags"], 4)
        self.assertNotIn("message_reference", self.posts[-1][1])

    def test_file_caption_suppresses_preview_without_removing_attachment(self):
        m = self.monitor()
        m["send_reply_with_files"]("101", URLS, [(str(self.file), "image.png")],
                                   "201", nonce="xyz")
        body = self.requests[-1].data
        payload = self.payload(body)
        self.assertEqual(payload["flags"], 4)
        self.assertEqual(payload["content"], URLS)
        self.assertEqual(payload["nonce"], "xyz")
        self.assertIn(b'name="files[0]"; filename="image.png"', body)
        self.assertIn(self.file.read_bytes(), body)

    def test_cli_post_and_thread(self):
        cli = self.cli()
        cli["cmd_post"](["101", URLS])
        self.assertEqual(self.posts[-1][2]["flags"], 4)
        self.assertEqual(self.posts[-1][2]["content"], URLS)
        cli["cmd_thread"](["101", "source thread", URLS])
        message = self.posts[-1][2]["message"]
        self.assertEqual(message["flags"], 4)
        self.assertEqual(message["content"], URLS)

    def test_forum_multipart(self):
        cli = self.cli()
        cli["cmd_thread"](["101", "source thread", URLS, str(self.file)])
        body = self.requests[-1][2]
        message = self.payload(body)["message"]
        self.assertEqual(message["flags"], 4)
        self.assertEqual(message["content"], URLS)
        self.assertEqual(message["attachments"], [{"id": 0, "filename": "image.png"}])
        self.assertIn(self.file.read_bytes(), body)

    def test_cli_edit_preserves_existing_flags(self):
        cli = self.cli()
        cli["cmd_edit"](["101", "201", URLS])
        method, path, data = self.posts[-1]
        self.assertEqual(method, "PATCH")
        self.assertEqual(data["flags"], 4096 | 4)
        self.assertEqual(data["content"], URLS)


if __name__ == "__main__":
    unittest.main()
