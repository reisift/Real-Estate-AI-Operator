"""A spreadsheet dropped in Dropbox, saved the same way as a county pull.

A Google Sheet is not read from Google. Download it as csv or xlsx and drop
that file in the county/list folder. Photos and PDFs are not this script.

Nothing is written until --commit. The county and the list on the command
are the confirmation.

    python src/sheet_drop.py --county Okaloosa --list Probate
    python src/sheet_drop.py --county Okaloosa --list Probate --file rows.csv
    python src/sheet_drop.py --county Okaloosa --list Probate --commit
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from clients import load_env  # noqa: E402
from columns import DATASIFT_COLUMNS  # noqa: E402

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ALIASES = {
    "address": "Property Street Address",
    "property address": "Property Street Address",
    "street": "Property Street Address",
    "street address": "Property Street Address",
    "city": "Property City",
    "state": "Property State",
    "zip": "Property ZIP Code",
    "zip code": "Property ZIP Code",
    "postal code": "Property ZIP Code",
    "first name": "Owner First Name",
    "owner first": "Owner First Name",
    "last name": "Owner Last Name",
    "owner last": "Owner Last Name",
    "mailing address": "Mailing Street Address",
    "mail address": "Mailing Street Address",
    "mailing city": "Mailing City",
    "mailing state": "Mailing State",
    "mailing zip": "Mailing ZIP Code",
    "phone": "Phone 1",
    "email": "Email 1",
    "notes": "Notes",
    "note": "Notes",
    "list": "Lists",
    "county": "County",
}
KNOWN = {name.casefold(): name for name in DATASIFT_COLUMNS}


def county_dir(name: str) -> Path:
    hits = [path for path in (APP / "states").glob("*/*") if path.is_dir() and path.name.casefold() == name.casefold()]
    if len(hits) == 1:
        return hits[0]
    return APP / "states" / "_drop" / name


def header_name(cell: str) -> str:
    text = " ".join(cell.replace("_", " ").split()).casefold()
    if text in KNOWN:
        return KNOWN[text]
    return ALIASES.get(text, "")


def rows_from_table(table: list[list[str]], county: str, list_name: str) -> tuple[list[dict], dict]:
    if not table:
        return [], {"rows": 0, "ready": 0, "skipped": 0, "missing_address": []}
    headers = [header_name(cell) for cell in table[0]]
    if "Property Street Address" not in headers:
        raise SystemExit("The first row needs a property address column.")
    ready: list[dict] = []
    missing: list[int] = []
    for number, raw in enumerate(table[1:], start=2):
        if not any(cell.strip() for cell in raw):
            continue
        row = {name: "" for name in DATASIFT_COLUMNS}
        for index, name in enumerate(headers):
            if not name or index >= len(raw):
                continue
            row[name] = raw[index].strip()
        if not row["Lists"]:
            row["Lists"] = list_name
        if not row["County"]:
            row["County"] = county
        if not row["Property Street Address"]:
            missing.append(number)
            continue
        ready.append(row)
    return ready, {"rows": len(ready) + len(missing), "ready": len(ready), "skipped": len(missing), "missing_address": missing}


def read_csv(data: bytes, delimiter: str) -> list[list[str]]:
    text = data.decode("utf-8-sig")
    return [list(row) for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def read_xlsx(data: bytes) -> list[list[str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in book.namelist():
            root = ET.fromstring(book.read("xl/sharedStrings.xml"))
            for item in root.findall(f"{NS}si"):
                shared.append("".join(node.text or "" for node in item.iter(f"{NS}t")))
        sheet = next((name for name in book.namelist() if name.startswith("xl/worksheets/sheet")), "")
        if not sheet:
            raise SystemExit("That workbook has no sheet.")
        root = ET.fromstring(book.read(sheet))
        table: list[list[str]] = []
        for row in root.findall(f"{NS}sheetData/{NS}row"):
            cells: list[str] = []
            for cell in row.findall(f"{NS}c"):
                ref = cell.get("r") or ""
                col = "".join(ch for ch in ref if ch.isalpha())
                index = 0
                for ch in col:
                    index = index * 26 + (ord(ch.upper()) - 64)
                while len(cells) < index:
                    cells.append("")
                value = cell.find(f"{NS}v")
                text = value.text if value is not None and value.text else ""
                if cell.get("t") == "s" and text.isdigit():
                    text = shared[int(text)]
                if index:
                    cells[index - 1] = text
            table.append(cells)
        return table


def parse_file(name: str, data: bytes, county: str, list_name: str) -> tuple[list[dict], dict]:
    lower = name.casefold()
    if lower.endswith(".xlsx"):
        table = read_xlsx(data)
    elif lower.endswith(".tsv"):
        table = read_csv(data, "\t")
    elif lower.endswith(".csv"):
        table = read_csv(data, ",")
    else:
        raise SystemExit(f"{name} is not a csv, tsv, or xlsx.")
    return rows_from_table(table, county, list_name)


def app_files(county: str, list_name: str) -> list[dict]:
    load_env()
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/")
    key = os.environ.get("SIFTFTM_API_KEY", "").strip()
    if not base or not key:
        raise SystemExit("SIFTFTM_URL and SIFTFTM_API_KEY are required to read Dropbox.")
    payload = json.dumps({"county": county, "list": list_name}).encode()
    req = urllib.request.Request(
        base + "/api/inbox/check",
        data=payload,
        headers={"content-type": "application/json", "authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        body = json.loads(res.read().decode())
    return [row for row in body.get("files") or [] if row.get("kind") == "sheet"]


def download(county: str, list_name: str, name: str) -> bytes:
    load_env()
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/")
    key = os.environ.get("SIFTFTM_API_KEY", "").strip()
    payload = json.dumps({"county": county, "list": list_name, "name": name}).encode()
    req = urllib.request.Request(
        base + "/api/inbox/file",
        data=payload,
        headers={"content-type": "application/json", "authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Save a dropped spreadsheet the same way as a county pull")
    parser.add_argument("--county", required=True)
    parser.add_argument("--list", required=True)
    parser.add_argument("--file", default="", help="A local csv, tsv, or xlsx. Without this, the Dropbox folder is read.")
    parser.add_argument("--commit", action="store_true")
    args = parser.parse_args()
    batches: list[tuple[str, bytes]] = []
    if args.file:
        path = Path(args.file)
        batches.append((path.name, path.read_bytes()))
    else:
        sheets = app_files(args.county, args.list)
        if not sheets:
            print(json.dumps({"ok": True, "files": 0, "note": "No csv, tsv, or xlsx in that folder."}))
            return 0
        for row in sheets:
            batches.append((str(row.get("name") or ""), download(args.county, args.list, str(row.get("name") or ""))))
    rows: list[dict] = []
    files = []
    for name, data in batches:
        parsed, summary = parse_file(name, data, args.county, args.list)
        rows.extend(parsed)
        files.append({"name": name, **summary})
    report = {"ok": True, "commit": args.commit, "files": files, "ready": len(rows)}
    if not args.commit:
        report["note"] = "Nothing was written. Run the same command with --commit after the county and list are confirmed."
        print(json.dumps(report, indent=2))
        return 0
    from account_save import save_rows  # noqa: E402

    counts = save_rows(rows, county_dir(args.county), commit=True)
    report["saved"] = counts
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
