"""
datasift_crm.py — read-only client for the DataSift CRM (apiv2.reisift.io).

Canonical reference: reference/datasift-api.md -> https://developers.datasift.ai/apis/datasift
(always verify endpoints there before changing anything here).

Read methods:
  - autocomplete         GET  /api/internal/property/autocomplete/?address=   (records-page address lookup)
  - search_by_address    POST /api/internal/property/ + x-http-method-override: GET
  - get_record           GET  /api/internal/property/{uuid}/
  - get_messages         GET  /api/internal/property/{uuid}/message/
  - get_custom_fields    GET  /api/internal/property/{uuid}/custom-field/
  - get_custom_field_schema  GET /api/internal/custom-fields/
  - get_cards            GET  /api/internal/siftline/property/{uuid}/card/
  - get_activity_log     GET  /api/internal/property/{uuid}/logs/
  - get_tasks            GET  /api/internal/task/?property={uuid}

Every call goes through _request(), which applies human pacing (Throttle) and
turns 401s into DataSiftAuthError.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from datasift_auth import BASE_URLS, DataSiftAuthError, get_headers
from throttle import DEFAULT_THROTTLE, Throttle


class CRMError(RuntimeError):
    pass


_MOTIVATION_HIGH = [
    "need to sell", "needs to sell", "motivated", "behind on", "foreclosure",
    "divorce", "inherited", "can't afford", "cant afford", "vacant", "tired landlord",
    "estate", "probate", "ready to sell", "willing to hear", "make me an offer",
]
_MOTIVATION_LOW = [
    "not interested", "don't want to sell", "dont want to sell", "not selling",
    "happy here", "no thanks", "already sold", "off market",
]

_ROOF_GOOD = ["new roof", "roof replaced", "replaced the roof", "brand new roof"]
_ROOF_BAD = ["needs roof", "bad roof", "roof leak", "roof leaking", "needs a new roof", "roof is shot"]
_HVAC_GOOD = ["new ac", "new hvac", "new unit", "new air conditioner", "ac is new", "hvac replaced"]
_HVAC_BAD = ["no ac", "ac broken", "hvac broken", "needs ac", "needs hvac", "ac doesn't work", "ac doesnt work"]
_WH_GOOD = ["new water heater", "water heater replaced"]
_WH_BAD = ["water heater broken", "no hot water"]
_PLUMBING_BAD = ["plumbing issues", "pipes leak", "pipe leak", "needs plumbing", "plumbing problems"]
_ELECTRICAL_BAD = ["electrical issues", "wiring issues", "needs electrical", "outdated electrical", "knob and tube"]


class CRMClient:
    def __init__(self, throttle: Optional[Throttle] = None):
        self._base = BASE_URLS["api"]
        self._throttle = throttle if throttle is not None else DEFAULT_THROTTLE

    # ---------- low-level ----------

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        body: Optional[dict] = None,
        params: Optional[dict] = None,
        method_override: Optional[str] = None,
        timeout: float = 20.0,
    ) -> dict:
        self._throttle.wait()

        url = self._base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)

        content_type = "application/json" if body is not None else None
        headers = get_headers(content_type=content_type, method_override=method_override)
        data = json.dumps(body).encode() if body is not None else None

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            body_txt = e.read().decode("utf-8", "replace")[:400]
            if e.code == 401:
                raise DataSiftAuthError(f"DataSift rejected the API key on {method} {path}. {body_txt}") from e
            raise CRMError(f"HTTP {e.code} on {method} {path}: {body_txt}") from e
        except urllib.error.URLError as e:
            raise CRMError(f"Network error on {method} {path}: {e}") from e

    # ---------- search ----------

    def autocomplete(self, address: str) -> list[dict]:
        """Records-page address autocomplete: properties already in the account whose
        address starts with the typed fragment. Literal prefix match on the stored
        address ("110 Hawkins Rd ..."), so "Road" won't match "Rd"."""
        resp = self._request("/api/internal/property/autocomplete/", params={"address": address})
        return resp.get("results") or resp.get("data") or []

    def search_by_address(
        self,
        address_prefix: str,
        *,
        limit: int = 10,
        offset: int = 0,
        ordering: str = "-list_count",
        property_type: str = "clean",
    ) -> list[dict]:
        """Search CRM properties by an address prefix (POST-as-GET filter DSL)."""
        body = {
            "limit": limit,
            "offset": offset,
            "ordering": ordering,
            "query": {
                "must": {
                    "property_type": property_type,
                    "search": f"address_prefix:{address_prefix}",
                }
            },
        }
        resp = self._request(
            "/api/internal/property/",
            method="POST",
            body=body,
            method_override="GET",
        )
        return resp.get("results") or resp.get("data") or []

    @staticmethod
    def pick_best(results: list[dict]) -> dict:
        """Duplicate resolution: prefer a record with a non-null status (actively managed lead)."""
        with_status = [r for r in results if r.get("status")]
        return with_status[0] if with_status else results[0]

    # ---------- record / messages / custom fields ----------

    def get_record(self, uuid: str) -> dict:
        return self._request(f"/api/internal/property/{uuid}/")

    def get_messages(self, uuid: str, *, limit: int = 999) -> list[dict]:
        """Message board (call notes), newest first."""
        resp = self._request(
            f"/api/internal/property/{uuid}/message/",
            params={"limit": limit, "offset": 0, "ordering": "-created"},
        )
        return resp.get("results", [])

    def get_custom_fields(self, uuid: str) -> list[dict]:
        """Custom field values. For field_type='select', value is the option UUID — use resolve_custom_field_value()."""
        resp = self._request(
            f"/api/internal/property/{uuid}/custom-field/",
            params={"limit": 1000, "offset": 0},
        )
        return resp.get("results", [])

    def get_custom_field_schema(self) -> list[dict]:
        """All custom field definitions on the account (cached per client)."""
        if getattr(self, "_cf_schema_cache", None) is None:
            resp = self._request("/api/internal/custom-fields/", params={"limit": 500})
            self._cf_schema_cache = resp.get("results", [])
        return self._cf_schema_cache

    def custom_field_option_lookup(self) -> dict:
        """{option_uuid: option_label} across every select field."""
        if getattr(self, "_cf_option_lookup", None) is None:
            lookup = {}
            for cf in self.get_custom_field_schema():
                for opt in cf.get("options") or []:
                    if opt.get("uuid") and opt.get("label"):
                        lookup[opt["uuid"]] = opt["label"]
            self._cf_option_lookup = lookup
        return self._cf_option_lookup

    def resolve_custom_field_value(self, cf_item: dict) -> str:
        cf = cf_item.get("custom_field") or {}
        value = cf_item.get("value")
        if value is None or value == "":
            return ""
        if cf.get("field_type") == "select":
            return self.custom_field_option_lookup().get(str(value), str(value))
        return str(value)

    # ---------- pipeline / activity / tasks ----------

    def get_cards(self, uuid: str) -> list[dict]:
        """SIFTline card memberships — a property can sit on several boards."""
        resp = self._request(
            f"/api/internal/siftline/property/{uuid}/card/",
            params={"limit": 100, "offset": 0},
        )
        return resp.get("results", [])

    def get_activity_log(
        self,
        uuid: str,
        *,
        event_types: Optional[list[str]] = None,
        limit: int = 100,
        max_pages: int = 5,
    ) -> list[dict]:
        """Activity log, newest first, with optional event-type filter."""
        events: list[dict] = []
        offset = 0
        for _ in range(max_pages):
            params: dict[str, Any] = {"limit": limit, "offset": offset}
            if event_types:
                params["any_event_type"] = ",".join(event_types)
            resp = self._request(f"/api/internal/property/{uuid}/logs/", params=params)
            page = resp.get("results") or resp.get("data") or []
            events.extend(page)
            if not page or len(events) >= resp.get("count", len(events)):
                break
            offset += limit
        return events

    def get_tasks(self, uuid: str, *, completed: Optional[bool] = None) -> list[dict]:
        """Tasks on a property. completed: None = both, False = open, True = done."""
        params: dict[str, Any] = {"property": uuid, "limit": 100, "offset": 0, "ordering": "-created"}
        if completed is not None:
            params["completed"] = 1 if completed else 0
        resp = self._request("/api/internal/task/", params=params)
        return resp.get("results", [])


