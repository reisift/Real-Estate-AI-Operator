"""Doors to Deal: which distressor combinations sell to investors, and how many doors are left for each.

    python Skills/doors-to-deal/scripts/doors_to_deal.py
    python Skills/doors-to-deal/scripts/doors_to_deal.py --county Polk --state FL

Every DataSift request goes through clients/datasift_account.py. Read-only, and free: searches and counts.

Sold Properties ignores a filter it does not understand instead of rejecting it. A county sent without
its state returns the whole country, so pull_sales checks every row before anything is counted.
Dates are sent one month at a time because the client sends one value per parameter.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
for _parent in SKILL.parents:
    if (_parent / "clients" / "datasift_account.py").is_file():
        sys.path.insert(0, str(_parent / "clients"))
        break

from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402

FINDER = "/api/internal/market-finder"
MIN_SALES = 6        # county and zip: more than 5 sales, or it is not ranked
NEIGHBORHOODS = 15   # neighborhoods have no minimum, so rank the ones with the most sales
SHOW = {"combinations": 5, "zips": 3, "neighborhoods": 3}
LABELS = {
    "is_absentee_owners": "Absentee", "is_oos_owners": "Out of state", "is_senior_homeowners": "Senior owner",
    "is_free_and_clear": "Free and clear", "is_high_equity": "High equity", "is_tired_landlord": "Tired landlord",
    "is_vacant_property": "Vacant", "is_heirs_property": "Heirs", "is_probate_properties": "Probate",
    "is_pre_probate": "Pre-probate", "is_lis_pendens": "Lis pendens", "is_recent_deliquent": "Tax delinquent",
    "is_obituary_property": "Obituary", "is_hoa_lien": "HOA lien", "is_other_lien": "Lien",
}


def label(combo: frozenset) -> str:
    names = sorted(LABELS.get(c) or c.removeprefix("is_").removesuffix("_property").replace("_", " ") for c in combo)
    return " + ".join(names).capitalize().replace("hoa", "HOA")


def find_county(account: Account, county: str, state: str) -> dict:
    wanted = re.sub(r"\s+county$", "", county.strip(), flags=re.I).casefold()
    rows = account.api_call("GET", f"{FINDER}/counties/", params={"state": state.strip().upper()})["items"]
    match = next((r for r in rows if r["name"].casefold() == wanted), None)
    if not match:
        raise CRMError(f"DataSift has no county named {county} in {state}.")
    return match


def pull_sales(account: Account, county: dict) -> tuple[list[dict], list[str]]:
    """Single-family investor sales, once per property and sale date, and the months they cover."""
    months = account.api_call("GET", f"{FINDER}/back-testing/filters/", params={"product_type": "INVESTOR"})["dates"]
    sales: dict[tuple, dict] = {}
    for month in months:
        page, got = 1, 0
        while True:
            reply = account.api_call("GET", f"{FINDER}/back-testing/properties/", params={
                "product_type": "INVESTOR", "states": county["code"][:2], "counties": county["code"], "dates": month,
                "isInvestorSale": "true", "applyAllFilters": "true", "limit": 100, "page": page,
                "advanced": json.dumps({"property_type_group_include": ["single_family_residence"], "applyAllFilters": True}),
            })
            rows = reply["items"]
            for r in rows:
                if r["fips"] != county["code"] or r["property_type_group"] != "single_family_residence" or not r["is_investor_sale"]:
                    raise CRMError("Sold Properties ignored a filter and returned the wrong sales. Nothing was counted.")
                sales[(r["dataflik_id"], r["sale_date"])] = r
            got += len(rows)
            if got >= reply["total"]:
                break
            if not rows:
                raise CRMError(f"Sold Properties returned {got} of {reply['total']} sales for {month}.")
            page += 1
    return list(sales.values()), sorted(months)


def combination(sale: dict) -> frozenset:
    return frozenset(k for k, v in (sale.get("distressor_data") or {}).items() if v.get("is_active"))


class Doors:
    """Counts SiftMap properties that have exactly one combination and nothing else."""

    def __init__(self, account: Account, county: dict) -> None:
        self.account, self.county = account, county
        self.codes = sorted(set(re.findall(r"`(is_[a-z_]+)`", account.map_filter_keys())))

    def count(self, combo: frozenset, **area) -> int:
        filters = {
            "type_single_family": True, "distressors_method": "custom",
            "distressors_include": ",".join(sorted(combo)), "distressors_include_min_match": len(combo),
            "distressors_exclude": ",".join(c for c in self.codes if c not in combo),
        }
        for key, name in area.items():  # zip_codes or neighborhoods
            filters[key] = json.dumps([f"{name}, {self.county['state']}"])
            filters[f"{key}_mode"] = "include"
        found = self.account.map_search({
            "addresses": [{"type": "county", "search": self.county["name"], "state": self.county["state"]}],
            "filters": filters,
        }, limit=1)
        if found.get("warning") or found.get("total") is None:
            raise CRMError(found.get("warning") or "SiftMap did not return a count.")
        return found["total"]

    def rank(self, rows: list[tuple]) -> list[dict]:
        """(combo, sales, area key, area name) rows with doors per deal, fewest first. None left is dropped."""
        out = []
        for combo, sales, key, name in rows:
            left = self.count(combo, **({key: name} if key else {}))
            if left:
                out.append({"where": name, "combination": label(combo), "sales": sales, "properties_left": left,
                            "doors_per_deal": round(left / sales, 1)})
        return sorted(out, key=lambda r: (r["doors_per_deal"], -r["sales"], r["combination"]))


def most_sold(pairs: Counter, at_least: int) -> list[tuple]:
    """The pairs with the most sales. Keeps every pair tied with the last one, up to 60."""
    ordered = sorted(pairs.items(), key=lambda p: (-p[1], sorted(p[0][0]), p[0][1]))
    if len(ordered) <= at_least:
        return ordered
    cut = ordered[at_least - 1][1]
    return [p for p in ordered if p[1] >= cut][:60]


def build(county: str, state: str, account: Account | None = None) -> dict:
    account = account or Account()
    found = find_county(account, county, state)
    sales, months = pull_sales(account, found)
    doors = Doors(account, found)

    combos: Counter = Counter()
    zips: Counter = Counter()
    hoods: Counter = Counter()
    for sale in sales:
        combo = combination(sale)
        if not combo or not combo <= set(doors.codes):  # nothing to search SiftMap for
            continue
        combos[combo] += 1
        if sale.get("property_zip"):
            zips[(combo, sale["property_zip"])] += 1
        if sale.get("neighborhood"):
            hoods[(combo, sale["neighborhood"])] += 1

    ranked = doors.rank([(c, n, None, None) for c, n in combos.items() if n >= MIN_SALES])
    by_zip = doors.rank([(c, n, "zip_codes", z) for (c, z), n in zips.items() if n >= MIN_SALES])
    by_hood = doors.rank([(c, n, "neighborhoods", h) for (c, h), n in most_sold(hoods, NEIGHBORHOODS)])
    result = {
        "market": f"{found['name']}, {found['state']}", "months": span(months), "investor_sales": len(sales),
        "already_in_your_account": sum(bool(s.get("is_in_my_records")) for s in sales),
        "combinations_ranked": len(ranked), "zip_combinations_ranked": len(by_zip),
        "combinations": ranked[:SHOW["combinations"]], "zips": by_zip[:SHOW["zips"]],
        "neighborhoods": by_hood[:SHOW["neighborhoods"]],
    }
    result["digest"] = digest(result)
    return result


def span(months: list[str]) -> str:
    first, last = date.fromisoformat(months[0]), date.fromisoformat(months[-1])
    start = first.strftime("%b" if first.year == last.year else "%b %Y")
    return f"{start}–{last.strftime('%b %Y')}"


def _line(n: int, r: dict) -> str:
    lead = f"**{r['where']}** · {r['combination']}" if r["where"] else f"**{r['combination']}**"
    return f"{n}. {lead}\n-# {r['doors_per_deal']:,} doors per deal · {r['sales']:,} sold · {r['properties_left']:,} left"


def digest(r: dict) -> str:
    top = f"**{r['investor_sales']:,}** investor sales"
    if r["already_in_your_account"]:
        top += f" · **{r['already_in_your_account']:,}** were already in your account"
    parts = [f"## Doors to Deal: {r['market']}\n{top}\n-# Single family · {r['months']} · Fewer doors per deal is better"]
    for title, key in (("Best combinations", "combinations"), ("Best zips", "zips"), ("Best neighborhoods", "neighborhoods")):
        if r[key]:
            parts.append(f"### {title}\n" + "\n".join(_line(i, row) for i, row in enumerate(r[key], 1)))
    if len(parts) == 1:
        parts.append("Not enough investor sales to rank anything.")
    return "\n".join(parts)


def run_safely(county: str = "", state: str = "") -> dict:
    """The digest, or a plain failure. With no county, uses config.json."""
    if bool(county) != bool(state):
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    if not county:
        home = json.loads((SKILL / "config.json").read_text(encoding="utf-8"))
        county, state = home["county"], home["state"]
    try:
        return {"ok": True, "exit_code": 0, **build(county, state)}
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "error": str(e)}
    except (CRMError, KeyError, TypeError, ValueError) as e:
        return {"ok": False, "exit_code": 1, "error": f"{type(e).__name__}: {e}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Doors to Deal for one county")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
