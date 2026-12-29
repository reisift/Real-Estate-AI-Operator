"""Door into the app. Every county folder has this same file.

It puts this folder and src/ on the path. It does not read .env and does not
open DataSift. The account write is src/account_save.py. A county script pulls
its site, shapes rows in the DataSift column names, and hands those rows over.
"""

from __future__ import annotations

import sys
from pathlib import Path

COUNTY = Path(__file__).resolve().parent
SRC = COUNTY.parents[2] / "src"

for folder in (COUNTY, SRC):
    text = str(folder)
    if text not in sys.path:
        sys.path.insert(0, text)
