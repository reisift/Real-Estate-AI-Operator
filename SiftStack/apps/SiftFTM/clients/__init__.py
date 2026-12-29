"""API clients for this app.

County scripts use account() for DataSift. Other APIs get their own module
in this folder. Nothing here imports the employee repo.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def load_env() -> None:
    path = APP / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def account():
    """DataSift account client. Reads this app's .env. Writes stay previews until commit=True."""
    load_env()
    folder = str(HERE)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from datasift_account import Account

    return Account()
