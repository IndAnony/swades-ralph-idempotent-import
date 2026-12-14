# Swades AI · Product Engineer assessment: fixing a lost-ack duplicate with a Ralph Loop

**Result:** a lost acknowledgement plus a client retry used to turn **3 sent records into 6 stored rows**.
After the fix, 3 sent records give **3 rows**, and the retry gets the original response back, marked `Idempotent-Replayed: true`.
- **Ralph loop:** finished in **1 of 3** allowed iterations.
- **Review and failure injection:** caught **1 real gap** in the agent's patch, which I fixed and re-verified.
- **Final state:** all 9 tests, all 4 injected-failure tests and the repro script are green.

> **Disclosure about the environment.** The brief says the recruiter supplies the repository, sandbox, synthetic
> import endpoint and budget. None of these had arrived by the time I started (the only message was a deadline reminder).
> Rather than submit nothing, I built a **minimal stand-in sandbox** (stdlib Python, under 200 lines), shaped like the brief:
> an import endpoint plus a retrying client, with a fault hook that commits and then drops the ack.
> I am happy to repeat the exact same process on the real repository live.
> Also, the Claude Code **CLI** (which `/ralph-loop` runs inside) and `jq` were not installed on the machine.
> So I ran the loop with the plugin's exact contract instead (details below).

## Deliverables

| What | Where |
|---|---|
| **Patch** (agent fix + my follow-up) | [`fix.patch`](fix.patch), or the commits `233b9ab` (Ralph worker) and `7dc3176` (my response to the injected failure) |
| Acceptance criteria (written before the fix) | [`ralph/ACCEPTANCE.md`](ralph/ACCEPTANCE.md), executable as [`tests/test_acceptance_idempotency.py`](tests/test_acceptance_idempotency.py) |
| Loop prompt and limits | [`ralph/PROMPT.md`](ralph/PROMPT.md), [`ralph/LIMITS.md`](ralph/LIMITS.md) |
| Loop log and worker output | [`ralph/loop-log.md`](ralph/loop-log.md), [`ralph/iteration-1-output.txt`](ralph/iteration-1-output.txt) |
| Test evidence | [`evidence/`](evidence), files 01–06 in chronological order |
| Injected failures | [`chaos/test_injected_failures.py`](chaos/test_injected_failures.py) |

## 1 · Reproduce (before the fix)

`python -m scripts.repro_duplicates` → [`evidence/01-repro-before-fix.txt`](evidence/01-repro-before-fix.txt)

```
client: status=201 attempts=2 body={'imported': 3} replayed=n/a
sent 3 records, stored 6 rows
  cust-001: 2 row(s)  <-- DUPLICATE   (same for cust-002 and cust-003)
RESULT: DEFECT REPRODUCED (3 duplicate rows)
```

**Root cause:**
- The client retries the POST after a transport error. That is correct behaviour, because it cannot know whether the write committed.
- The server has no way to recognise a repeat of the same request, so it inserts the batch again.
- The fix has to cover both sides: the client must send a stable request identity, and the server must dedupe on it atomically.

Before the fix, 4 of the 5 acceptance tests fail ([`evidence/02-tests-before-fix.txt`](evidence/02-tests-before-fix.txt)). AC4 is the worst case: 5 concurrent sends produced **15 rows**.

## 2 · Acceptance criteria and limits (set before running the agent)

**Acceptance criteria.** The full list is AC1–AC8 in `ralph/ACCEPTANCE.md`. In short:
- Exactly-once rows after a lost ack, and the retry receives the original response.
- Replays are marked with a header.
- Reusing a key with a different payload returns 422.
- 5 concurrent requests with the same key write once.
- Requests without a key keep working.
- No regressions in the basic tests.
- The repro script exits 0.
- Idempotency state is durable and committed in the same transaction as the rows.

**Limits** (`ralph/LIMITS.md`):

| Limit | Value |
|---|---|
| `--max-iterations` | 3 |
| `--completion-promise` | `IMPORTS_IDEMPOTENT` |
| Worker model | Sonnet (the cheaper tier) |
| Per iteration | about 6 min / about 35 tool calls |
| Total agent time | at most 18 min |
| Scope | the agent may not edit `tests/` or `scripts/` |

## 3 · Running the loop

The Ralph plugin is a Stop hook. It re-feeds the **same prompt** until either `<promise>…</promise>` matches exactly or `--max-iterations` is reached.
I kept that contract, with two substitutions:
- **Worker:** each iteration is a fresh Claude Code agent (Sonnet) given the same `PROMPT.md`. State persists only through files and git, as in Ralph.
- **Gate:** [`ralph/ralph_gate.py`](ralph/ralph_gate.py) is a line-by-line Python port of `hooks/stop-hook.sh` at commit `78497c5`.
  It uses the same `.claude/ralph-loop.local.md` state file, the same first-`<promise>` extraction with whitespace normalisation, the same exact comparison, and the same increment-or-stop logic.

**Outcome:**
- Iteration 1 used 6 tool calls (about 73 s, about 77k tokens) and committed `233b9ab`.
- It emitted the promise, and the gate logged `detected <promise>IMPORTS_IDEMPOTENT</promise> -> loop complete`.
- Iterations used: **1 of 3**.

## 4 · Reviewing the diff and verifying independently

