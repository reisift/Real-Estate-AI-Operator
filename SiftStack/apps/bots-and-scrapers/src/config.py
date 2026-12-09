"""Bot scripts import config from this folder. The settings module lives in SiftStack/src."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[3] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

_spec = importlib.util.spec_from_file_location("_siftstack_config_real", _SRC / "config.py")
if _spec is None or _spec.loader is None:
    raise ImportError(f"config.py is not at {_SRC / 'config.py'}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
globals().update({k: v for k, v in vars(_mod).items() if not k.startswith("__")})
