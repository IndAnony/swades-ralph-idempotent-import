"""Pre-existing behaviour that must keep working (regression guard)."""
from importer.client import ImportFailed
from tests.helpers import RECORDS, ServerTestCase


class BasicImportTests(ServerTestCase):
    def test_happy_path_imports_all_records(self):
        result = self.client().import_records(RECORDS)
        self.assertEqual(result.status, 201)
        self.assertEqual(result.body, {"imported": 3})
        self.assertEqual(result.attempts, 1)
        self.assertEqual(len(self.rows()), 3)

    def test_invalid_payload_is_400_and_not_retried(self):
        with self.assertRaises(ImportFailed) as ctx:
            self.client().import_records([{"external_id": "", "name": "x", "amount_cents": 1}])
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(self.rows(), [])

    def test_crash_mid_batch_rolls_back_and_retry_succeeds(self):
        self.server.faults.crash_after_rows = 1
        result = self.client().import_records(RECORDS)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(len(self.rows()), 3)

    def test_two_distinct_imports_both_land(self):
        c = self.client()
        c.import_records(RECORDS[:2])
        c.import_records(RECORDS[2:])
        self.assertEqual([r["external_id"] for r in self.rows()], ["cust-001", "cust-002", "cust-003"])
