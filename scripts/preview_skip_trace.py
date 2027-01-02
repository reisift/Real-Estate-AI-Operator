"""Preview one tracing skill against a named Records preset. No submission flag or external searches."""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("datasift", "smartskip", "directskip"))
    parser.add_argument("preset")
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--pilot-property", help="One exact Records UUID inside the preset, with limit 1")
    args = parser.parse_args()
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    sys.path[:0] = [str(ROOT / "clients"), str(ROOT / "Skills" / "research" /
                    (args.provider + "-skip-trace") / "scripts")]
    if args.provider == "datasift":
        from native_trace import run
    elif args.provider == "smartskip":
        from smart_trace import run
    else:
        from direct_trace import run
    try:
        summary = run(args.preset, limit=args.limit, pilot_property=args.pilot_property)
    except Exception as exc:
        print(f"Preview held ({type(exc).__name__}). Verify credentials, exact selection and eligibility privately.")
        return 1
    safe = ("state", "searches", "records", "price", "pilot_eligible", "max_cents")
    print(json.dumps({k: summary[k] for k in safe if k in summary}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
