"""Focused privacy tests; no Discord credentials or monitor startup needed."""
import ast
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"strict_guild_mention", "strict_guild_payload", "strict_reply_chain",
         "check_channel"}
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
                   "api_get": get}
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

    def test_poll_disabled(self):
        self.assertEqual(self.ns["check_channel"]("1", "test", {}), [])
        self.assertEqual(self.calls, [])

    def test_deleted_ancestor(self):
        self.assertEqual(self.ns["strict_reply_chain"](
            self.msg(4, 3, True)), [])

if __name__ == "__main__":
    unittest.main()
