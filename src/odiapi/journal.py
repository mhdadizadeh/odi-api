"""Local journal of unexpected errors (ADR 0016).

Every unexpected error of the command line, the API and the feedback run is appended here with its full text.
The file stays on the host. `odiapi.feedback.errors` exports a form without repository content for the developers.
Recording never raises: a failing journal must not hide the original error.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import traceback
from pathlib import Path
from typing import Any

from odiapi import config


def path() -> Path:
    return Path(os.environ.get("ODIAPI_JOURNAL") or config.ROOT / "var" / "errors.jsonl")


def _short(filename: str) -> str:
    """Path of a source file relative to the installation, so that it says nothing about the host."""
    normal = filename.replace("\\", "/")
    for marker in ("/site-packages/", "/src/", "/lib/python"):
        if marker in normal:
            return normal.rsplit(marker, 1)[1]
    return normal.rsplit("/", 1)[-1]


def record(where: str, error: BaseException) -> None:
    try:
        code = error.args[0] if error.args and type(error.args[0]) is int else None
        entry = {
            "time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "where": where,
            "class": type(error).__name__,
            "code": code,
            "message": str(error),
            "frames": [[_short(f.filename), f.lineno, f.name] for f in traceback.extract_tb(error.__traceback__)],
        }
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def read(limit: int = 500) -> list[dict[str, Any]]:
    """The newest `limit` entries, oldest first. Unreadable lines are skipped."""
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines[-limit:]:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries
