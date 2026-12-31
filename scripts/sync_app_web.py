"""Keep a local copy in each build context. No deployed app imports another app."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "templates" / "app-web"
APPS = ROOT / "SiftStack" / "apps"


def copies():
    for name in ("SiftDeep", "SiftFTM", "SiftPhone", "SiftEmail", "SiftSMS"):
        web = APPS / name
        if name != "SiftPhone":
            web /= "web"
        for file in ("Shell.tsx", "core.css"):
            yield SOURCE / file, web / "src" / file
        for asset in ("datasift-logo.svg", "icon-records-nav.svg", "icon-settings-nav.svg"):
            yield SOURCE / "assets" / asset, web / "public" / "assets" / asset
        if name in ("SiftEmail", "SiftSMS", "SiftDeep"):
            for file in ("RecordFilters.tsx", "filters.css"):
                yield SOURCE / "filters" / file, web / "src" / file
            for file in ("record_filters.py", "test_record_filters.py"):
                yield SOURCE / "filters" / file, APPS / name / file
        if name in ("SiftEmail", "SiftSMS"):
            for file in ("App.tsx", "styles.css", "main.tsx"):
                yield SOURCE / "campaigns" / file, web / "src" / file


def drift():
    for source, target in copies():
        if not target.exists() or source.read_text(encoding="utf-8") != target.read_text(encoding="utf-8"):
            yield source, target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace local copies with the template versions.")
    args = parser.parse_args()
    changes = list(drift())
    for source, target in changes:
        print(target.relative_to(ROOT))
        if args.write:
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(source.read_bytes())
    if changes and not args.write:
        raise SystemExit("App design differs. Review edits, then sync with --write.")


if __name__ == "__main__":
    main()
