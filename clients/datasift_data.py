"""DataSift data helpers. API key only.

Two places a property can live:

  the account   the records page. Look here first. Free.
  SiftMap       nationwide. A search or an add spends property usage.

  python clients/datasift_data.py in-account --address "110 Hawkins Rd"
  python clients/datasift_data.py record-count
  python clients/datasift_data.py calls --day 2026-12-09
  python clients/datasift_data.py add-one --street "110 Hawkins Rd" --city "Knoxville" --state TN --zip 37920
  python clients/datasift_data.py add-bulk --ids 102752166,102752167

Adds return the body and write nothing until --commit. A bulk add quotes first.
Routes are the published spec, pulled 2026-12-09.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from datasift_account import Account
from datasift_auth import DataSiftAuthError
from datasift_crm import CRMClient, CRMError

PORTAL_URL = "https://developers.datasift.ai/"
ET = ZoneInfo("America/New_York")

CREATE_PATH = "/api/internal/property/"
QUOTE_PATH = "/properties/add-properties/quote/"
ADD_PATH = "/properties/add-properties/"
SEARCH_PATH = "/properties/search/"
DETAIL_PATH = "/properties/detail/{property_id}/"
LOG_PATH = "/api/internal/property/logs/"

# Event names the KPI pull already counts. A guessed name is ignored by the log.
CALL_MADE = "owner.call.made"


def property_body(
    *,
    street: str,
    city: str,
    state: str,
    postal_code: str,
    first_name: str = "",
    last_name: str = "",
    lists: str = "",
    tags: list[str] | None = None,
) -> dict:
    """One record for POST /api/internal/property/. Owner is required. A company is last name only."""
    address = {"street": street, "city": city, "state": state, "postal_code": postal_code}
    owner: dict[str, Any] = {"address": dict(address)}
    first, last = first_name.strip(), last_name.strip()
    if first:
        owner["first_name"] = first
        if last:
            owner["last_name"] = last
    elif last:
        owner["company"] = last
    body: dict[str, Any] = {"address": address, "owner": owner}
    if lists:
        body["lists"] = lists
    if tags:
        body["tags"] = tags
    return body


def add_one_plan(body: dict) -> dict:
    return {"commit": False, "method": "POST", "path": CREATE_PATH, "body": body}


def add_bulk_plan(ids: list[str], *, lists: list[str] | None = None, tags: list[str] | None = None) -> dict:
    quote = {"ids": ids}
    add = {"ids": ids, "lists": lists or [], "tags": tags or [], "replace_owners": False}
    return {
        "commit": False,
        "quote": {"method": "POST", "path": "https://map.reisift.io" + QUOTE_PATH, "body": quote},
        "add": {"method": "POST", "path": "https://map.reisift.io" + ADD_PATH, "body": add},
    }


def _slim(row: dict) -> dict:
    address = row.get("address")
    if isinstance(address, dict):
        address = " ".join(
            str(address.get(key) or "")
            for key in ("street", "city", "state", "postal_code")
        ).strip()
    return {"uuid": row.get("uuid") or row.get("id"), "address": address or row.get("full_address")}


class Data:
    def __init__(self) -> None:
        self.crm = CRMClient()
        self.account = Account()

    def in_account(self, address: str) -> dict:
        rows = self.crm.autocomplete(address)
        hits = [_slim(row) for row in rows[:10] if isinstance(row, dict)]
        if hits:
            return {"where": "account", "results": hits}
        return {
            "where": "not_in_account",
            "results": [],
            "siftmap": "Not on the records page. siftmap-search spends property usage.",
        }

    def record_count(self) -> dict:
        payload = self.crm._request(CREATE_PATH, params={"limit": 1, "offset": 0})
        return {"count": payload.get("count")}

    def calls(self, day: str) -> dict:
        start = datetime.combine(datetime.fromisoformat(day).date(), time.min, ET)
        end = datetime.combine(datetime.fromisoformat(day).date(), time.max, ET)
        must = {
            "timestamp": [
                start.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"),
                end.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ],
            "any_event_type": CALL_MADE,
        }
        payload = self.crm._request(LOG_PATH, params={"query": json.dumps({"must": must}), "limit": 100})
        rows = payload.get("results") or payload.get("data") or []
        return {"day": day, "event": CALL_MADE, "page": len(rows), "count": payload.get("count", len(rows))}

    def siftmap_search(self, body: dict) -> dict:
        return self.account._map(SEARCH_PATH, method="POST", body=body)

    def siftmap_detail(self, property_id: str) -> dict:
        return self.account._map(DETAIL_PATH.format(property_id=property_id))

    def add_one(self, body: dict, *, commit: bool) -> dict:
        plan = add_one_plan(body)
        if not commit:
            return plan
        return self.crm._request(CREATE_PATH, method="POST", body=body)

    def add_bulk(self, ids: list[str], *, lists: list[str] | None = None, tags: list[str] | None = None, commit: bool) -> dict:
        plan = add_bulk_plan(ids, lists=lists, tags=tags)
        if not commit:
            return plan
        quote = self.account._map(QUOTE_PATH, method="POST", body=plan["quote"]["body"])
        added = self.account._map(ADD_PATH, method="POST", body=plan["add"]["body"])
        return {"commit": True, "quote": quote, "add": added}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DataSift data helpers. Records page first, then SiftMap.")
    parser.add_argument(
        "action",
        choices=["in-account", "record-count", "calls", "siftmap-search", "siftmap-detail", "add-one", "add-bulk"],
    )
    parser.add_argument("--commit", action="store_true")
    parser.add_argument("--address")
    parser.add_argument("--day", help="YYYY-MM-DD, America/New_York. Default today.")
    parser.add_argument("--street")
    parser.add_argument("--city")
    parser.add_argument("--state")
    parser.add_argument("--zip")
    parser.add_argument("--first")
    parser.add_argument("--last")
    parser.add_argument("--lists", help="List titles, comma-separated")
    parser.add_argument("--tags", help="Tag titles, comma-separated")
    parser.add_argument("--ids", help="SiftMap property ids, comma-separated")
    parser.add_argument("--id", help="One SiftMap property id")
    parser.add_argument("--search", help="JSON body for POST /properties/search/")
    args = parser.parse_args(argv)
    try:
        data = Data()
        if args.action == "in-account":
            result = data.in_account(args.address or "")
        elif args.action == "record-count":
            result = data.record_count()
        elif args.action == "calls":
            day = args.day or datetime.now(ET).date().isoformat()
            result = data.calls(day)
        elif args.action == "siftmap-search":
            result = data.siftmap_search(json.loads(args.search or "{}"))
        elif args.action == "siftmap-detail":
            result = data.siftmap_detail(args.id or "")
        elif args.action == "add-one":
            tags = [part.strip() for part in (args.tags or "").split(",") if part.strip()]
            result = data.add_one(
                property_body(
                    street=args.street or "",
                    city=args.city or "",
                    state=args.state or "",
                    postal_code=args.zip or "",
                    first_name=args.first or "",
                    last_name=args.last or "",
                    lists=args.lists or "",
                    tags=tags,
                ),
                commit=args.commit,
            )
        else:
            ids = [part.strip() for part in (args.ids or "").split(",") if part.strip()]
            lists = [part.strip() for part in (args.lists or "").split(",") if part.strip()]
            tags = [part.strip() for part in (args.tags or "").split(",") if part.strip()]
            result = data.add_bulk(ids, lists=lists, tags=tags, commit=args.commit)
    except (DataSiftAuthError, CRMError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "portal": PORTAL_URL}))
        return 2 if isinstance(exc, DataSiftAuthError) else 1
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
