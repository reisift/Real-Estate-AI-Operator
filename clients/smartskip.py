"""SmartSkip v1, server-side only. Call submit methods only after a separate spend decision."""
from __future__ import annotations

import re
import time

from skip_provider import ProviderError, credential, fields, request

BASE = "https://api.smartskip.io/v1"
SEARCH = re.compile(r"srch_[0-9a-f]{24}")
RECORD = re.compile(r"rec_[0-9a-f]{24}")
BATCH = re.compile(r"bat_[0-9a-f]{24}")


def prepare(row):
    # Structured US addresses only for CRM jobs. client_reference is our opaque subject ID.
    data = fields(row, ("address", "city", "state", "zip", "client_reference"),
                  ("first_name", "middle_name", "last_name"))
    data["state"] = data["state"].upper()
    if not re.fullmatch("[A-Z]{2}", data["state"]) or not re.fullmatch(r"\d{5}(-\d{4})?", data["zip"]):
        raise ValueError("Supply a two-letter US state and ZIP.")
    for key, value in data.items():
        if len(value) > (255 if key in ("address", "client_reference") else 100):
            raise ValueError(f"Field too long: {key}.")
    return data


def _valid_id(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ProviderError("Missing or invalid SmartSkip ID.")
    return value


class SmartSkip:
    def __init__(self, *, transport=None):
        self.transport = transport

    def _call(self, path, *, body=None, key=None, params=None):
        headers = {"Authorization": "Bearer " + credential("SMARTSKIP_KEY"), "Accept": "application/json"}
        if body is not None:
            if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,255}", key):
                raise ValueError("Use the persisted submission key for this exact request.")
            headers["Idempotency-Key"] = key
        response = request(self.transport, "POST" if body is not None else "GET", BASE + path,
                           headers=headers, body=body, params=params, expected=202 if body is not None else 200)
        data = response.get("data")
        if not isinstance(data, dict):
            raise ProviderError("Missing SmartSkip response data.")
        return data

    def status(self):
        return self._call("/status")

    def submit(self, row, *, idempotency_key):
        body = prepare(row)
        result = self._call("/searches", body=body, key=idempotency_key)
        _valid_id(result.get("id"), SEARCH)
        if result.get("client_reference") != body["client_reference"]:
            raise ProviderError("SmartSkip reference mismatch. Reconcile before retry.")
        return result

    def search(self, search_id):
        data = self._call("/searches/" + _valid_id(search_id, SEARCH))
        if data.get("id") != search_id or data.get("status") not in ("queued", "running", "completed", "failed"):
            raise ProviderError("Unexpected search response.")
        return data

    def submit_batch(self, rows, *, idempotency_key):
        if not 1 <= len(rows) <= 100:
            raise ValueError("Submit 1 to 100 records.")
        records = [prepare(row) for row in rows]
        refs = [r["client_reference"] for r in records]
        if len(set(refs)) != len(refs):
            raise ValueError("Duplicate reference in batch.")
        data = self._call("/batches", body={"records": records}, key=idempotency_key)
        _valid_id(data.get("id"), BATCH)
        children = data.get("records")
        if (not isinstance(children, list) or not all(isinstance(r, dict) for r in children)
                or [r.get("client_reference") for r in children] != refs
                or len({_valid_id(r.get("id"), RECORD) for r in children}) != len(refs)):
            raise ProviderError("Batch receipt mismatch. Reconcile before retry.")
        return data

    def batch(self, receipt):
        """One check. Return pending immediately. Read every page of a finished batch before use."""
        batch_id = _valid_id(receipt["id"], BATCH)
        expected = [(_valid_id(row["id"], RECORD), row["client_reference"]) for row in receipt["records"]]
        if (not 1 <= len(expected) <= 100 or len({k for k, _ in expected}) != len(expected)
                or len({ref for _, ref in expected}) != len(expected)):
            raise ValueError("Missing or invalid receipt.")
        rows = []
        while True:
            if rows:
                time.sleep(0.11)
            data = self._call("/batches/" + batch_id, params={"limit": 25, "offset": len(rows)})
            if data.get("id") != batch_id or data.get("status") not in ("queued", "running", "completed"):
                raise ProviderError("Unexpected batch response.")
            if data["status"] != "completed":
                return {"id": batch_id, "status": data["status"], "progress": data.get("progress")}
            progress = data.get("progress")
            if progress is not None and (not isinstance(progress, dict) or progress.get("total") != len(expected)):
                raise ProviderError("Batch size changed. Hold all results.")
            page = data.get("records")
            if not isinstance(page, list) or not 1 <= len(page) <= 25 or "next_offset" not in data:
                raise ProviderError("Missing batch records or pagination.")
            for r in page:
                if (not isinstance(r, dict) or len(rows) >= len(expected)
                        or (r.get("id"), r.get("client_reference")) != expected[len(rows)]
                        or r.get("status") not in ("completed", "failed")):
                    raise ProviderError("Batch item mismatch. Hold all results.")
                rows.append(r)
            if data["next_offset"] is None:
                if len(rows) != len(expected):
                    raise ProviderError("Incomplete batch.")
                return {**data, "records": rows}
            if type(data["next_offset"]) is not int or data["next_offset"] != len(rows) or len(rows) >= len(expected):
                raise ProviderError("Unexpected page offset.")
