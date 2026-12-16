"""Focused privacy tests; no Discord credentials or monitor startup needed."""
import ast
import json
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"strict_guild_mention", "strict_guild_payload", "strict_reply_chain",
         "check_channel", "embed_preview_document", "embed_media_url"}
CODE = compile(ast.Module(body=[n for n in TREE.body
    if isinstance(n, ast.FunctionDef) and n.name in NAMES],
    type_ignores=[]), str(SOURCE), "exec")


class Privacy(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.messages = {}
        def get(path):
            self.calls.append(path)
            return self.messages[path.rsplit("/", 1)[-1]]
        self.ns = {"BOT_ID": "9", "CONVERSATION_TYPES": (0, 19),
                   "_who": lambda m: m.get("author") or {},
                   "is_bot_author": lambda a: bool(a.get("bot")),
                   "api_get": get, "json": json,
                   "MAX_EMBED_TEXT_CHARS": 16000,
                   "IMAGE_EXTS": (".png", ".jpg", ".jpeg", ".gif", ".webp"),
                   "VIDEO_EXTS": (".mp4", ".mov", ".webm"),
                   "embed_host_allowed": lambda u: u.startswith("https://media.discordapp.net/")}
        exec(CODE, self.ns)

    def msg(self, mid, parent=None, mention=False):
        m = {"id": str(mid), "channel_id": "1", "guild_id": "2",
             "author": {"id": "3", "username": "A"},
             "content": str(mid), "mentions": [{"id": "9"}] if mention else [],
             "type": 19 if parent else 0}
        if parent:
            m["message_reference"] = {"message_id": str(parent),
                                      "channel_id": "1", "guild_id": "2"}
        return m

    def test_untagged_never_fetches(self):
        self.assertEqual(self.ns["strict_reply_chain"](self.msg(4, 3)), [])
        self.assertEqual(self.calls, [])

    def test_chain_oldest_first(self):
        self.messages = {"3": self.msg(3, 2), "2": self.msg(2)}
        got = self.ns["strict_reply_chain"](self.msg(4, 3, True))
        self.assertEqual([m["id"] for m in got], ["2", "3"])
        self.assertEqual(self.calls, ["/channels/1/messages/3",
                                      "/channels/1/messages/2"])

    def test_cross_channel_and_cycles(self):
        root = self.msg(4, 3, True)
        root["message_reference"]["channel_id"] = "99"
        self.assertEqual(self.ns["strict_reply_chain"](root), [])
        self.assertEqual(self.calls, [])
        self.messages = {"3": self.msg(3, 4)}
        self.assertEqual(len(self.ns["strict_reply_chain"](
            self.msg(4, 3, True))), 1)

    def test_limit_and_payload(self):
        self.messages = {str(i): self.msg(i, i - 1) for i in range(2, 50)}
        root = self.msg(50, 49, True)
        root["referenced_message"] = {"content": "not stored"}
        self.assertNotIn("referenced_message",
                         self.ns["strict_guild_payload"](root))
        self.assertEqual(len(self.ns["strict_reply_chain"](root)), 30)

    def test_reference_preview_only_on_tag(self):
        parent = self.msg(3)
        parent["embeds"] = [{"title": "Example", "description": "Preview"}]
        self.messages = {"3": parent}
        previews = []
        self.ns["strict_reply_chain"](self.msg(4, 3), previews)
        self.assertEqual(previews, [])
        self.assertEqual(self.calls, [])
        self.ns["strict_reply_chain"](self.msg(4, 3, True), previews)
        self.assertEqual(previews, [{"id": "3", "embeds": parent["embeds"]}])
        doc = self.ns["embed_preview_document"](previews[0])
        self.assertEqual(doc["source_message_id"], "3")
        self.assertIn("Preview", doc["text"])
        self.assertIn("Example", doc["text"])

    def test_reference_visual_attachments_only(self):
        parent = self.msg(3)
        image = {"url": "https://cdn.discordapp.com/a.png",
                 "content_type": "image/png"}
        video = {"url": "https://cdn.discordapp.com/a.mp4",
                 "content_type": "video/mp4"}
        parent["attachments"] = [image, video,
                                 {"url": "https://cdn.discordapp.com/a.pdf",
                                  "content_type": "application/pdf"}]
        self.messages = {"3": parent}
        previews = []
        self.ns["strict_reply_chain"](self.msg(4, 3), previews)
        self.assertEqual(previews, [])
        self.assertEqual(self.calls, [])
        self.ns["strict_reply_chain"](self.msg(4, 3, True), previews)
        self.assertEqual(previews, [{"id": "3", "attachments": [image, video]}])

    def test_preview_text_budget(self):
        msg = self.msg(4, mention=True)
        msg["embeds"] = [{"title": "example", "description": "x" * 6000,
                          "fields": [{"name": "a", "value": "b"}]}]
        doc = self.ns["embed_preview_document"](msg, 100)
        self.assertLessEqual(len(doc["text"]), 100)
        self.assertIsNone(self.ns["embed_preview_document"](msg, 0))

    def test_proxy_preferred_and_external_rejected(self):
        pick = self.ns["embed_media_url"]
        self.assertEqual(pick({"url": "https://example.org/a.png",
                               "proxy_url": "https://media.discordapp.net/a"}),
                         "https://media.discordapp.net/a")
        self.assertIsNone(pick({"url": "https://example.org/a.png"}))

    def test_poll_disabled(self):
        self.assertEqual(self.ns["check_channel"]("1", "test", {}), [])
        self.assertEqual(self.calls, [])

    def test_deleted_ancestor(self):
        self.assertEqual(self.ns["strict_reply_chain"](
            self.msg(4, 3, True)), [])

if __name__ == "__main__":
    unittest.main()