I did not take the promise on trust. Checks:
- `git diff --stat` shows only `importer/{client,db,server}.py` changed. `tests/` and `scripts/` are untouched.
- I re-ran everything myself: 9/9 tests pass ([`03`](evidence/03-tests-after-fix.txt)), and the repro gives 3 → 3 rows with the retry replayed ([`04`](evidence/04-repro-after-fix.txt)).

**Line-by-line review:**
- ✅ **Client:** generates one `uuid4` key per logical import, reused across retries. The worker also caught and fixed its own bug, where the response headers overwrote the request headers so the retry would have been sent without a key.
- ✅ **Server serialisation:** `BEGIN IMMEDIATE` serialises same-key writers, so the lookup and the insert can't race (AC4).
- ✅ **Atomicity and durability:** the key row is written in the **same transaction** as the records, so a crash can't leave one without the other (AC8), and the key survives a restart.
- ✅ **Payload check:** the request hash is SHA-256 of the raw body. A different payload under the same key returns 422 and writes nothing.
- ⚠️ **Fault hook (this became the injected-failure finding below):** the replay branch `return`s *before* the `drop_acks` fault hook. The worker even mentioned it in passing: "A replay does not consume a `drop_acks` count".
- 🧹 **Leftover:** an `if True:` block remained in `_insert`. I removed it.

## 5 · Injected failure: response and explanation

No interviewer was present, so I wrote 4 failure scenarios **after** the loop and never showed them to the agent ([`chaos/`](chaos/test_injected_failures.py)).

| # | Injected failure | Against Ralph's fix | After my response |
|---|---|---|---|
| F1 | The ack is lost **twice** in a row (the replay's ack is lost too) | ❌ `attempts 2 != 3` | ✅ |
| F2 | Server **restarts** between the lost ack and the retry | ✅ the key is durable in SQLite | ✅ |
| F3 | The client times out and its retry **overlaps the in-flight original** (slow commit) | ✅ the retry blocks on the write lock, then replays | ✅ |
| F4 | **Crash mid-batch** on a keyed request, then a retry with the same key | ✅ the failure is not cached; the retry writes once | ✅ |

**What failed and why:**
- In production, a replayed response can be lost exactly like the original one.
- The patch made the replay path skip the fault hook, so the harness could no longer simulate that case.
- In other words, the agent **narrowed the test harness without saying so**. It kept the rules I wrote ("keep the Faults hooks working") as written but not as meant.

**Effect on data:**
- Row counts were always correct (3).
- What broke was the ability to *prove* correctness for repeated lost acks.

**Fix and verification:**
- Fix (commit `7dc3176`): two lines that apply `take_drop_ack()` on the replay path.
- Re-run: 9/9 tests, 4/4 injected failures, repro OK ([`evidence/06`](evidence/06-injected-failures-after-response.txt)).
- I fixed it directly rather than start a new loop. The loop had already ended on its promise, and the fix is a two-line change whose cause I could fully explain.

**Lesson for the prompt:** the acceptance tests should have included "ack lost on the retry". Ralph optimises against what the tests check, not against what the prompt meant.

## 6 · Unresolved limits (honest list)

1. **Stand-in sandbox.** This is not the recruiter's repository. The idempotency pattern carries over, but the real system may need Postgres (`INSERT … ON CONFLICT`, or `SELECT … FOR UPDATE`) instead of SQLite's `BEGIN IMMEDIATE`, which locks the whole database.
2. **Loop mechanics.** These were emulated, not the real `/ralph-loop` Stop hook, because the Claude Code CLI and `jq` weren't installed. The gate is a faithful port, but it was not the plugin binary.
3. **The key lives only in client memory.** If the *client process* crashes between attempts, it loses its key, and a re-run can still duplicate. Fixing that needs a key derived from the source, e.g. a hash of the file or batch id, or deduplication on `external_id`. Deduping on `external_id` is a product decision (is a re-import an update or a duplicate?), so it is deliberately out of scope.
4. **No key expiry.** `idempotency_keys` grows without bound. It needs a TTL or cleanup job, e.g. 24 h, which must be longer than the client's maximum retry window.
5. **Throughput.** `BEGIN IMMEDIATE` serialises *all* keyed imports, not just requests with the same key. That is fine for this sandbox, but a real database should use row-level locks.
6. **The replay returns the stored 201.** Some APIs prefer `200` on replay. This is a contract choice, documented with the `Idempotent-Replayed` header.
7. **Budget.** No token or USD budget was supplied, so the limits above are my own assumption.

## Run it

```bash
python -m unittest discover -s tests -t . -v     # 9 tests: basic + acceptance
python -m unittest discover -s chaos -t . -v     # 4 injected-failure tests
python -m scripts.repro_duplicates               # exit 0 = no duplicates
git diff f945eb9 7dc3176 -- importer/            # the full patch
```

Python 3.10+ and the standard library only.

## Tools and AI used

- **Claude Code** (desktop app, Claude Opus) as my pair. It helped me build the stand-in sandbox, write the acceptance tests and gate script, review the diff, design the injected failures and draft this README.
- **The Ralph worker** was a Claude Code agent running Claude Sonnet.
- **Other tools:** git, the GitHub CLI and Python 3.13.

I reviewed every change and can explain every line: the root cause, why `BEGIN IMMEDIATE`, why the key row shares the transaction, and why F1 failed.
