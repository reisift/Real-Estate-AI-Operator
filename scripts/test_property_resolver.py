"""Offline: one property resolver for Diggs, comps, rehab and the deal cache (S04, S10).

Run: python scripts/test_property_resolver.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import address_match  # noqa: E402
import datasift_account as client  # noqa: E402
import deal_packet  # noqa: E402

from app.registry import load_agents  # noqa: E402

TAMPA = {"uuid": "tampa-1", "status": None,
         "address": {"street": "123 Pine St", "city": "Tampa", "state": "FL", "postal_code": "33602"}}
RALEIGH = {"uuid": "raleigh-1", "status": "Hot",
           "address": {"street": "123 Pine St", "city": "Raleigh", "state": "NC", "postal_code": "27601"}}
UNIT_A = {"uuid": "unit-a", "address": {"street": "40 Bay Ave", "unit": "A", "city": "Tampa", "state": "FL",
                                         "postal_code": "33606"}}
UNIT_B = {"uuid": "unit-b", "address": {"street": "40 Bay Ave", "unit": "B", "city": "Tampa", "state": "FL",
                                         "postal_code": "33606"}}

# The definition, and the copy on whoever holds it now. Nobody has to.
COPIES = {"canonical": ROOT / "Skills" / "research" / "datasift-record-lookup" / "scripts" / "lookup.py"} | {
    name: agent.skills_dir / "datasift-record-lookup" / "scripts" / "lookup.py"
    for name, agent in load_agents().items() if "datasift-record-lookup" in agent.installed_skills()}


def flat(row):
    """What the real client returns from a CRM search row."""
    return client._record(row)


class FakeAccount:
    def __init__(self, rows, records=None):
        self.rows = [flat(r) for r in rows]
        self.records = records or {r["uuid"]: r for r in rows}
        self.reads: list[tuple] = []

    def find_record(self, attempt):
        self.reads.append(("find", attempt))
        return list(self.rows)

    def record(self, uuid):
        self.reads.append(("record", uuid))
        return self.records[uuid]

    def _seller(self, kind):
        def read(uuid, **kw):
            self.reads.append((kind, uuid))
            return []
        return read

    def __getattr__(self, name):
        if name in ("record_notes", "record_fields", "record_cards", "record_tasks", "record_log"):
            return self._seller(name)
        raise AttributeError(name)


def load_lookup(path: Path):
    sys.path.insert(0, str(path.parent))
    try:
        sys.modules.pop("insights", None)
        spec = importlib.util.spec_from_file_location(f"lookup_{abs(hash(str(path)))}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(path.parent))


def same_tree(a: Path, b: Path) -> bool:
    files = lambda root: {p.relative_to(root): p.read_bytes() for p in root.rglob("*")  # noqa: E731
                          if p.is_file() and "__pycache__" not in p.parts}
    return b.is_dir() and files(a) == files(b)


BEHIND = [c for c in COPIES if not same_tree(COPIES["canonical"].parents[1], COPIES[c].parents[1])]
TESTED = [c for c in COPIES if c not in BEHIND]


class Resolver(unittest.TestCase):
    def test_flattened_client_row_matches_through_structured_fields(self):
        row = flat(TAMPA)
        self.assertEqual(address_match.resolve("123 Pine St, Tampa, FL 33602", [row])["status"], "match")
        # The old space-joined text cannot tell the street from the city.
        self.assertEqual(address_match.compare("123 Pine St, Tampa, FL 33602", "123 Pine St Tampa FL 33602"), "conflict")
        for typed in ("123 Pine Street, Tampa, Florida 33602", "123 pine st tampa fl 33602".replace(" tampa", ", tampa"),
                      "123 Pine St, Tampa FL"):
            self.assertEqual(address_match.resolve(typed, [row])["status"], "match", typed)

    def test_same_street_in_two_cities(self):
        rows = [flat(TAMPA), flat(RALEIGH)]
        found = address_match.resolve("123 Pine St, Tampa, FL 33602", rows)
        self.assertEqual((found["status"], found["record"]["uuid"]), ("match", "tampa-1"))
        self.assertEqual(address_match.resolve("123 Pine St", rows)["status"], "ambiguous")
        self.assertEqual(address_match.resolve("123 Pine St, Austin, TX", rows)["status"], "none")

    def test_omitted_unit_is_ambiguous_and_named_unit_matches(self):
        rows = [flat(UNIT_A), flat(UNIT_B)]
        self.assertEqual(address_match.resolve("40 Bay Ave, Tampa, FL 33606", rows)["status"], "ambiguous")
        found = address_match.resolve("40 Bay Ave Apt B, Tampa, FL 33606", rows)
        self.assertEqual((found["status"], found["record"]["uuid"]), ("match", "unit-b"))
        self.assertEqual(address_match.resolve("40 Bay Ave #C, Tampa, FL 33606", rows)["status"], "none")

    def test_two_records_for_one_address_and_conflicting_ids(self):
        twin = {**TAMPA, "uuid": "tampa-2"}
        found = address_match.resolve("123 Pine St, Tampa, FL 33602", [flat(TAMPA), flat(twin)])
        self.assertEqual(found["status"], "ambiguous")
        # A trusted id picks between equal matches, but never overrides a different city.
        picked = address_match.resolve("123 Pine St, Tampa, FL 33602", [flat(TAMPA), flat(twin)], record_id="tampa-2")
        self.assertEqual(picked["record"]["uuid"], "tampa-2")
        wrong = address_match.resolve("123 Pine St, Tampa, FL 33602", [flat(RALEIGH)], record_id="raleigh-1")
        self.assertEqual(wrong["status"], "none")

    def test_repeated_cached_requests_reuse_only_the_same_property(self):
        entry = {"subject": {"label": "123 Pine St, Tampa, FL 33602", "crm_uuid": "tampa-1"}, "crm_uuid": "tampa-1"}
        for typed in ("123 Pine St, Tampa, FL 33602", "123 Pine Street, Tampa, Florida 33602"):
            self.assertTrue(deal_packet.subject_matches(typed, entry), typed)
        self.assertFalse(deal_packet.subject_matches("123 Pine St, Raleigh, NC 27601", entry))
        self.assertFalse(deal_packet.subject_matches("123 Pine St, Tampa, FL 33602", entry, property_id="tampa-2"))


class DiggsLookup(unittest.TestCase):
    def dossier(self, copy, account, address=None, uuid=None):
        lookup = load_lookup(COPIES[copy])
        with patch.object(lookup, "Account", return_value=account):
            return lookup.build_dossier(address, uuid, message_limit=5, activity_limit=5, include_raw=False)

    def test_exact_match_beats_a_record_with_a_status_in_another_city(self):
        for copy in TESTED:
            with self.subTest(copy=copy):
                account = FakeAccount([TAMPA, RALEIGH])
                dossier, code = self.dossier(copy, account, "123 Pine St, Tampa, FL 33602")
                self.assertEqual((code, dossier["uuid"]), (0, "tampa-1"))
                touched = {uuid for kind, uuid in account.reads if kind != "find"}
                self.assertEqual(touched, {"tampa-1"})

    def test_ambiguous_lookup_reads_no_seller_details(self):
        for copy in TESTED:
            with self.subTest(copy=copy):
                account = FakeAccount([TAMPA, RALEIGH])
                dossier, code = self.dossier(copy, account, "123 Pine St")
                self.assertEqual(code, 4)
                self.assertTrue(dossier["ambiguous"])
                self.assertEqual({c["uuid"] for c in dossier["candidates"]}, {"tampa-1", "raleigh-1"})
                self.assertNotIn("owner", dossier["candidates"][0])
                self.assertEqual([kind for kind, _ in account.reads], ["find"] * len(
                    [r for r in account.reads if r[0] == "find"]))

    def test_installed_copy_is_current(self):
        if BEHIND:
            self.skipTest(f"The installed datasift-record-lookup is older than Skills/ on {', '.join(BEHIND)}. Run: "
                          "python scripts/install_skill.py datasift-record-lookup <employee>")

    def test_uuid_for_a_different_property_stops_before_notes(self):
        for copy in TESTED:
            with self.subTest(copy=copy):
                account = FakeAccount([TAMPA, RALEIGH])
                dossier, code = self.dossier(copy, account, "123 Pine St, Tampa, FL 33602", uuid="raleigh-1")
                self.assertEqual(code, 3)
                self.assertFalse(dossier["found"])
                self.assertNotIn("record_notes", {kind for kind, _ in account.reads})


if __name__ == "__main__":
    unittest.main()
