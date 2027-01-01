"""Quick or full underwrite for one address. Chains comps, rehab and (full) buyers, then posts to the record.

    python Skills/sales/underwrite/scripts/underwrite.py "123 Main St, Tampa, FL 33604" --mode quick
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
for _parent in SKILL.parents:
    if (_parent / "clients" / "datasift_account.py").is_file():
        sys.path.insert(0, str(_parent / "clients"))
        break

import deal_packet  # noqa: E402
import skill_gate  # noqa: E402
from buyer_list import PAID_CAP, comp_buyers, merge_comp_buyers  # noqa: E402
from buyer_list import build as build_buyers  # noqa: E402
from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402

# Comps and rehab are required steps, each its own assigned skill. Offer math is a library.
REQUIRED = ("real-estate-comping", "rehab-estimator")


class StepBlocked(CRMError):
    """A required step is switched off or not assigned. Nothing after it runs."""


def _sibling(skill: str, script: str):
    _require(skill)
    path = SKILL.parent / skill / "scripts" / script
    spec = importlib.util.spec_from_file_location(f"uw_{script[:-3]}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _require(skill: str) -> None:
    """A cached result from a step this agent may no longer run is not used either."""
    reason = skill_gate.blocked(skill, SKILL.parent)
    if reason:
        raise StepBlocked(f"Underwrite needs {skill}, but {reason}. Nothing was run.")


def _comps(address: str, spend: bool, packet: dict) -> dict:
    _require("real-estate-comping")
    if packet.get("comps"):
        return {**packet["comps"], "from_cache": True}
    if not spend:
        raise CRMError("No comps for this address in the last 6 hours, and opening comps needs property usage.")
    result = _sibling("real-estate-comping", "comps.py").run_safely(
        address, post_note=False, commit_map=True, commit_note=False,
    )
    deal_packet.save(address, "comps", result)
    return result


def _price_revision(price_book_overrides: dict | None) -> str:
    return _sibling("rehab-estimator", "price_book.py").revision(price_book_overrides)


def _rehab(address: str, spend: bool, packet: dict, arv: float | None, price_book_overrides: dict | None) -> dict:
    _require("rehab-estimator")
    cached = packet.get("rehab")
    # A rehab priced on an older book (or before the price book existed) is estimated again.
    if cached and cached.get("price_revision") == _price_revision(price_book_overrides):
        return {**cached, "from_cache": True}
    result = _sibling("rehab-estimator", "rehab.py").run_safely(
        address, commit_map=spend, commit_note=False, post_note=False, arv=arv,
        price_book_overrides=price_book_overrides,
    )
    deal_packet.save(address, "rehab", result)
    return result


def _write(label: str, fn) -> dict:
    try:
        got = fn()
    except (CRMError, DataSiftAuthError) as exc:
        return {"ok": False, "what": label, "error": str(exc)}
    return {"ok": True, "what": label, "result": got}


def digest(out: dict) -> str:
    return out["board_note"] + ("\n\n" + "\n".join(out["write_lines"]) if out.get("write_lines") else "")


def run_safely(address: str, *, mode: str = "quick", arv: float | None = None, post: bool = False,
               spend_usage: bool = True, buyers: bool = True, agent: str = "Roma", refresh: bool = False,
               price_book_overrides: dict | None = None) -> dict:
    address = (address or "").strip()
    mode = "full" if str(mode or "").strip().lower() == "full" else "quick"
    if not address:
        return {"ok": False, "exit_code": 1, "error": "Pass an address."}
    try:
        # Every required step is checked before any of them runs or spends.
        for skill in REQUIRED:
            _require(skill)
        packet = {} if refresh else deal_packet.load(address)
        comps = _comps(address, spend_usage, packet)
        if comps.get("ok") is False:
            return {"ok": False, "exit_code": comps.get("exit_code") or 1, "step": "comps",
                    "error": comps.get("detail") or comps.get("error") or "Comps did not run.", "fix": comps.get("fix")}
        wrong = _wrong_property(address, "comps", comps)
        if wrong:
            return wrong
        comp_arv = deal_packet._anchor(comps.get("arv"))
        rehab = _rehab(address, spend_usage, packet, arv or comp_arv, price_book_overrides)
        if rehab.get("ok") is False:
            return {"ok": False, "exit_code": rehab.get("exit_code") or 1, "step": "rehab",
                    "error": rehab.get("detail") or rehab.get("error") or "Rehab did not run.", "fix": rehab.get("fix")}
        wrong = _wrong_property(address, "rehab", rehab)
        if wrong:
            return wrong
        numbers = deal_packet.offer(comps, rehab, arv=arv)
        subject = comps.get("subject") or {}
        buyer_list = None
        notes: list[str] = []
        if mode == "full" and buyers:
            zip_code, county, state = subject.get("zip"), subject.get("county"), subject.get("state")
            if zip_code and county and state:
                try:
                    buyer_list = build_buyers(
                        Account(), zip_code=str(zip_code), county=str(county).replace(" County", ""),
                        state=str(state), types=["sfr"], paid_cap=PAID_CAP if spend_usage else 0,
                    )
                except (CRMError, DataSiftAuthError) as exc:
                    notes.append(f"Buyer list skipped: {exc}")
            else:
                notes.append("Buyer list skipped: comps did not return the ZIP, county and state.")
            buyer_list = _with_comp_buyers(buyer_list, comps, str(state or ""))
        crm_uuid, id_note = _record_id(address, comps, rehab)
        if id_note:
            notes.append(id_note)
        label = subject.get("formatted") or address
        pdf_name = None
        pdf_bytes = None
        if mode == "full":
            pdf_name = f"Underwrite {deal_packet.key(address)} {date.today().isoformat()}.pdf"
            with tempfile.TemporaryDirectory() as tmp:
                path = deal_packet.render_pdf(Path(tmp) / pdf_name, address=label, mode=mode, numbers=numbers,
                                              comps=comps, rehab=rehab, buyers=buyer_list, agent=agent)
                pdf_bytes = path.read_bytes()
                board_note = deal_packet.note(label, mode, numbers, buyer_list, agent=agent, pdf_name=pdf_name)
                writes, board_note = _post(crm_uuid, post, mode, numbers, board_note, path, pdf_name)
        else:
            board_note = deal_packet.note(label, mode, numbers, buyer_list, agent=agent)
            writes, board_note = _post(crm_uuid, post, mode, numbers, board_note, None, None)
        out = {
            "ok": True, "exit_code": 0, "mode": mode, "address": label, "crm_uuid": crm_uuid,
            "offer": _offer(mode, numbers),
            "numbers": numbers,
            "comps_from_cache": bool(comps.get("from_cache")), "rehab_from_cache": bool(rehab.get("from_cache")),
            "price_revision": rehab.get("price_revision"),
            "usage_charged": comps.get("charged"),
            "buyers": ({"summary": buyer_list["summary"], "top": buyer_list["buyers"][:5],
                        "paid_opens": buyer_list["paid_opens"]} if buyer_list else None),
            "writes": writes,
            "posted_to_record": bool(writes) and all(w["ok"] for w in writes),
            "board_note": board_note,
            "notes": notes,
        }
        out["write_lines"] = [id_note] if id_note else _write_lines(crm_uuid, post, writes)
        out["_attach_text"] = digest(out)
        if pdf_bytes:
            out["_attach_files"] = [{"name": pdf_name, "content_b64": base64.b64encode(pdf_bytes).decode("ascii")}]
        out["note"] = (
            "Reply in exactly two sentences. First: offer.label and offer.amount, plus 'from the SiftMap estimate' when arv_source is estimate. "
            "Second: 'It’s on the record', or 'It is not on the record' with the reason from write_lines (for example not in the DataSift account, add the record first), "
            "or 'The <part> failed; the rest is on the record'. Write results come only from writes. Don't use the words saved, posted or added. "
            "Do not describe the math or retype the block; the note already says a person walks the property."
        )
        return out
    except StepBlocked as exc:
        return {"ok": False, "exit_code": 1, "blocked": True, "error": str(exc)}
    except DataSiftAuthError as exc:
        return {"ok": False, "exit_code": 2, "error": str(exc), "fix": "Set DATASIFT_API_KEY in .env or Fly secrets."}
    except (CRMError, KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "exit_code": 1, "error": f"{type(exc).__name__}: {exc}"}


def _wrong_property(address: str, step: str, result: dict) -> dict | None:
    if deal_packet.subject_check(address, result) != "conflict":
        return None
    found = deal_packet._subject_address(result) or "another property"
    return {"ok": False, "exit_code": 1, "step": step,
            "error": f"{step.capitalize()} came back for {found}, not {address}. Nothing was calculated or posted.",
            "fix": "Send the full address with unit, city, state and ZIP."}


def _record_id(address: str, comps: dict, rehab: dict) -> tuple[str | None, str]:
    """The CRM ID only when every part that supplied one resolved to this exact property and they agree."""
    ids = set()
    for part in (comps, rehab):
        part_id = deal_packet.entry_crm_id(part)
        if not part_id:
            continue
        if not deal_packet.subject_matches(address, part):
            return None, "Not posted: the record found did not confirm this exact address."
        ids.add(part_id)
    if len(ids) > 1:
        return None, "Not posted: comps and rehab matched two different records."
    return (ids.pop() if ids else None), ""


def _with_comp_buyers(buyer_list: dict | None, comps: dict, state: str) -> dict | None:
    """Investors who bought the comps go first in the list, flagged, even outside the ZIP or window."""
    comp_raw = comp_buyers(comps)
    if not comp_raw:
        return buyer_list
    base = buyer_list or {"zip": None, "window": "buyers of the comps", "buyers": [], "summary": {}, "paid_opens": 0}
    merged = merge_comp_buyers(base["buyers"], comp_raw, now=datetime.now(timezone.utc), state=state)
    count = sum(1 for b in merged if b.get("bought_comp"))
    return {**base, "buyers": merged, "summary": {**base["summary"], "comp_buyers": count}}


def _offer(mode: str, numbers: dict) -> dict:
    full = numbers.get("full") or {}
    if mode == "full" and full.get("wholesale_mao") is not None:
        return {"label": "Wholesale MAO", "amount": full["wholesale_mao"]}
    return {"label": "Rough MAO", "amount": numbers.get("rough_mao")}


def _post(crm_uuid, post: bool, mode: str, numbers: dict, board_note: str, pdf: Path | None,
          pdf_name) -> tuple[list[dict], str]:
    """Write the PDF, note and tags. The note says the PDF is on Documents only if that upload worked."""
    if not post or not crm_uuid:
        return [], board_note
    account = Account()
    writes = []
    if pdf is not None:
        upload = _write("PDF on Documents", lambda: account.upload_document(crm_uuid, str(pdf), pdf_name, commit=True))
        writes.append(upload)
        if not upload["ok"]:
            board_note = board_note.replace(
                f"Report: {pdf_name} on Documents.",
                "Report: the PDF did not upload to Documents. The offer note and tags are on the record.",
            )
    writes.append(_write("message board note", lambda: account.add_note(crm_uuid, board_note, commit=True)))
    writes.append(_write("tags " + ", ".join(deal_packet.tags(mode, numbers)),
                         lambda: account.add_tag([crm_uuid], deal_packet.tags(mode, numbers), commit=True)))
    return writes, board_note


def _write_lines(crm_uuid, post: bool, writes: list[dict]) -> list[str]:
    if not crm_uuid:
        return ["Not in the DataSift account, so nothing was posted. Add the record first to save it there."]
    if not post:
        return ["Not posted to the record."]
    return [f"{'Posted' if w['ok'] else 'Failed'}: {w['what']}" + ("" if w["ok"] else f" ({w['error']})") for w in writes]


def main() -> int:
    parser = argparse.ArgumentParser(description="Underwrite one address")
    parser.add_argument("address")
    parser.add_argument("--mode", default="quick", choices=["quick", "full"])
    parser.add_argument("--arv", type=float)
    parser.add_argument("--post", action="store_true", help="Write the note, tags and PDF to the record")
    parser.add_argument("--no-buyers", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.address, mode=args.mode, arv=args.arv, post=args.post, buyers=not args.no_buyers)
    result.pop("_attach_files", None)
    print(json.dumps(result, indent=2, default=str) if args.json else result.get("_attach_text") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
