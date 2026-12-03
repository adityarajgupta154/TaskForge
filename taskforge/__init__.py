"""Root package bridge delegating `python -m taskforge` to `backend/taskforge`."""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

_BACKEND_PKG = _BACKEND_ROOT / "taskforge"
if _BACKEND_PKG.is_dir() and str(_BACKEND_PKG) not in __path__:
    __path__.append(str(_BACKEND_PKG))
