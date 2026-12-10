"""Refresh clients/datasift_catalog.json from DataSift's published API spec.

    python scripts/update_datasift_catalog.py

The catalog is every operation the Open API key can reach. `clients/datasift_account.py` uses it to
search the API and to refuse a route DataSift does not publish. Run this when the portal changes.
No key needed: the spec is public.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

SPEC = "https://developers.datasift.ai/_bundle/apis/datasift.json?download"
OUT = Path(__file__).resolve().parents[1] / "clients" / "datasift_catalog.json"
METHODS = ("get", "post", "put", "patch", "delete")


def build(spec: dict) -> list[dict]:
    schemas = spec.get("components", {}).get("schemas", {})
    ops = []
    for path, item in spec["paths"].items():
        for method in METHODS:
            op = item.get(method)
            if not op:
                continue
            servers = op.get("servers") or item.get("servers") or [{}]
            body = ((op.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema") or {}
            if "$ref" in body:
                body = schemas.get(body["$ref"].split("/")[-1], {})
            if body.get("type") == "array":
                fields = ["(array)"]
            else:
                required = body.get("required") or []
                fields = [
                    name + ("*" if name in required else "")
                    for name, prop in (body.get("properties") or {}).items()
                    if not prop.get("readOnly")
                ]
            ops.append({
                "method": method.upper(),
                "path": path,
                "base": "map" if "map.reisift.io" in servers[0].get("url", "") else "api",
                "summary": op.get("summary") or "",
                "query": [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"],
                "body": fields,
            })
    return ops


def main() -> int:
    request = urllib.request.Request(SPEC, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as resp:
        ops = build(json.load(resp))
    if len(ops) < 100:
        print(f"Only {len(ops)} operations came back, so the catalog was left alone. Check {SPEC}")
        return 1
    OUT.write_text("[\n" + ",\n".join(json.dumps(op) for op in ops) + "\n]\n", encoding="utf-8")
    print(f"{len(ops)} operations -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
