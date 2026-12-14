"""Synthetic import endpoint.

POST /v1/imports   {"records": [{"external_id", "name", "amount_cents"}, ...]}
GET  /v1/records   -> every stored row (used by tests / repro to count duplicates)

`Faults` is the sandbox's fault-injection hook. It lets tests (or an interviewer)
simulate a lost acknowledgement: the write COMMITS, then the connection is dropped
before the client receives the 201, so the client cannot tell whether it worked.
"""
import argparse
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import db


class SimulatedCrash(Exception):
    pass


class Faults:
    """Thread-safe, one-shot fault switches. All default to 'off'."""

    def __init__(self):
        self._lock = threading.Lock()
        self.drop_acks = 0             # drop the next N successful responses AFTER commit
        self.commit_delay_s = 0.0      # sleep inside the transaction before COMMIT
        self.crash_after_rows = None   # raise after N rows of the next batch (pre-commit)

    def take_drop_ack(self):
        with self._lock:
            if self.drop_acks > 0:
                self.drop_acks -= 1
                return True
            return False

    def take_crash(self):
        with self._lock:
            n, self.crash_after_rows = self.crash_after_rows, None
            return n


def validate(body):
    if not isinstance(body, dict) or not isinstance(body.get("records"), list):
        raise ValueError("body must be an object with a 'records' list")
    records = body["records"]
    if not records:
        raise ValueError("'records' must not be empty")
    for r in records:
        if not isinstance(r, dict):
            raise ValueError("each record must be an object")
        if not isinstance(r.get("external_id"), str) or not r["external_id"]:
            raise ValueError("external_id must be a non-empty string")
        if not isinstance(r.get("name"), str):
            raise ValueError("name must be a string")
        if not isinstance(r.get("amount_cents"), int):
            raise ValueError("amount_cents must be an integer")
    return records


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output clean
        pass

    # ---- helpers -------------------------------------------------------
    def _send(self, status, payload, headers=None):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _drop_connection(self):
        """Lost acknowledgement: close the socket without writing a response."""
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    # ---- routes --------------------------------------------------------
    def do_GET(self):
        if self.path == "/v1/records":
            return self._send(200, {"records": db.all_records(self.server.db_path)})
        if self.path == "/healthz":
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/v1/imports":
            return self._send(404, {"error": "not_found"})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            records = validate(body)
        except ValueError as exc:
            return self._send(400, {"error": "invalid_request", "detail": str(exc)})

        faults = self.server.faults
        crash_after = faults.take_crash()
        conn = db.connect(self.server.db_path)
        try:
            conn.execute("BEGIN")
            for i, r in enumerate(records):
                if crash_after is not None and i == crash_after:
                    raise SimulatedCrash(f"simulated crash after {i} rows")
                conn.execute(
                    "INSERT INTO records (external_id, name, amount_cents) VALUES (?, ?, ?)",
                    (r["external_id"], r["name"], r["amount_cents"]),
                )
            if faults.commit_delay_s:
                time.sleep(faults.commit_delay_s)
            conn.execute("COMMIT")
        except Exception as exc:  # noqa: BLE001 - surface as 500, keep server alive
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            return self._send(500, {"error": "internal", "detail": str(exc)})
        finally:
            conn.close()

        response = {"imported": len(records)}
        if faults.take_drop_ack():
            return self._drop_connection()
        return self._send(201, response)


class ImportServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, db_path):
        db.init(db_path)
        self.db_path = db_path
        self.faults = Faults()
        super().__init__(addr, Handler)

    def handle_error(self, request, client_address):
        # Client-side timeouts close sockets mid-response; that is expected in fault tests.
        pass


def start_in_thread(db_path, port=0):
    """Start a server on 127.0.0.1 in a daemon thread. Returns (server, thread)."""
    server = ImportServer(("127.0.0.1", port), db_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def main():
    p = argparse.ArgumentParser(description="Synthetic import endpoint (sandbox)")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--db", default="imports.db")
    p.add_argument("--drop-acks", type=int, default=0, help="drop the next N acks after commit")
    args = p.parse_args()
    server = ImportServer(("127.0.0.1", args.port), args.db)
    server.faults.drop_acks = args.drop_acks
    print(f"listening on http://127.0.0.1:{args.port} db={args.db} drop_acks={args.drop_acks}")
    server.serve_forever()


if __name__ == "__main__":
    main()
