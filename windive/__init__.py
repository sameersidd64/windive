"""WinDive: talk to your Windows PC and it clicks, types and points for you.

The planner, safety gate and model adapters are the MIT-licensed Freefall
engine, kept unmodified in `vendor/freefall`. Everything Windows needs on top
of it (UI Automation, opening apps, paced typing, the desktop app) is here.
"""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "0.1.0"

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
_vendor = str(ROOT / "vendor")
if _vendor not in sys.path:
    sys.path.insert(0, _vendor)
