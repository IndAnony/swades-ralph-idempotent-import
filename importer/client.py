"""Client for the synthetic import endpoint, with retry on transport errors and 5xx."""
import http.client
import json
import time
import uuid
from dataclasses import dataclass, field

RETRYABLE_EXC = (ConnectionError, http.client.HTTPException, TimeoutError, OSError)


class ImportFailed(Exception):
    def __init__(self, status, detail):
        super().__init__(f"import failed (status={status}): {detail}")
        self.status = status
        self.detail = detail


@dataclass
class ImportResult:
    status: int
    body: dict
    attempts: int
    headers: dict = field(default_factory=dict)


class ImportClient:
    def __init__(self, host, port, timeout=2.0, max_attempts=3, backoff_s=0.05):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s

    def _post(self, path, payload, headers):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            conn.request("POST", path, body=payload,
                         headers={"Content-Type": "application/json", **headers})
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, json.loads(raw or b"{}"), {k.lower(): v for k, v in resp.getheaders()}
        finally:
            conn.close()

    def import_records(self, records):
        """Import a batch. Retries on transport errors and 5xx with exponential backoff."""
        payload = json.dumps({"records": records}).encode()
        req_headers = {"Idempotency-Key": str(uuid.uuid4())}  # same key on every retry
        last_error = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                status, body, headers = self._post("/v1/imports", payload, req_headers)
            except RETRYABLE_EXC as exc:
                last_error = repr(exc)
            else:
                if status < 400:
                    return ImportResult(status, body, attempt, headers)
                if status < 500:
                    raise ImportFailed(status, body)
                last_error = f"HTTP {status}: {body}"
            if attempt < self.max_attempts:
                time.sleep(self.backoff_s * (2 ** (attempt - 1)))
        raise ImportFailed(None, last_error)
