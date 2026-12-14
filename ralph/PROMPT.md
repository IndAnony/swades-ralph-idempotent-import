You are fixing a defect in the Python repo in the current directory (`import-sandbox`, stdlib only, no new dependencies).

DEFECT: `POST /v1/imports` (importer/server.py) commits a batch, the acknowledgement is lost, and the client
(importer/client.py) retries, so the server inserts the batch again and creates duplicate rows.
Read ralph/ACCEPTANCE.md first. It is the definition of done.

REQUIRED DESIGN (keep it minimal):
1. Client: generate ONE `Idempotency-Key` (uuid4) per `import_records()` call and send the SAME key on every retry.
2. Server: add an `idempotency_keys` table (key PRIMARY KEY, request_hash, status_code, response_body, created_at)
   in importer/db.py. In importer/server.py, when the header is present: open the transaction with `BEGIN IMMEDIATE`
   (serialises concurrent writers), look up the key; if it is found with the same request hash, replay the stored
   status and body with header `Idempotent-Replayed: true` and do not insert; if it is found with a different hash,
   return 422 {"error":"idempotency_key_reused"}; otherwise insert the rows AND the key row in the SAME transaction,
   then COMMIT. Requests without the header behave exactly as before.
3. Keep the existing `Faults` hooks working (drop_acks, commit_delay_s, crash_after_rows). They are the test harness.

RULES:
- Do NOT modify anything under tests/ or scripts/. Do NOT weaken or skip tests.
- Each iteration: inspect `git diff` and `git log` to see your previous work, make changes, then run
  `python -m unittest discover -s tests -t . -v` and `python -m scripts.repro_duplicates`.
- Commit progress with `git -c user.name=ralph-worker -c user.email=ralph@localhost commit -am "<msg>"`.

COMPLETION: only when ALL tests pass AND the repro script prints "OK (no duplicates)" with exit code 0,
end your final message with exactly: <promise>IMPORTS_IDEMPOTENT</promise>
Do not output the promise unless it is TRUE. If you are blocked, describe the blocker, list what you tried,
and do NOT output the promise.
