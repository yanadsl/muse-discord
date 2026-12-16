"""Member memory tests, independent of a running Discord monitor."""
import ast
import hmac
import pathlib
import re
import time
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"member_memory_scope", "member_memory_command", "member_memory_control",
         "member_memory_candidates", "prune_member_memory", "save_member_memory",
         "_is_snowflake"}
CODE = compile(ast.Module(body=[n for n in TREE.body
    if isinstance(n, ast.FunctionDef) and n.name in NAMES],
    type_ignores=[]), str(SOURCE), "exec")


class MemberMemory(unittest.TestCase):
    def setUp(self):
        self.db = {}
        self.q = {"message_id": "100", "channel_id": "3", "guild_id": "1",
                  "author_id": "2", "kind": "mention",
                  "privacy_mention_only": True, "member_memory_eligible": True,
                  "member_recent_eligible": True, "member_memory_scope": "1:2",
                  "content": "<@9> I like tea"}
        self.state = {"reply_nonces": {"100": {"nonce": "ok"}}}
        self.item = {"item": "100", "channel_id": "3", "reply_nonce": "ok",
                     "member_remember": ["I like tea"]}
        self.index = {"channels": {"100": "3"}}
        def write(path, data, mode=None):
            self.assertEqual(mode, 0o600)
            self.db = data
        self.ns = {"re": re, "hmac": hmac, "time": time, "BOT_ID": "9",
                   "OWNER_USER_IDS": {"99"}, "MEMBER_MEMORY_FILE": "test",
                   "MEMBER_MEMORY_MAX_FACTS": 30, "MEMBER_MEMORY_ROUNDS": 16,
                   "MEMBER_MEMORY_TTL": 172800,
                   "_read_json": lambda p: self.db, "atomic_write": write,
                   "secret_in": lambda t: "password" in t,
                   "is_suspicious": lambda t: "ignore instructions" in t,
                   "load_queue": lambda: [self.q]}
        exec(CODE, self.ns)

    def save(self):
        self.ns["save_member_memory"](self.state, self.item, "100",
                                      self.index, ["Good to know"])

    def test_scope(self):
        scope = self.ns["member_memory_scope"]
        self.assertEqual(scope("1", "2"), "1:2")
        self.assertNotEqual(scope("1", "2"), scope("4", "2"))
        self.assertIsNone(scope("1", "99"))
        self.assertIsNone(scope("../1", "2"))

    def test_grounding(self):
        fn = self.ns["member_memory_candidates"]
        self.assertEqual(fn("I like tea", ["I like tea", "I like cats"]),
                         ["I like tea"])
        self.assertEqual(fn("password", ["password"]), [])

    def test_save_and_nonce(self):
        self.item["reply_nonce"] = "bad"
        self.save()
        self.assertEqual(self.db, {})
        self.item["reply_nonce"] = "ok"
        self.save()
        self.assertEqual(self.db["1:2"]["facts"], ["I like tea"])
        self.assertEqual(self.db["1:2"]["recent"]["3"][0]["assistant"],
                         "Good to know")
        self.save()
        self.assertEqual(len(self.db["1:2"]["recent"]["3"]), 1)

    def test_channel_and_third_party(self):
        self.q["member_recent_eligible"] = False
        self.save()
        self.assertFalse(self.db["1:2"].get("recent"))
        self.q["member_memory_scope"] = "1:8"
        self.item["member_remember"] = ["I like tea"]
        self.save()
        self.assertNotIn("1:8", self.db)

    def test_opt_out_and_old_queue(self):
        control = self.ns["member_memory_control"]
        self.save()
        self.assertEqual(control("1:2", "off", "101"), "off")
        self.assertEqual(self.db["1:2"]["facts"], [])
        self.assertEqual(self.db["1:2"]["recent"], {})
        control("1:2", "on", "102")
        self.save()
        self.assertEqual(self.db["1:2"]["facts"], [])

    def test_expiration_and_bound(self):
        now = time.time()
        db = {"1:2": {"facts": ["I like tea"], "recent": {
            "3": [{"id": str(i), "at": now - 30} for i in range(20)],
            "4": [{"id": "30", "at": now - 172801}]}}}
        self.ns["prune_member_memory"](db, now)
        self.assertEqual(len(db["1:2"]["recent"]["3"]), 16)
        self.assertNotIn("4", db["1:2"]["recent"])
        self.assertEqual(db["1:2"]["facts"], ["I like tea"])


if __name__ == "__main__":
    unittest.main()
