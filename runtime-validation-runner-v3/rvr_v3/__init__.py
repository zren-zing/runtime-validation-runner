from __future__ import annotations

from pathlib import Path


_SCRIPTS_PACKAGE = Path(__file__).resolve().parents[1] / "scripts" / "rvr_v3"
__path__.append(str(_SCRIPTS_PACKAGE))
