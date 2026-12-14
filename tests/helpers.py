import http.client
import json
import os
import shutil
import tempfile
import unittest

from importer import db
from importer.client import ImportClient
from importer.server import start_in_thread

RECORDS = [
    {"external_id": "cust-001", "name": "Asha", "amount_cents": 1200},
    {"external_id": "cust-002", "name": "Bharat", "amount_cents": 3400},
    {"external_id": "cust-003", "name": "Chitra", "amount_cents": 560},
]


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "imports.db")
        self.start_server()

    def start_server(self, port=0):
        self.server, self.thread = start_in_thread(self.db_path, port)
        self.port = self.server.server_address[1]

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()

    def tearDown(self):
        self.stop_server()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def client(self, **kw):
        kw.setdefault("timeout", 2.0)
        kw.setdefault("backoff_s", 0.01)
        return ImportClient("127.0.0.1", self.port, **kw)

    def rows(self):
        return db.all_records(self.db_path)

    def raw_post(self, records, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2.0)
        try:
            conn.request("POST", "/v1/imports", body=json.dumps({"records": records}),
                         headers={"Content-Type": "application/json", **(headers or {})})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read() or b"{}"), {k.lower(): v for k, v in resp.getheaders()}
        finally:
            conn.close()