def extract_insights_from_messages(messages: list[dict]) -> dict:
    """Scan call notes for motivation, condition, callback, listing, and title signals."""
    text = " ".join((m.get("message") or "").lower() for m in messages)

    hi_hits = [p for p in _MOTIVATION_HIGH if p in text]
    lo_hits = [p for p in _MOTIVATION_LOW if p in text]
    if lo_hits and not hi_hits:
        motivation = "low"
    elif hi_hits and not lo_hits:
        motivation = "high"
    elif hi_hits and lo_hits:
        motivation = "medium"
    else:
        motivation = "unknown"

    def scan(good_list: list[str], bad_list: list[str]) -> dict:
        bad = [b for b in bad_list if b in text]
        if bad:
            return {"condition": "needs_replacement", "notes": f"Call notes flagged: {bad}"}
        good = [g for g in good_list if g in text]
        if good:
            return {"condition": "good", "notes": f"Call notes indicated: {good}"}
        return {"condition": "unknown", "notes": ""}

    callback = None
    for window in ("noon", "morning", "evening", "afternoon"):
        if window in text:
            callback = window
            break

    listing_mentioned = any(s in text for s in [
        "has a contract", "already listed", "on market", "with a realtor", "with an agent",
        "listed it", "agent's got it",
    ])

    title_flags = [
        flag for flag in [
            "probate", "estate", "divorce", "bankruptcy", "deceased", "lis pendens",
            "foreclosure", "tax sale", "attorney", "lawyer",
        ]
        if flag in text
    ]

    return {
        "motivation_level": motivation,
        "motivation_hits": hi_hits + lo_hits,
        "capex_hints": {
            "roof": scan(_ROOF_GOOD, _ROOF_BAD),
            "hvac": scan(_HVAC_GOOD, _HVAC_BAD),
            "water_heater": scan(_WH_GOOD, _WH_BAD),
            "plumbing": scan([], _PLUMBING_BAD),
            "electrical": scan([], _ELECTRICAL_BAD),
        },
        "callback_window": callback,
        "listing_mentioned": listing_mentioned,
        "title_flags": title_flags,
    }
