"""SQLite storage for the synthetic import endpoint."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id  TEXT    NOT NULL,
    name         TEXT    NOT NULL,
    amount_cents INTEGER NOT NULL,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    key           TEXT PRIMARY KEY,
    request_hash  TEXT NOT NULL,
    status_code   INTEGER NOT NULL,
    response_body TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path):
    """Open a connection in autocommit mode; callers manage BEGIN/COMMIT explicitly."""
    conn = sqlite3.connect(path, timeout=5.0, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init(path):
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


def all_records(path):
    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT external_id, name, amount_cents FROM records ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [{"external_id": r[0], "name": r[1], "amount_cents": r[2]} for r in rows]
