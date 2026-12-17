#!/usr/bin/env python3
"""
upload_to_drive.py — DataSift CRM writeback for underwriting (message board + tags).

Google Drive upload is disabled. Delivery is Slack (short reply) + DataSift message board.
Filename kept for backward-compatible agent/skill call sites.

Usage:
    python3 scripts/upload_to_drive.py <report_folder> --writeback-only
    python3 scripts/upload_to_drive.py --quick-writeback "123 Main St, Tampa FL 33604" --summary "text"

Example:
    python3 scripts/upload_to_drive.py Reports/1370-Admiral-Woodson-Clearwater --writeback-only

Behavior:
    --writeback-only / default <report_folder>
        Load underwriting_data.json → post message board summary + UNDERWRITTEN / tier tags.
        If underwriting_report.pdf exists in the folder, attach it to the Sift property Documents tab.
        Does not create Drive folders or write Report Folder custom field.
    --quick-writeback
        Post short summary + QUICK-SCREEN tag. No Drive / no PDF.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

# ─── Constants ────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCOPES = ["https://www.googleapis.com/auth/drive"]

# Shared clients live in Shared/clients/ — walk up from Underwriter/scripts
_SHARED_CLIENTS = Path(__file__).resolve().parents[3] / "Shared" / "clients"
if str(_SHARED_CLIENTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_CLIENTS))

ARTIFACTS = [
    ("underwriting_report.pdf",  "application/pdf"),
    ("underwriting_report.html", "text/html"),
    ("underwriting_data.json",   "application/json"),
    ("SUMMARY.txt",              "text/plain"),
    ("buyers.xlsx",              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
]


def load_env():
    """Load key=value pairs from .env at project root into os.environ (no overwrite)."""
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)


load_env()

# Credential path: env var wins, fall back to default location.
_CREDS_ENV = os.environ.get("GDRIVE_SERVICE_ACCOUNT_PATH", "config/gdrive_service_account.json")
CREDS_PATH = (PROJECT_ROOT / _CREDS_ENV) if not os.path.isabs(_CREDS_ENV) else Path(_CREDS_ENV)

def deals_folder_id() -> str:
    """Root Deals folder on the Acquisitions shared drive.

    Set GDRIVE_DEALS_FOLDER_ID after renaming Underwriting → Deals in Drive.
    Falls back to GDRIVE_UNDERWRITING_FOLDER_ID for backward compatibility.
    """
    return (
        os.environ.get("GDRIVE_DEALS_FOLDER_ID")
        or os.environ.get("GDRIVE_UNDERWRITING_FOLDER_ID")
        or "1q7rRc0SMndxvW86qWI0YeILAywOss94u"
    )


DEALS_FOLDER_ID = deals_folder_id()  # resolved at import; refresh via deals_folder_id() in long runs


# ─── Helpers ──────────────────────────────────────────────────────────────────

def get_drive_service():
    """Return an authenticated Drive v3 service, or None if creds aren't configured."""
    if not CREDS_PATH.exists():
        print(f"⚠ Drive creds not found at {CREDS_PATH}", file=sys.stderr)
        print("  See DRIVE_SETUP.md for one-time setup. Skipping upload.", file=sys.stderr)
        return None

    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        print("⚠ google-api-python-client not installed.", file=sys.stderr)
        print("  Run: pip install google-api-python-client google-auth --break-system-packages",
              file=sys.stderr)
        return None

    creds = service_account.Credentials.from_service_account_file(
        str(CREDS_PATH), scopes=SCOPES
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def address_from_data(report_folder: Path) -> str:
    """Extract the canonical address string from underwriting_data.json."""
    data_path = report_folder / "underwriting_data.json"
    if not data_path.exists():
        raise FileNotFoundError(f"underwriting_data.json not found in {report_folder}")
    data = json.loads(data_path.read_text())
    sp = data.get("subject_property", {})
    street = sp.get("address", "").strip()
    city = sp.get("city", "").strip()
    state = sp.get("state", "").strip()
    zipc = str(sp.get("zip", "")).strip()
    if not (street and city and state and zipc):
        raise ValueError("subject_property missing address/city/state/zip fields")
    return f"{street}, {city} {state} {zipc}"


def _normalize_address_key(addr: str) -> str:
    """Comparable key: street tokens + zip5, ignoring comma/zip+4 formatting."""
    zip5 = re.search(r"(\d{5})", addr)
    z = zip5.group(1) if zip5 else ""
    street = addr.split(",")[0].lower()
    street = re.sub(r"[^a-z0-9 ]", " ", street)
    street = " ".join(street.split())
    return f"{street}|{z}"


def _address_name_variants(address: str) -> list[str]:
    """Folder-name candidates — handles comma-before-state and zip+4 differences."""
    seen: list[str] = []

    def add(s: str) -> None:
        s = " ".join(s.split())
        if s and s not in seen:
            seen.append(s)

    add(address)
    parts = [p.strip() for p in address.split(",")]
    street = parts[0] if parts else address.strip()
    zip_match = re.search(r"(\d{5}(?:-\d{4})?)", address)
    zip_full = zip_match.group(1) if zip_match else ""
    zip5 = zip_full[:5] if zip_full else ""
    state_match = re.search(r"\b([A-Z]{2})\b", address.upper())
    state = state_match.group(1) if state_match else ""

    city = ""
    if len(parts) >= 2:
        city = re.sub(r"\b[A-Z]{2}\b", "", parts[1], flags=re.I)
        city = re.sub(r"\d{5}(-\d{4})?", "", city).strip().strip(",")

    if street and city and state and zip5:
        add(f"{street}, {city} {state} {zip5}")
        add(f"{street}, {city}, {state} {zip5}")
        if zip_full and "-" in zip_full:
            add(f"{street}, {city} {state} {zip_full}")
            add(f"{street}, {city}, {state} {zip_full}")
    return seen


def _drive_folder_id_from_url(url: str) -> Optional[str]:
    m = re.search(r"/folders/([a-zA-Z0-9_-]+)", url or "")
    return m.group(1) if m else None


def _crm_report_folder_id(address: str) -> Optional[str]:
    """If CRM already has a Report Folder URL, prefer that over creating a duplicate."""
    try:
        from crm_api import CRMClient
        from config.fcre_custom_fields import FIELD_UW__REPORT_FOLDER
    except ImportError:
        return None
    try:
        crm = CRMClient()
    except Exception:
        return None
    chosen = _resolve_property_uuid(crm, address)
    if not chosen:
        return None
    uuid = chosen.get("uuid") or chosen.get("id")
    if not uuid:
        return None
    for cf in crm.get_custom_fields(uuid):
        field = cf.get("custom_field") or {}
        if field.get("uuid") == FIELD_UW__REPORT_FOLDER:
            return _drive_folder_id_from_url(str(cf.get("value") or ""))
    return None


def find_subfolder(svc, parent_id: str, name: str) -> Optional[str]:
    """Return the id of a subfolder with `name` inside `parent_id`, or None."""
    # Escape single quotes in the folder name for the query
    safe_name = name.replace("'", "\\'")
    query = (
        f"name = '{safe_name}' "
        f"and mimeType = 'application/vnd.google-apps.folder' "
        f"and '{parent_id}' in parents "
        f"and trashed = false"
    )
    resp = svc.files().list(
        q=query,
        fields="files(id, name)",
        supportsAllDrives=True,
        includeItemsFromAllDrives=True,
    ).execute()
    files = resp.get("files", [])
    return files[0]["id"] if files else None


def _subfolder_artifact_score(svc, folder_id: str) -> int:
    """How many report artifacts already live in this folder."""
    kids = svc.files().list(
        q=f"'{folder_id}' in parents and trashed=false",
        fields="files(name)",
        supportsAllDrives=True,
        includeItemsFromAllDrives=True,
    ).execute().get("files", [])
    names = {a[0] for a in ARTIFACTS}
    return sum(1 for k in kids if k.get("name") in names)


def find_subfolder_for_address(svc, parent_id: str, address: str) -> Optional[str]:
    """Find an existing deal subfolder, tolerating address formatting differences."""
    target_key = _normalize_address_key(address)
    candidates: dict[str, str] = {}  # id -> name

    for name in _address_name_variants(address):
        found = find_subfolder(svc, parent_id, name)
        if found:
            candidates[found] = name

    # Fallback: street prefix search, then compare normalized keys.
    street = address.split(",")[0].strip()
    if street:
        safe_street = street.replace("'", "\\'")
        query = (
            f"mimeType = 'application/vnd.google-apps.folder' "
            f"and '{parent_id}' in parents "
            f"and trashed = false "
            f"and name contains '{safe_street}'"
        )
        resp = svc.files().list(
            q=query,
            fields="files(id, name)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        for f in resp.get("files", []):
            if _normalize_address_key(f.get("name", "")) == target_key:
                candidates[f["id"]] = f.get("name", "")

    if not candidates:
        return None
    if len(candidates) == 1:
        return next(iter(candidates))

    # Same property, different formatting — prefer the folder that already has reports.
    best_id, best_score = None, -1
    for fid in candidates:
        score = _subfolder_artifact_score(svc, fid)
        if score > best_score:
            best_score, best_id = score, fid
    return best_id


def create_subfolder(svc, parent_id: str, name: str) -> str:
    """Create a subfolder with `name` inside `parent_id` and return its id."""
    body = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    folder = svc.files().create(
        body=body, fields="id", supportsAllDrives=True
    ).execute()
    return folder["id"]


def find_file(svc, parent_id: str, name: str) -> Optional[str]:
    """Return the id of a file with `name` inside `parent_id`, or None."""
    safe_name = name.replace("'", "\\'")
    query = (
        f"name = '{safe_name}' "
        f"and '{parent_id}' in parents "
        f"and trashed = false"
    )
    resp = svc.files().list(
        q=query,
        fields="files(id, name)",
        supportsAllDrives=True,
        includeItemsFromAllDrives=True,
    ).execute()
    files = resp.get("files", [])
    return files[0]["id"] if files else None


def upload_file(svc, parent_id: str, local_path: Path, mime_type: str) -> str:
    """
    Upload (or overwrite) `local_path` into `parent_id`.
    Returns the file id.
    """
    from googleapiclient.http import MediaFileUpload

    name = local_path.name
    media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=False)

    existing_id = find_file(svc, parent_id, name)
    if existing_id:
        # Overwrite content, keep the same file id
        svc.files().update(
            fileId=existing_id,
            media_body=media,
            supportsAllDrives=True,
        ).execute()
        return existing_id
    else:
        body = {"name": name, "parents": [parent_id]}
        f = svc.files().create(
            body=body,
            media_body=media,
            fields="id",
            supportsAllDrives=True,
        ).execute()
        return f["id"]


# ─── CRM writeback ────────────────────────────────────────────────────────────

# Writeback posts to DataSift on a completed underwrite:
#   1. Message board post → exec summary (ARV/rehab/offer ladder/tier)
#   2. Tags               → "UNDERWRITTEN" + tier tag ("UW-HOT|WARM|COLD")
# Report Folder / Drive URL custom field is skipped (Google Drive disabled).
# Soft-fail: a failure on one does not block the others.
# Dry-run: DATASIFT_WRITEBACK_DRY_RUN=1

_WRITEBACK_DRY_RUN = os.environ.get("DATASIFT_WRITEBACK_DRY_RUN", "").strip() in ("1", "true", "yes")


def _fmt_money(n) -> str:
    try:
        return f"${int(n):,}"
    except (TypeError, ValueError):
        return "$—"


def _resolve_offer_tier(deal: dict) -> tuple[str, str]:
    """Return (tag, human_label) based on the Target Offer card's flip net.

    Thresholds (net profit at Target Offer / Recommended scenario):
      >= $50K    → UW-HOT   (priority call)
      $30K–$50K  → UW-WARM  (worth working)
      < $30K     → UW-COLD  (thin / pass unless creative)
    """
    snapshot = (deal or {}).get("deal_snapshot") or {}
    target_card = snapshot.get("target") or {}
    try:
        flip_net = int(target_card.get("flip_net") or 0)
    except (TypeError, ValueError):
        flip_net = 0

    if flip_net >= 50000:
        return "UW-HOT", "HOT"
    if flip_net >= 30000:
        return "UW-WARM", "WARM"
    return "UW-COLD", "COLD"


def build_writeback_message(deal: dict, folder_url: str, *, tier_label: str = "") -> str:
    """Format the CRM message-board post summarizing the underwrite.

    Pulls from deal["deal_snapshot"], deal["offer_ladder"],
    deal["wholesale_exit_summary"], deal["arv_calculation"],
    deal["rehab_scenario_matrix"]. Any missing field is rendered as "—".
    """
    arv_c    = (deal or {}).get("arv_calculation") or {}
    snap     = (deal or {}).get("deal_snapshot") or {}
    ladder   = (deal or {}).get("offer_ladder") or {}
    ws_exit  = (deal or {}).get("wholesale_exit_summary") or {}
    mat      = (deal or {}).get("rehab_scenario_matrix") or {}
    offer    = (deal or {}).get("offer_analysis") or {}

    arv           = arv_c.get("final_arv") or snap.get("arv")
    as_is_val     = arv_c.get("as_is_value")
    market_ceil   = ws_exit.get("market_ceiling") or snap.get("wholesale_low")
    recommended   = ws_exit.get("recommended_scenario") or ladder.get("recommended_scenario") or "likely"
    rehab_card    = mat.get(recommended) or {}
    rehab_cost    = rehab_card.get("buffered_cost") or snap.get("rehab_assumed")
    ws_exit_price = (ws_exit.get("recommended_exit") or {}).get("price")

    encumb        = ladder.get("encumbrances") or 0
    adjusted      = ladder.get("adjusted") or {}
    # Prefer new gross-offer keys; fall back to legacy _after_debts for old reports.
    opening       = adjusted.get("aggressive_offer") or adjusted.get("aggressive_offer_after_debts") or ladder.get("opening_offer")
    target        = adjusted.get("target_offer")     or adjusted.get("target_offer_after_debts")
    walkaway      = adjusted.get("max_offer")        or adjusted.get("max_offer_after_debts")
    flip_walk     = snap.get("flip_walk_away")
    seller_net    = ladder.get("seller_net") or {}

    exit_strategy = offer.get("recommended_exit") or "wholesale_or_flip"

    target_card   = snap.get("target") or {}
    flip_net_tgt  = target_card.get("flip_net")
    flip_roi_tgt  = target_card.get("flip_roi")

    pulled_at = (deal or {}).get("meta", {}).get("last_updated", "")[:10]

    lines = [
        f"UNDERWRITING COMPLETE — {pulled_at or datetime.utcnow().date().isoformat()}",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"Tier: {tier_label or '—'}    Exit: {exit_strategy}",
        f"ARV: {_fmt_money(arv)}  |  As-Is: {_fmt_money(as_is_val)}",
        f"Rehab ({recommended}): {_fmt_money(rehab_cost)}",
        f"Market Ceiling: {_fmt_money(market_ceil)}  |  Wholesale Exit: {_fmt_money(ws_exit_price)}",
        "",
        f"OFFER LADDER (gross contract price to seller):",
        f"  Opening Offer:   {_fmt_money(opening)}",
        f"  Target Offer:    {_fmt_money(target)}",
        f"  Walk-Away:       {_fmt_money(walkaway)}",
        f"  Flip Walk-Away:  {_fmt_money(flip_walk)}",
    ]
    if encumb:
        lines += [
            "",
            f"Seller nets (after {_fmt_money(encumb)} mortgage/liens paid at closing):",
            f"  Opening:  {_fmt_money(seller_net.get('aggressive'))}",
            f"  Target:   {_fmt_money(seller_net.get('target'))}",
            f"  Walk:     {_fmt_money(seller_net.get('max'))}",
        ]
    if flip_net_tgt is not None:
        lines.append("")
        lines.append(
            f"At Target Offer — Flip Net: {_fmt_money(flip_net_tgt)} "
            f"({flip_roi_tgt}% ROI)" if flip_roi_tgt is not None
            else f"At Target Offer — Flip Net: {_fmt_money(flip_net_tgt)}"
        )
    if folder_url:
        lines.append("")
        lines.append(f"Full Report: {folder_url}")
    return "\n".join(lines)


def _resolve_property_uuid(crm, address: str) -> Optional[dict]:
    """Resolve a CRM record by address, tolerating prefix variations.

    Returns the chosen row dict (with `uuid`/`id` key) or None.
    """
    # Resolve property UUID via address search. The CRM does prefix matching
    # against a concatenated street+city+state string, so the full "street, city
    # state zip" form often returns 0 matches. Try progressively shorter prefixes:
    # full → "street, city" → street only (first 2-3 tokens).
    def _prefix_variants(addr: str) -> list[str]:
        seen = []
        variants = [addr]
        parts = addr.split(",")
        if len(parts) >= 2:
            variants.append(f"{parts[0].strip()}, {parts[1].strip().split()[0]}")
        variants.append(parts[0].strip())
        tokens = parts[0].strip().split()
        if len(tokens) >= 2:
            variants.append(" ".join(tokens[:2]))
        for v in variants:
            if v and v not in seen:
                seen.append(v)
        return seen

    rows: list = []
    for prefix in _prefix_variants(address):
        try:
            results = crm.search_by_address(prefix)
        except Exception as e:
            print(f"⚠ CRM search failed for prefix {prefix!r}: {e}", file=sys.stderr)
            continue
        candidate_rows = results if isinstance(results, list) else (
            results.get("data") or results.get("results") or []
        )
        if candidate_rows:
            rows = candidate_rows
            break

    if not rows:
        return None
    # Prefer records with a non-null status (the actively managed lead),
    # same rule as dossier.full_lookup._pick_best.
    return next((r for r in rows if r.get("status")), rows[0])


def writeback_to_crm(
    address: str,
    folder_url: str = "",
    deal: Optional[dict] = None,
    *,
    pdf_path: Optional[Path] = None,
    dry_run: Optional[bool] = None,
) -> Optional[dict]:
    """Full CRM writeback: message board + tags + optional PDF on the record.

    Google Drive / Report Folder custom field is skipped unless folder_url is
    explicitly passed (legacy). Normal Bobby runs pass folder_url="".

    When pdf_path points at underwriting_report.pdf, it is uploaded to the
    property Documents tab in DataSift.

    Each write is independently soft-failed. Returns a dict of results, or None
    if the property record itself could not be resolved.

    dry_run: True = log payloads, don't hit the API.
             None = honor DATASIFT_WRITEBACK_DRY_RUN env var (default: real writes).
    """
    if dry_run is None:
        dry_run = _WRITEBACK_DRY_RUN

    try:
        from crm_api import CRMClient
    except ImportError as e:
        print(f"⚠ CRM writeback unavailable (import failed): {e}", file=sys.stderr)
        return None

    try:
        crm = CRMClient()
    except Exception as e:
        print(f"⚠ CRM writeback skipped (auth/init failed): {e}", file=sys.stderr)
        return None

    chosen = _resolve_property_uuid(crm, address)
    if not chosen:
        print(f"⚠ CRM writeback skipped: no record found for {address}")
        return None

    property_uuid = chosen.get("uuid") or chosen.get("id")
    if not property_uuid:
        print("⚠ CRM writeback skipped: matched record has no UUID")
        return None

    results = {
        "uuid": property_uuid,
        "dry_run": dry_run,
        "custom_field": None,
        "message": None,
        "tags": None,
        "document": None,
    }

    # Legacy only: Report Folder URL when explicitly provided
    if folder_url:
        try:
            from config.fcre_custom_fields import FIELD_UW__REPORT_FOLDER
            results["custom_field"] = crm.update_custom_field(
                property_uuid, FIELD_UW__REPORT_FOLDER, folder_url, dry_run=dry_run,
            )
            print(f"  ✓ Report Folder field → {property_uuid}"
                  + ("  [dry-run]" if dry_run else ""))
        except Exception as e:
            print(f"  ⚠ Custom-field write failed: {e}", file=sys.stderr)

    # Message board + tier tags
    if deal:
        tier_tag, tier_label = _resolve_offer_tier(deal)

        msg = build_writeback_message(deal, folder_url or "", tier_label=tier_label)
        try:
            results["message"] = crm.add_message(property_uuid, msg, dry_run=dry_run)
            print(f"  ✓ Message board → {property_uuid}"
                  + ("  [dry-run]" if dry_run else ""))
        except Exception as e:
            print(f"  ⚠ Message post failed: {e}", file=sys.stderr)

        tags_to_add = ["UNDERWRITTEN", tier_tag]
        try:
            results["tags"] = crm.add_tags(property_uuid, tags_to_add, dry_run=dry_run)
            print(f"  ✓ Tags {tags_to_add} → {property_uuid}"
                  + ("  [dry-run]" if dry_run else ""))
        except Exception as e:
            print(f"  ⚠ Tag write failed: {e}", file=sys.stderr)
        print(f"✓ CRM writeback complete on {property_uuid} (tier={tier_label})")
    else:
        print("  · Message + tag writes skipped (no deal dict supplied)")
        print(f"✓ CRM writeback complete on {property_uuid}")

    # Attach PDF report to the Sift property Documents tab (full UW only)
    if pdf_path and Path(pdf_path).is_file():
        try:
            results["document"] = crm.upload_document(
                property_uuid, str(pdf_path), dry_run=dry_run,
            )
            print(f"  ✓ Document uploaded → {Path(pdf_path).name}"
                  + ("  [dry-run]" if dry_run else ""))
        except Exception as e:
            print(f"  ⚠ Document upload failed: {e}", file=sys.stderr)
    elif pdf_path:
        print(f"  · PDF skipped (not found): {pdf_path}")

    return results


def ensure_deal_folder(svc, address: str) -> tuple[str, str]:
    """Find-or-create `<address>` under Deals. Returns (subfolder_id, folder_url)."""
    parent = deals_folder_id()

    subfolder_id = find_subfolder_for_address(svc, parent, address)
    if subfolder_id:
        meta = svc.files().get(
            fileId=subfolder_id, fields="name", supportsAllDrives=True,
        ).execute()
        print(f"✓ Subfolder exists (reusing): {subfolder_id} ({meta.get('name')!r})")
    else:
        # CRM Report Folder field as fallback when Drive name search finds nothing.
        crm_folder_id = _crm_report_folder_id(address)
        if crm_folder_id:
            try:
                meta = svc.files().get(
                    fileId=crm_folder_id,
                    fields="id,name,trashed",
                    supportsAllDrives=True,
                ).execute()
                if meta.get("id") and not meta.get("trashed"):
                    subfolder_id = crm_folder_id
                    print(f"✓ Subfolder from CRM (reusing): {subfolder_id} ({meta.get('name')!r})")
            except Exception:
                pass
    if not subfolder_id:
        subfolder_id = create_subfolder(svc, parent, address)
        print(f"✓ Subfolder created: {subfolder_id}")
    url = f"https://drive.google.com/drive/folders/{subfolder_id}"
    return subfolder_id, url


def writeback_quick_screen(address: str, folder_url: str = "", summary: str = "") -> Optional[dict]:
    """Quick-screen CRM writeback: short message board post + QUICK-SCREEN tag."""
    try:
        from crm_api import CRMClient
    except ImportError as e:
        print(f"⚠ CRM writeback skipped (import): {e}", file=sys.stderr)
        return None

    try:
        crm = CRMClient()
    except Exception as e:
        print(f"⚠ CRM writeback skipped (auth/init failed): {e}", file=sys.stderr)
        return None

    dry_run = _WRITEBACK_DRY_RUN
    chosen = _resolve_property_uuid(crm, address)
    if not chosen:
        print(f"⚠ Quick writeback skipped: no CRM record for {address}")
        return None

    property_uuid = chosen.get("uuid") or chosen.get("id")
    if not property_uuid:
        return None

    pulled = datetime.utcnow().date().isoformat()
    msg = (
        f"QUICK SCREEN — {pulled}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{summary.strip()}\n\n"
        f"(Full underwrite not run — say 'underwrite {address}' for the complete report.)"
    )

    results = {"uuid": property_uuid, "dry_run": dry_run}

    try:
        crm.add_message(property_uuid, msg, dry_run=dry_run)
        print(f"  ✓ Quick screen message → {property_uuid}")
    except Exception as e:
        print(f"  ⚠ Message post failed: {e}", file=sys.stderr)

    try:
        crm.add_tags(property_uuid, ["QUICK-SCREEN"], dry_run=dry_run)
        print(f"  ✓ Tag QUICK-SCREEN → {property_uuid}")
    except Exception as e:
        print(f"  ⚠ Tag write failed: {e}", file=sys.stderr)

    return results


def writeback_drive_url_to_crm(address: str, folder_url: str) -> Optional[str]:
    """Legacy — no-op for Drive URLs. Prefer writeback_to_crm(..., deal=...)."""
    print("⚠ writeback_drive_url_to_crm is deprecated (Google Drive disabled)", file=sys.stderr)
    return None


# ─── Main ─────────────────────────────────────────────────────────────────────

def main(report_folder: Path) -> int:
    """CRM message-board writeback only (Google Drive upload disabled)."""
    if not report_folder.is_dir():
        print(f"Report folder not found: {report_folder}", file=sys.stderr)
        return 1

    address = address_from_data(report_folder)
    print(f"→ Address: {address} (CRM writeback only — Drive disabled)")

    deal = None
    data_path = report_folder / "underwriting_data.json"
    if data_path.exists():
        try:
            deal = json.loads(data_path.read_text())
        except Exception as e:
            print(f"⚠ Could not load underwriting_data.json: {e}", file=sys.stderr)

    pdf_path = report_folder / "underwriting_report.pdf"
    print("\n→ CRM writeback:")
    writeback_to_crm(
        address, "", deal=deal,
        pdf_path=pdf_path if pdf_path.is_file() else None,
    )
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--dry-run-writeback" in argv:
        os.environ["DATASIFT_WRITEBACK_DRY_RUN"] = "1"
        argv = [a for a in argv if a != "--dry-run-writeback"]

    if "--folder-only" in argv:
        print("⚠ --folder-only ignored: Google Drive is disabled. "
              "Use --quick-writeback for CRM message board.", file=sys.stderr)
        sys.exit(0)

    if "--quick-writeback" in argv:
        argv = [a for a in argv if a != "--quick-writeback"]
        summary = ""
        if "--summary" in argv:
            i = argv.index("--summary")
            if i + 1 >= len(argv):
                print("Usage: upload_to_drive.py --quick-writeback \"<address>\" --summary \"text\"",
                      file=sys.stderr)
                sys.exit(2)
            summary = argv[i + 1]
            argv = argv[:i] + argv[i + 2 :]
        if len(argv) != 1 or not summary.strip():
            print("Usage: upload_to_drive.py --quick-writeback \"<address>\" --summary \"text\" "
                  "[--dry-run-writeback]", file=sys.stderr)
            sys.exit(2)
        address = argv[0].strip()
        writeback_quick_screen(address, summary=summary)
        sys.exit(0)

    if "--writeback-only" in argv:
        argv = [a for a in argv if a != "--writeback-only"]
        if len(argv) != 1:
            print("Usage: upload_to_drive.py <report_folder> --writeback-only "
                  "[--dry-run-writeback]", file=sys.stderr)
            sys.exit(2)
        folder = Path(argv[0]).resolve()
        address = address_from_data(folder)
        data = json.loads((folder / "underwriting_data.json").read_text())
        pdf_path = folder / "underwriting_report.pdf"
        writeback_to_crm(
            address, "", deal=data,
            pdf_path=pdf_path if pdf_path.is_file() else None,
        )
        sys.exit(0)

    if len(argv) != 1:
        print("Usage: upload_to_drive.py <report_folder> [--writeback-only] [--dry-run-writeback]\n"
              "       upload_to_drive.py --quick-writeback \"<address>\" --summary \"text\"",
              file=sys.stderr)
        sys.exit(2)
    sys.exit(main(Path(argv[0]).resolve()))
