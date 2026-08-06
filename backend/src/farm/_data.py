"""Bundled JSON reference data, loaded once per process."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

_DATA_DIR = Path(__file__).parent / "data"


@cache
def load(name: str) -> dict[str, Any]:
    """Load `data/<name>.json`. Cached — these files never change at runtime."""
    with (_DATA_DIR / f"{name}.json").open(encoding="utf-8") as f:
        return json.load(f)
