"""Focused privacy tests; no Discord credentials or monitor startup needed."""
import ast
import json
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"strict_guild_mention", "strict_guild_payload", "strict_reply_chain",
         "reply_parent_id", "reply_parent_matches", "reply_visual_attachments",
         "retain_reply_snapshot",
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

    def test_gateway_snapshot_survives_ingress_and_staging(self):
        root = self.msg(4, 3, True)
        root["author"] = {"id": "5", "username": "Yan"}
        parent = self.msg(3)
        parent["content"] = "A's actual text"
        parent["message_snapshots"] = [{"content": "never retain forward"}]
        parent["author"]["email"] = "not part of reply context"
        root["referenced_message"] = parent
        # Gateway can receive the mention before the main loop adopts BOT_ID.
        self.ns["BOT_ID"] = None
        clean = self.ns["strict_guild_payload"](root, "9")
        self.ns["BOT_ID"] = "9"
        # Staging may serialize the pending item, and enqueue sanitizes again.
        for _ in range(2):
            clean = self.ns["strict_guild_payload"](json.loads(json.dumps(clean)))
        self.assertNotIn("message_snapshots", clean["referenced_message"])
        self.assertNotIn("email", clean["referenced_message"]["author"])
        status = {}
        got = self.ns["strict_reply_chain"](clean, status=status)
        self.assertEqual(got[0]["text"], "A's actual text")
        self.assertEqual(got[0]["author_id"], "3")
        self.assertEqual(self.calls, [])
        self.assertEqual(status, {"state": "available", "count": 1,
                                  "reason": None, "snapshots": 1, "fetched": 0})

    def test_mixed_snapshot_and_rest_chain(self):
        root = self.msg(4, 3, True)
        root["referenced_message"] = self.msg(3, 2)
        self.messages = {"2": self.msg(2)}
        status = {}
        got = self.ns["strict_reply_chain"](
            self.ns["strict_guild_payload"](root), status=status)
        self.assertEqual([m["id"] for m in got], ["2", "3"])
        self.assertEqual(self.calls, ["/channels/1/messages/2"])
        self.assertEqual((status["snapshots"], status["fetched"]), (1, 1))

    def test_missing_deeper_ancestor_does_not_lose_immediate_parent(self):
        root = self.msg(4, 3, True)
        root["referenced_message"] = self.msg(3, 2)
        status = {}
        got = self.ns["strict_reply_chain"](
            self.ns["strict_guild_payload"](root), status=status)
        self.assertEqual([m["id"] for m in got], ["3"])
        self.assertEqual(status["state"], "partial")
        self.assertEqual(status["reason"], "fetch_failed")

    def test_snapshot_privacy_guards_and_deleted_parent(self):
        sanitize = self.ns["strict_guild_payload"]
        chain = self.ns["strict_reply_chain"]
        root = self.msg(4, 3, True)
        root["referenced_message"] = self.msg(3)
        untagged = dict(root, mentions=[])
        self.assertNotIn("referenced_message", sanitize(untagged))
        forward = dict(root, message_reference={"type": 1, "message_id": "3",
                                               "channel_id": "1"})
        self.assertNotIn("referenced_message", sanitize(forward))
        self.assertEqual(chain(forward), [])
        root["message_reference"]["channel_id"] = "99"
        self.assertNotIn("referenced_message", sanitize(root))
        self.assertEqual(chain(root), [])
        root["message_reference"]["channel_id"] = "1"
        root["referenced_message"] = dict(self.msg(3), guild_id="99")
        self.assertNotIn("referenced_message", sanitize(root))
        root["referenced_message"] = None
        status = {}
        self.assertEqual(chain(sanitize(root), status=status), [])
        self.assertEqual(status["reason"], "deleted")
        self.assertEqual(self.calls, [])

    def test_empty_snapshot_fetches_and_reports_missing_content(self):
        root = self.msg(4, 3, True)
        root["referenced_message"] = dict(self.msg(3), content="")
        self.messages = {"3": self.msg(3)}
        status = {}
        got = self.ns["strict_reply_chain"](
            self.ns["strict_guild_payload"](root), status=status)
        self.assertEqual(got[0]["text"], "3")
        self.assertEqual(status["fetched"], 1)
        self.messages["3"]["content"] = ""
        status = {}
        got = self.ns["strict_reply_chain"](root, status=status)
        self.assertEqual(got[0]["author"], "A")
        self.assertEqual(status["state"], "unavailable")
        self.assertEqual(status["reason"], "empty_content")

    def test_http_failure_is_reported_without_raw_error(self):
        class Denied(Exception):
            code = 403
        def denied(path):
            raise Denied("private diagnostic")
        self.ns["api_get"] = denied
        status = {}
        self.assertEqual(self.ns["strict_reply_chain"](
            self.msg(4, 3, True), status=status), [])
        self.assertEqual(status["state"], "unavailable")
        self.assertEqual(status["reason"], "http_403")
        self.assertNotIn("private diagnostic", json.dumps(status))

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
