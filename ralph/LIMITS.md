# Loop limits (chosen before starting the loop)

The recruiter did not supply a token or USD budget, so these limits are my own and are sized to the
60-minute assessment window.

| Limit | Value | Why |
|---|---|---|
| `--max-iterations` | **3** | The task is small and fully specified by tests. If 3 iterations can't fix it, the prompt or the design is wrong. More iterations would just burn usage without fixing that. |
| `--completion-promise` | `IMPORTS_IDEMPOTENT` | Exact-match string. The prompt allows it only after all tests pass and the repro exits 0. |
| Worker model | Claude **Sonnet** (cheaper tier) | A mechanical fix against a precise spec doesn't need the most expensive model. |
| Per-iteration budget | about 6 min wall-clock / about 35 tool calls | Written into the prompt preamble. The operator cancels the iteration if it is exceeded. |
| Total agent budget | at most 18 min of the 60-minute window | 3 × 6 min, leaving time for repro, review, failure injection and write-up. |
| Scope guard | No edits to `tests/` or `scripts/` | Stops the classic failure mode of "make the tests pass by changing the tests". Checked in review with `git diff --stat`. |
| Trust boundary | The promise is **not** trusted on its own | After the loop, the operator re-runs every check independently and adds failure tests the worker never saw. |
