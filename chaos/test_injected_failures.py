"""Injected failures, added AFTER the Ralph loop finished and never shown to the worker.

These stand in for the interviewer-introduced failure: no recruiter sandbox or interviewer
was available, so the candidate injected these faults against the agent's fix.
Run: python -m unittest discover -s chaos -t . -v
"""
import http.client
import threading

from tests.helpers import RECORDS, ServerTestCase


class InjectedFailureTests(ServerTestCase):
    # F1: the ack is lost twice in a row, so only the third attempt gets an answer.
    def test_f1_ack_lost_twice(self):
        self.server.faults.drop_acks = 2
        result = self.client(max_attempts=3).import_records(RECORDS)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.body, {"imported": 3})
        self.assertEqual(len(self.rows()), 3)

    # F2: the server process restarts between the lost ack and the retry. The
    #     idempotency record must be durable, not held in process memory.
    def test_f2_server_restart_between_lost_ack_and_retry(self):
        self.server.faults.drop_acks = 1
        with self.assertRaises((http.client.HTTPException, ConnectionError, OSError)):
            self.raw_post(RECORDS, {"Idempotency-Key": "k-restart"})
        self.stop_server()
        self.start_server()  # fresh process state, same database file
        status, body, headers = self.raw_post(RECORDS, {"Idempotency-Key": "k-restart"})
        self.assertIn(status, (200, 201))
        self.assertEqual(body, {"imported": 3})
        self.assertEqual(headers.get("idempotent-replayed"), "true")
        self.assertEqual(len(self.rows()), 3)

    # F3: the client times out while the original request is still committing,
    #     so the retry overlaps the in-flight original.
    def test_f3_retry_overlaps_slow_inflight_original(self):
        self.server.faults.commit_delay_s = 0.6
        # one-shot: only the first request is slow (it has already read the delay by 0.2s)
        threading.Timer(0.2, lambda: setattr(self.server.faults, "commit_delay_s", 0.0)).start()
        result = self.client(timeout=0.4, max_attempts=4).import_records(RECORDS)
        self.assertEqual(result.body, {"imported": 3})
        self.assertEqual(len(self.rows()), 3)

    # F4: the server crashes mid-batch on a keyed request. The failure must NOT be stored
    #     as the idempotent result; the retry with the same key must write the batch once.
    def test_f4_crash_mid_batch_with_key_is_not_cached(self):
        self.server.faults.crash_after_rows = 2
        status, _, _ = self.raw_post(RECORDS, {"Idempotency-Key": "k-crash"})
        self.assertEqual(status, 500)
        self.assertEqual(self.rows(), [])
        status, body, headers = self.raw_post(RECORDS, {"Idempotency-Key": "k-crash"})
        self.assertEqual(status, 201)
        self.assertNotEqual(headers.get("idempotent-replayed"), "true")
        self.assertEqual(len(self.rows()), 3)
