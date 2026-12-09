"""Re-export. The script lives with the estates-heirs-chain skill."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_TARGET = (
    Path(__file__).resolve().parents[3]
    / "skills"
    / "research"
    / "estates-heirs-chain"
    / "scripts"
    / "curative_setup.py"
)
_spec = importlib.util.spec_from_file_location("estates_curative_setup", _TARGET)
if _spec is None or _spec.loader is None:
    raise ImportError(f"curative setup script is not at {_TARGET}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
globals().update({k: v for k, v in vars(_mod).items() if not k.startswith("__")})
