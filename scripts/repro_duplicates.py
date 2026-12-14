"""Reproduce: a lost acknowledgement followed by a client retry duplicates records.

Run from the repo root:  python -m scripts.repro_duplicates
Exit code 1 = duplicates present (defect reproduced), 0 = no duplicates.
"""
import collections
import os
import sys
import tempfile

from importer import db
from importer.client import ImportClient
from importer.server import start_in_thread

RECORDS = [
    {"external_id": "cust-001", "name": "Asha", "amount_cents": 1200},
    {"external_id": "cust-002", "name": "Bharat", "amount_cents": 3400},
    {"external_id": "cust-003", "name": "Chitra", "amount_cents": 560},
]


def main():
    db_path = os.path.join(tempfile.mkdtemp(), "imports.db")
    server, _ = start_in_thread(db_path)
    server.faults.drop_acks = 1  # commit succeeds, 201 never reaches the client
    client = ImportClient("127.0.0.1", server.server_address[1], backoff_s=0.01)
    try:
        result = client.import_records(RECORDS)
    finally:
        server.shutdown()
        server.server_close()
    rows = db.all_records(db_path)
    counts = collections.Counter(r["external_id"] for r in rows)
    print(f"client: status={result.status} attempts={result.attempts} body={result.body} "
          f"replayed={result.headers.get('idempotent-replayed', 'n/a')}")
    print(f"sent {len(RECORDS)} records, stored {len(rows)} rows")
    for ext_id, n in sorted(counts.items()):
        print(f"  {ext_id}: {n} row(s){'  <-- DUPLICATE' if n > 1 else ''}")
    dupes = sum(n - 1 for n in counts.values())
    print("RESULT:", f"DEFECT REPRODUCED ({dupes} duplicate rows)" if dupes else "OK (no duplicates)")
    return 1 if dupes else 0


if __name__ == "__main__":
    sys.exit(main())
