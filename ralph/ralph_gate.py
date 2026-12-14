"""Stop-hook gate: a Python port of the ralph-loop plugin's hooks/stop-hook.sh at commit 78497c5.

The plugin's Stop hook needs `claude` + bash + jq. This machine had no Claude Code CLI or jq, so the
loop ran with Claude Code subagents as the worker, and this script stands in for the hook between
iterations. The semantics match:
  * state lives in .claude/ralph-loop.local.md (frontmatter: iteration, max_iterations, completion_promise)
  * if iteration >= max_iterations, stop and delete the state file
  * extract the FIRST <promise>...</promise> from the worker's last text, normalise whitespace, compare exactly
  * otherwise increment the iteration and feed the SAME prompt back (exit code 2 = "block / continue")

Usage:
  python ralph/ralph_gate.py init --max-iterations 3 --completion-promise IMPORTS_IDEMPOTENT
  python ralph/ralph_gate.py check <worker_output.txt>
Exit codes for check: 0 = loop finished (promise seen or max reached), 2 = continue with the same prompt.
"""
import datetime
import pathlib
import re
import sys

STATE = pathlib.Path(".claude/ralph-loop.local.md")
PROMPT = pathlib.Path("ralph/PROMPT.md")
LOG = pathlib.Path("ralph/loop-log.md")


def log(line):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"- {datetime.datetime.now().isoformat(timespec='seconds')} {line}\n")
    print(line)


def read_state():
    text = STATE.read_text(encoding="utf-8")
    _, fm, prompt = text.split("---\n", 2)
    meta = dict(l.split(": ", 1) for l in fm.strip().splitlines())
    return meta, prompt


def write_state(meta, prompt):
    fm = "".join(f"{k}: {v}\n" for k, v in meta.items())
    STATE.write_text(f"---\n{fm}---\n{prompt}", encoding="utf-8")


def init(argv):
    max_it = int(argv[argv.index("--max-iterations") + 1])
    promise = argv[argv.index("--completion-promise") + 1]
    STATE.parent.mkdir(exist_ok=True)
    meta = {"active": "true", "iteration": "1", "max_iterations": str(max_it),
            "completion_promise": f'"{promise}"',
            "started_at": f'"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}"'}
    write_state(meta, PROMPT.read_text(encoding="utf-8"))
    log(f"init: max_iterations={max_it} completion_promise={promise!r}")


def check(output_path):
    if not STATE.exists():
        print("no active loop")
        return 0
    meta, prompt = read_state()
    iteration, max_it = int(meta["iteration"]), int(meta["max_iterations"])
    promise = meta["completion_promise"].strip('"')
    last = pathlib.Path(output_path).read_text(encoding="utf-8")
    m = re.search(r"<promise>(.*?)</promise>", last, re.S)
    said = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    if said and said == promise:
        log(f"iteration {iteration}: detected <promise>{promise}</promise> -> loop complete")
        STATE.unlink()
        return 0
    if max_it > 0 and iteration >= max_it:
        log(f"iteration {iteration}: max iterations ({max_it}) reached without promise -> loop stopped")
        STATE.unlink()
        return 0
    meta["iteration"] = str(iteration + 1)
    write_state(meta, prompt)
    log(f"iteration {iteration}: no promise -> block exit, re-feed SAME prompt as iteration {iteration + 1}")
    return 2


if __name__ == "__main__":
    if sys.argv[1] == "init":
        init(sys.argv[2:])
    else:
        sys.exit(check(sys.argv[2]))
