"""Synthetic ODI structure used in offline tests and as an example catalog."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SAVED_CATALOG = Path(__file__).with_name("odi_schema.json")


def load_saved_catalog() -> dict[str, Any]:
    return json.loads(SAVED_CATALOG.read_text(encoding="utf-8"))
