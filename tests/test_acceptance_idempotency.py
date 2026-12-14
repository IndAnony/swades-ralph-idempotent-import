"""Acceptance criteria for the lost-ack duplicate defect (see ralph/ACCEPTANCE.md).

Written BEFORE the fix. The Ralph worker must make these pass without editing this file.
"""
import threading

from tests.helpers import RECORDS, ServerTestCase


class LostAckIdempotencyTests(ServerTestCase):
    # AC1 - the reported defect
    def test_ac1_lost_ack_then_retry_creates_no_duplicates(self):
        self.server.faults.drop_acks = 1
        result = self.client().import_records(RECORDS)
        self.assertEqual(result.attempts, 2, "client should have retried once after the lost ack")
        self.assertIn(result.status, (200, 201))
        self.assertEqual(result.body, {"imported": 3}, "replay must return the original response body")
        self.assertEqual(len(self.rows()), 3, "retry after lost ack must not duplicate rows")

    # AC2 - replays are observable
    def test_ac2_replayed_response_is_marked(self):
        self.server.faults.drop_acks = 1
        result = self.client().import_records(RECORDS)
        self.assertEqual(result.headers.get("idempotent-replayed"), "true")

    # AC3 - a key cannot be reused for a different payload
    def test_ac3_same_key_different_payload_is_rejected(self):
        status, _, _ = self.raw_post(RECORDS[:1], {"Idempotency-Key": "k-123"})
        self.assertEqual(status, 201)
        status, body, _ = self.raw_post(RECORDS[1:], {"Idempotency-Key": "k-123"})
        self.assertEqual(status, 422)
        self.assertEqual(body.get("error"), "idempotency_key_reused")
        self.assertEqual([r["external_id"] for r in self.rows()], ["cust-001"])

    # AC4 - concurrent retries with the same key write exactly once
    def test_ac4_concurrent_same_key_writes_once(self):
        results = []

        def send():
            results.append(self.raw_post(RECORDS, {"Idempotency-Key": "k-race"}))

        threads = [threading.Thread(target=send) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(all(s in (200, 201) for s, _, _ in results), [s for s, _, _ in results])
        self.assertEqual(len(self.rows()), 3)

    # AC5 - backward compatible: callers without a key still work
    def test_ac5_request_without_key_still_accepted(self):
        status, body, _ = self.raw_post(RECORDS)
        self.assertEqual(status, 201)
        self.assertEqual(body, {"imported": 3})
