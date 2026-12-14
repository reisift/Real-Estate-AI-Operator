"""Knox County tax roll. Open API, no login.

https://knox-tn.mygovonline.com/api/v2
County tax only. The city bills its own.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

KNOX_API_BASE = "https://knox-tn.mygovonline.com/api/v2"
REQUEST_TIMEOUT = 15


def _normalize_parcel_id(raw: str) -> str:
    """KGIS prints 048DE099. The tax API wants 048DE-099."""
    raw = (raw or "").strip()
    if not raw or "-" in raw:
        return raw
    match = re.match(r"^(\d{3}[A-Z]{0,2})(\d{2,5})$", raw)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
    return raw


def _get(url: str):
    req = urllib.request.Request(url, headers={"accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        return None
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None


def _parse_delinquency(bills: list) -> dict:
    amount = 0.0
    years: list[str] = []
    for bill in bills or []:
        due = bill.get("due") or 0
        if bill.get("delinquent") and not bill.get("paid", True) and due > 0:
            amount += due
            year = str(bill.get("taxYear") or "").strip()
            if year:
                years.append(year)
    return {
        "delinquent_amount": round(amount, 2),
        "delinquent_years": len(years),
        "delinquent_year_list": sorted(set(years)),
    }


def _knox_lookup_by_parcel(parcel_id: str, base: str = KNOX_API_BASE) -> dict | None:
    """Bills for one county tax account. None when the account cannot be read."""
    normalized = _normalize_parcel_id(parcel_id) if base == KNOX_API_BASE else str(parcel_id or "").strip()
    if not normalized:
        return None
    url = f"{base}/due/PPT/{urllib.parse.quote(normalized)}?detail_level=public"
    data = _get(url)
    if not data:
        return None
    ppt = (data.get("due") or {}).get("PPT") or {}
    result = _parse_delinquency(ppt.get("bills") or [])
    parcels = ppt.get("parcels") or []
    if parcels:
        parcel = parcels[0]
        if parcel.get("latitude") is not None:
            result["latitude"] = str(parcel["latitude"])
        if parcel.get("longitude") is not None:
            result["longitude"] = str(parcel["longitude"])
    return result


def _knox_parcel_address(parcel_id: str) -> dict | None:
    """Street and owner for a Knox parcel id."""
    normalized = _normalize_parcel_id(parcel_id)
    if not normalized:
        return None
    url = f"{KNOX_API_BASE}/parcels/{urllib.parse.quote(normalized)}?detail_level=public&start=0&length=1"
    data = _get(url)
    if not data:
        return None
    parcels = data.get("parcels") or []
    if not parcels:
        return None
    parcel = parcels[0]
    address = str(parcel.get("parcel_address") or "").strip()
    owner = str(parcel.get("owner") or "").strip()
    return {"address": address or None, "owner": owner or None}
