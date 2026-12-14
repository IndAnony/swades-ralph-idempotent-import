# Acceptance criteria: duplicate records after lost acknowledgement + retry

**Defect.** `POST /v1/imports` commits the batch, and then the acknowledgement (HTTP 201) is lost in transit.
The client cannot tell that the write succeeded, so it retries and the server inserts the whole batch again.
Evidence: `evidence/01-repro-before-fix.txt` shows 3 records sent and 6 rows stored.

Each criterion is an executable test in `tests/test_acceptance_idempotency.py`. That file was written
**before** the fix and is read-only for the agent.

| # | Criterion | Test |
|---|-----------|------|
| AC1 | A retry after a lost ack stores **exactly** the records sent (3 → 3). The client succeeds on attempt 2 and receives the **original** response body. | `test_ac1_lost_ack_then_retry_creates_no_duplicates` |
| AC2 | A replayed response is observable: header `Idempotent-Replayed: true`. | `test_ac2_replayed_response_is_marked` |
| AC3 | Reusing an `Idempotency-Key` with a **different** payload returns `422 {"error":"idempotency_key_reused"}` and writes nothing. | `test_ac3_same_key_different_payload_is_rejected` |
| AC4 | 5 concurrent requests with the same key and payload all succeed (2xx), and exactly one batch is written. | `test_ac4_concurrent_same_key_writes_once` |
| AC5 | Backward compatible: requests **without** a key are still accepted (201). | `test_ac5_request_without_key_still_accepted` |
| AC6 | No regressions: `tests/test_import_basic.py` passes. This covers the happy path, 400 not retried, mid-batch crash rollback, and distinct imports both landing. | whole file |
| AC7 | `python -m scripts.repro_duplicates` exits 0 and reports `OK (no duplicates)`. | repro script |
| AC8 | Idempotency state is durable. It lives in SQLite in the **same transaction** as the inserted rows, not in process memory, so a crash can never leave rows without a key or a key without rows. | code review + chaos tests |

**Out of scope (deliberately):** deduplicating by business key (`external_id`) across *different* idempotency
keys. Whether re-importing the same `external_id` is a duplicate or an intended update is a product decision,
not a transport bug.
