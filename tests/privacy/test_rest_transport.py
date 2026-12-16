"""Offline checks of REST fallback, Gateway send receipts, and failed drafts."""
import http.client
import io
import json
import os
from pathlib import Path
import ssl
import stat
import subprocess
import time
import sys
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_lib"))
from monitor_harness import load_monitor, sf
from common import signed


class RestTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_monitor()
        cls.m.OUTBOX_REJECTED_FILE = os.path.join(cls.m.TMP, "rejected.json")

    def setUp(self):
        self.m._SEND_RECEIPTS.clear()

    def req(self, method="GET", data=None):
        return urllib.request.Request(
            self.m.API + "/channels/101/messages",
            method=method, data=data,
            headers={"Authorization": "Bot dummy-test-token",
                     "Content-Type": "application/json"})

    def incomplete(self):
        return http.client.IncompleteRead(b"")

    def test_get_falls_back(self):
        request = self.req()
        with patch.object(self.m.urllib.request, "urlopen", side_effect=self.incomplete()), \
             patch.object(self.m, "curl_rest_json", return_value=[{"id": "501"}]) as curl:
            self.assertEqual(self.m.rest_json(request, 8, safe_retry=True), [{"id": "501"}])
        curl.assert_called_once_with(request, 8)

    def test_no_fallback_for_http_tls_or_unsafe_post(self):
        for exc, safe in [
            (urllib.error.HTTPError(self.m.API, 403, "Forbidden", {}, None), True),
            (urllib.error.HTTPError(self.m.API, 429, "Rate limited", {}, None), True),
            (urllib.error.URLError(ssl.SSLCertVerificationError("certificate")), True),
            (self.incomplete(), False),
        ]:
            with self.subTest(exc=exc), \
                 patch.object(self.m.urllib.request, "urlopen", side_effect=exc), \
                 patch.object(self.m, "curl_rest_json") as curl:
                with self.assertRaises(type(exc)):
                    self.m.rest_json(self.req("POST", b"{}"), 20, safe_retry=safe)
                curl.assert_not_called()

    def test_gateway_receipt_after_incomplete_read(self):
        def fail_after_delivery(req, timeout):
            data = json.loads(req.data)
            self.assertTrue(data["enforce_nonce"])
            self.assertTrue(self.m.gateway_send_receipt({
                "channel_id": "101", "nonce": data["nonce"],
                "author": {"id": "999"}, "id": "501"}, "999"))
            raise self.incomplete()
        payload = {"content": "hello", "nonce": "foo", "enforce_nonce": True}
        with patch.object(self.m.urllib.request, "urlopen", side_effect=fail_after_delivery) as primary, \
             patch.object(self.m, "curl_rest_json") as curl:
            self.assertEqual(self.m._api_send("POST", "/channels/101/messages", payload), {"id": "501"})
            # Outbox retries reuse the receipt; no new HTTP request.
            self.assertEqual(self.m._api_send("POST", "/channels/101/messages", payload), {"id": "501"})
            self.assertEqual(primary.call_count, 1)
            curl.assert_not_called()

    def test_gateway_receipt_only_matches_tracked_nonce_channel_and_bot(self):
        key = self.m.track_send_receipt("101", "foo")
        base = {"channel_id": "101", "nonce": "foo",
                "id": "501", "author": {"id": "999"}}
        for change in [{"author": {"id": "123"}}, {"channel_id": "102"},
                       {"nonce": "bar"}, {"id": "invalid"}]:
            self.assertFalse(self.m.gateway_send_receipt(dict(base, **change), "999"))
        self.assertIsNone(self.m.wait_send_receipt(key))
        self.assertTrue(self.m.gateway_send_receipt(base, "999"))
        self.assertEqual(self.m.wait_send_receipt(key), {"id": "501"})
        self.assertEqual(set(self.m._SEND_RECEIPTS[key]), {"at", "id"})

    def test_nonce_post_reuses_exact_request(self):
        payload = {"content": "hello", "nonce": "foo", "enforce_nonce": True}
        captured = []
        def fail(req, timeout):
            captured.append(req)
            raise self.incomplete()
        def fallback(req, timeout):
            self.assertIs(req, captured[0])
            self.assertEqual(json.loads(req.data), payload)
            return {"id": "501"}
        with patch.object(self.m.urllib.request, "urlopen", side_effect=fail), \
             patch.object(self.m, "curl_rest_json", side_effect=fallback):
            self.assertEqual(self.m._api_send("POST", "/channels/101/messages", payload), {"id": "501"})

    def test_incomplete_success_json_requires_message_id(self):
        payload = {"content": "hello", "nonce": "foo", "enforce_nonce": True}
        with patch.object(self.m.urllib.request, "urlopen", return_value=io.BytesIO(b"{}")), \
             patch.object(self.m, "curl_rest_json", return_value={"id": "501"}) as curl:
            self.assertEqual(self.m._api_send("POST", "/channels/101/messages", payload), {"id": "501"})
        curl.assert_called_once()

    def test_curl_credentials_are_not_in_argv_and_http_errors_preserved(self):
        req = self.req("POST", b'{"nonce":"foo","enforce_nonce":true}')
        def run(args, **kwargs):
            self.assertNotIn("dummy-test-token", " ".join(args))
            self.assertIn(b"Authorization: Bot dummy-test-token", kwargs["input"])
            self.assertEqual(args[:2], ["curl", "-q"])
            self.assertNotIn("--insecure", args)
            self.assertNotIn("--location", args)
            path = Path(args[args.index("--data-binary")+1][1:])
            self.assertEqual(path.read_bytes(), req.data)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            header = Path(args[args.index("--dump-header")+1])
            header.write_bytes(b"HTTP/2 429\r\nRetry-After: 7\r\n\r\n")
            return subprocess.CompletedProcess(args, 0, b'{"retry_after":7}\n429', b"")
        with patch.object(self.m.subprocess, "run", side_effect=run):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.m.curl_rest_json(req, 8)
        self.assertEqual(cm.exception.code, 429)
        self.assertEqual(cm.exception.headers.get("Retry-After"), "7")
        self.assertEqual(json.loads(cm.exception.read()), {"retry_after": 7})

    def test_exhausted_outbox_preserves_draft_and_settles_queue(self):
        m = load_monitor()
        m.LOCK_FILE = os.path.join(m.TMP, "reply.lock")
        m.OUTBOX_PROCESSING_FILE = os.path.join(m.TMP, "processing.json")
        m.OUTBOX_REJECTED_FILE = os.path.join(m.TMP, "rejected.json")
        state = m.load_state()
        cid, rid = sf(), sf(5)
        m.CHANNELS[cid] = {"name": "general", "guild_id": sf()}
        m.queue_edit(add=[{"message_id": rid, "channel_id": cid,
                             "privacy_mention_only": True}])
        item = signed(m, state, {
            "item": rid, "channel_id": cid, "reply_to": rid,
            "text": "draft after an outage", "author": "u",
            "channel_name": "general"})
        Path(m.OUTBOX_FILE).write_text(json.dumps([item]))
        m.api.errors[f"/channels/{cid}/messages"] = self.incomplete()
        m.process_outbox(state)
        retrying = json.loads(Path(m.OUTBOX_FILE).read_text())[0]
        self.assertEqual(retrying["_retry"]["error"], "IncompleteRead")
        retrying["_retry"]["first"] = time.time() - 100
        retrying["_retry"]["next"] = 0
        Path(m.OUTBOX_FILE).write_text(json.dumps([retrying]))
        m.process_outbox(state)
        saved = json.loads(Path(m.OUTBOX_REJECTED_FILE).read_text())[-1]
        self.assertEqual(saved["item"]["text"], item["text"])
        self.assertIn("delivery unconfirmed", saved["reason"])
        self.assertEqual(saved["item"]["_delivery"]["status"], "unconfirmed")
        self.assertEqual(m._ledger_load()["entries"][rid]["status"], "skipped")
        self.assertEqual(json.loads(Path(m.OUTBOX_FILE).read_text()), [])
        self.assertEqual(json.loads(Path(m.QUEUE_FILE).read_text()), [])
        # Archived drafts are not replayed.
        m.process_outbox(state)
        self.assertEqual(len(m.api.posts), 1)

    def test_unconfirmed_draft_archive(self):
        m = self.m
        err = self.incomplete()
        err.sent_ids, err.failed_part = ["501"], 1
        item = {"item": "500", "channel_id": "101", "parts": ["A", "B"],
                m.REPLY_NONCE_FIELD: "private"}
        draft = m.unconfirmed_draft(item, err)
        m._reject_outbox([(draft, "delivery unconfirmed after retry window")])
        path = Path(m.OUTBOX_REJECTED_FILE)
        saved = json.loads(path.read_text())[-1]["item"]
        self.assertEqual(saved["parts"], ["A", "B"])
        self.assertEqual(saved[m.REPLY_NONCE_FIELD], "(redacted)")
        self.assertEqual(saved["_delivery"]["confirmed_message_ids"], ["501"])
        self.assertEqual(saved["_delivery"]["failed_part"], 1)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
