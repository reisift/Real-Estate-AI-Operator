"""Call this app's API. Copy this file into the employee repo's clients/ folder.

    from example_app import App
    app = App()
    app.health()

Environment:
    EXAMPLE_APP_URL       Fly URL, or http://localhost:<port> while developing
    EXAMPLE_APP_API_KEY   agent key from the app
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from http.client import HTTPException


class AppError(RuntimeError):
    pass


class App:
    def __init__(self, url: str | None = None, key: str | None = None) -> None:
        self.url = (url or os.environ.get("EXAMPLE_APP_URL") or "").rstrip("/")
        self.key = (key or os.environ.get("EXAMPLE_APP_API_KEY") or "").strip()

    def health(self) -> dict:
        result = self._call("GET", "/api/health", auth=False)
        # Only expose the health status, never untrusted server details.
        return {"ok": True} if result.get("ok") is True else result

    def _call(self, method: str, path: str, body: dict | None = None, *, auth: bool = True) -> dict:
        if not self.url:
            return {"ok": False, "error": "EXAMPLE_APP_URL is not set."}
        if auth and not self.key:
            return {"ok": False, "error": "EXAMPLE_APP_API_KEY is not set."}
        try:
            data = None if body is None else json.dumps(body).encode("utf-8")
            req = urllib.request.Request(self.url + path, data=data, method=method)
            req.add_header("Accept", "application/json")
            if body is not None:
                req.add_header("Content-Type", "application/json")
            if auth:
                req.add_unredirected_header("Authorization", f"Bearer {self.key}")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            exc.close()
            return {"ok": False, "error": f"HTTP {exc.code}"}
        except TimeoutError:
            return {"ok": False, "error": "App request timed out."}
        except (OSError, HTTPException):
            return {"ok": False, "error": "Could not reach the app."}
        except (TypeError, ValueError):
            return {"ok": False, "error": "Invalid app request or response."}
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            return {"ok": False, "error": "App did not confirm success."}
        return payload


def main() -> int:
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "health"
    app = App()
    if cmd == "health":
        result = app.health()
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    print(json.dumps({"ok": False, "error": "Unknown command. Try health."}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
