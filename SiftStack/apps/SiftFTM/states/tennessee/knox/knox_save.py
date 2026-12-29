"""Knox used to save from this file. The write lives in src/account_save.py.

A county script shapes the rows. The app adds them to the account. This
module stays so an older import still lands on that save.
"""

from __future__ import annotations

from pathlib import Path

import _setup  # noqa: F401

from account_save import save_rows as _save_rows  # noqa: E402

HERE = Path(__file__).resolve().parent


def save_rows(rows: list[dict], *, commit: bool) -> dict:
    return _save_rows(rows, HERE, commit=commit)
