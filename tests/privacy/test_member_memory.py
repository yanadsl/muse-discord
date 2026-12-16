"""Member memory tests, independent of a running Discord monitor."""
import ast
import hmac
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "monitor.py"
TREE = ast.parse(SOURCE.read_text())
NAMES = {"member_memory_scope", "member_memory_command", "member_memory_control",
         "member_memory_candidates", "prune_member_memory", "save_member_memory",
         "related_member_targets", "has_third_party_context", "_who",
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
                   "MEMBER_MEMORY_MAX_RELATED": 8,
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

    def test_related_targets_are_verified_deduplicated_and_bounded(self):
        msg = {"guild_id": "1", "author": {"id": "2"},
               "content": "<@77> is only raw text",
               "mentions": [{"id": "9", "bot": True}, {"id": "2"},
                            {"id": "99"}, {"id": "5", "bot": True},
                            {"id": "4", "username": "Tagged"}]}
        chain = [{"author_id": "3", "author": "Older"},
                 {"author_id": "4", "author": "Tagged"},
                 {"author_id": "6", "author": "Nearest"},
                 {"author_id": "7", "bot": True}]
        targets = self.ns["related_member_targets"]
        self.assertEqual([r["author_id"] for r in targets("1", msg, chain)],
                         ["4", "6", "3"])
        self.assertEqual(targets("8", msg, chain), [])
        self.assertEqual(targets(None, msg, chain), [])
        msg["mentions"] += [{"id": str(i)} for i in range(10, 30)]
        self.assertEqual(len(targets("1", msg, chain)), 8)

    def test_third_party_context_disables_recent_recording(self):
        msg = {"author": {"id": "2"}, "mentions": [{"id": "9"}]}
        has_other = self.ns["has_third_party_context"]
        self.assertFalse(has_other(msg, [{"author_id": "9"}]))
        self.assertTrue(has_other(msg, [{"author_id": "4"}]))
        msg["mentions"].append({"id": "4"})
        self.assertTrue(has_other(msg, []))


@unittest.skipUnless(shutil.which("jq"), "requires jq")
class MemberMemoryWake(unittest.TestCase):
    """Execute the actual wake payload builder, not a reimplemented filter."""

    def payload(self, item, db, now=200000):
        hook = (SOURCE.parent / "hooks/mention-watch.sh").read_text()
        start = hook.index("payload=$(printf")
        end = hook.index('\nwake ', start)
        script = '''set -euo pipefail
due=$1
memory_args=(--argjson mm "$2")
now=$3
persona_args=(--argjson persona null)
nonces='{}'
cmds='{}'
reply_nonces='{}'
''' + hook[start:end] + '\nprintf "%s" "$payload"\n'
        result = subprocess.run(
            ["bash", "-c", script, "test", json.dumps([item]),
             json.dumps([db]), str(now)], check=True,
            capture_output=True, text=True)
        return json.loads(result.stdout)["items"][0]

    def test_reply_snapshot_reaches_real_wake_from_monitor_queue(self):
        sys.path.insert(0, str(SOURCE.parent / "tests" / "_lib"))
        from monitor_harness import load_monitor, msg, HTTPErr
        m = load_monitor()
        state = m.load_state()
        state["guild_joined"] = {"222": 0}
        parent = msg("101", "333", "A's actual original text", gid="222")
        trigger = msg("101", "111", "<@999> what did they say?",
                      mention=True, gid="222")
        trigger.update(type=19, referenced_message=parent, message_reference={
            "type": 0, "message_id": parent["id"],
            "channel_id": "101", "guild_id": "222"})
        # The crucial regression: Discord already delivered the parent, but
        # a separate REST lookup of the message would fail.
        m.api.errors["/channels/101/messages/"] = HTTPErr(403)
        m.stage_trigger(state, m.strict_guild_payload(trigger),
                        "Test #general", "222", "mention")
        state["pending"] = json.loads(json.dumps(state["pending"]))
        queue = []
        self.assertTrue(m.flush_pending(state, queue, force=True))
        self.assertEqual(len(queue), 1)
        self.assertFalse(m.api.calls)
        self.assertEqual(queue[0]["reply_to"]["content"], parent["content"])
        self.assertEqual(queue[0]["history"][-1]["text"], parent["content"])
        wake = self.payload(queue[0], {"222:333": {"facts": ["A likes tea"]}})
        self.assertEqual(wake["reply_to"]["content"], parent["content"])
        self.assertEqual(wake["history"][-1]["author_id"], "333")
        self.assertEqual(wake["history"][-1]["text"], parent["content"])
        self.assertEqual(wake["reply_context_status"]["state"], "available")
        self.assertEqual(wake["reply_context_status"]["snapshots"], 1)
        self.assertEqual(wake["related_member_memory"][0]["member_memory"],
                         ["A likes tea"])

    def test_cross_member_context_preserves_old_store_and_scope(self):
        item = {"message_id": "100", "kind": "mention", "privacy_mention_only": True,
                "guild_id": "1", "channel_id": "3", "author_id": "2",
                "member_memory_scope": "1:2", "member_memory_eligible": True,
                "related_member_targets": [{"author_id": "4", "author": "A"},
                                           {"author_id": "5", "author": "B"},
                                           {"author_id": "6", "author": "C"}]}
        db = {"1:2": {"facts": ["mine"]},
              "1:4": {"facts": ["public A"], "recent": {
                  "3": [{"id": str(i), "at": 199999} for i in range(20)] +
                       [{"id": "old", "at": 1}, {"id": "future", "at": 200001}],
                  "8": [{"id": "wrong channel", "at": 199999}]}},
              "1:5": {"disabled": True, "facts": ["disabled"]},
              "8:6": {"facts": ["wrong guild"]},
              "1:7": {"facts": ["unrelated"]}}
        answer = self.payload(item, db)
        self.assertEqual(answer["member_memory"], ["mine"])
        self.assertEqual(len(answer["related_member_memory"]), 1)
        context = answer["related_member_memory"][0]
        self.assertEqual(context["author_id"], "4")
        self.assertEqual(context["member_memory"], ["public A"])
        self.assertEqual([t["id"] for t in context["member_recent"]],
                         [str(i) for i in range(4, 20)])
        self.assertNotIn("related_member_targets", answer)
        # An owner has no speaker member_memory_scope but may use public context.
        item.pop("member_memory_scope")
        item["author_id"] = "99"
        self.assertEqual(len(self.payload(item, db)["related_member_memory"]), 1)
        # No targets (including queues from older versions), DM or bots: no sharing.
        item.pop("related_member_targets")
        self.assertNotIn("related_member_memory", self.payload(item, db))
        item["related_member_targets"] = [{"author_id": "4", "author": "A"}]
        self.assertNotIn("related_member_memory",
                         self.payload(dict(item, kind="dm"), db))
        self.assertNotIn("related_member_memory",
                         self.payload(dict(item, from_bot=True), db))


if __name__ == "__main__":
    unittest.main()
