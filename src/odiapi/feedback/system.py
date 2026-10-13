"""System information for the feedback bundle: host, interpreter, packages and database server settings.

The owner allows system information to leave production (2026-10-13); it answers the open points of ADR 0011.
Nothing here reads repository content, and the host name is deliberately not collected.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import locale
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from odiapi.feedback.values import Count, Flag, SystemText
from odiapi.feedback.vocabulary import PACKAGES, Vocabularies

FIELDS = frozenset({
    "os", "os_release", "machine", "libc", "distribution", "python", "python_implementation", "has_venv_module",
    "has_ensurepip", "in_virtual_environment", "cpu_count", "memory_total_mb", "disk_free_mb", "filesystem_encoding",
    "locale_encoding", "packages", "package", "version", "database", "server_version", "server_version_comment",
    "character_set", "collation", "lower_case_table_names", "session_read_only", "session_max_execution_ms",
    "available",
})


def _distribution() -> str:
    try:
        pairs = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    except OSError:
        return ""
    return f"{pairs.get('ID', '').strip(chr(34))} {pairs.get('VERSION_ID', '').strip(chr(34))}".strip()


def _memory_mb() -> int:
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20
    except (ValueError, OSError, AttributeError):
        return 0


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def collect_host(out_dir: Path, vocabularies: Vocabularies) -> dict[str, Any]:
    packages = [{"package": vocabularies.word("packages", name), "version": SystemText.clean(version)}
                for name in PACKAGES if (version := _package_version(name)) is not None]
    return {
        "os": SystemText.clean(platform.system()),
        "os_release": SystemText.clean(platform.release()),
        "machine": SystemText.clean(platform.machine()),
        "libc": SystemText.clean(" ".join(platform.libc_ver()).strip()),
        "distribution": SystemText.clean(_distribution()),
        "python": SystemText.clean(platform.python_version()),
        "python_implementation": SystemText.clean(platform.python_implementation()),
        "has_venv_module": Flag(importlib.util.find_spec("venv") is not None),
        "has_ensurepip": Flag(importlib.util.find_spec("ensurepip") is not None),
        "in_virtual_environment": Flag(sys.prefix != sys.base_prefix),
        "cpu_count": Count(os.cpu_count() or 0),
        "memory_total_mb": Count(_memory_mb()),
        "disk_free_mb": Count(shutil.disk_usage(out_dir).free // 2**20),
        "filesystem_encoding": SystemText.clean(sys.getfilesystemencoding()),
        "locale_encoding": SystemText.clean(locale.getpreferredencoding(False)),
        "packages": packages,
    }


def collect_database(reader: Any) -> dict[str, Any]:
    """Server version and the session settings that the read-only guarantee relies on (ADR 0002)."""
    try:
        row = reader.query(
            "SELECT VERSION() AS server_version, @@version_comment AS server_version_comment, "
            "@@character_set_database AS character_set, @@collation_database AS collation, "
            "@@lower_case_table_names AS lower_case_table_names, "
            "@@session.max_execution_time AS session_max_execution_ms")[0]
    except Exception:  # noqa: BLE001 - any failure means "not available", details would be content-free anyway
        return {"available": Flag(False)}
    info: dict[str, Any] = {
        "available": Flag(True),
        "server_version": SystemText.clean(row["server_version"]),
        "server_version_comment": SystemText.clean(row["server_version_comment"]),
        "character_set": SystemText.clean(row["character_set"]),
        "collation": SystemText.clean(row["collation"]),
        "lower_case_table_names": Count(int(row["lower_case_table_names"] or 0)),
        "session_max_execution_ms": Count(int(row["session_max_execution_ms"] or 0)),
    }
    for variable in ("tx_read_only", "transaction_read_only"):      # MySQL 5.7 name, then the 8.0 name
        try:
            value = reader.query(f"SELECT @@session.{variable} AS session_read_only")[0]["session_read_only"]
        except Exception:  # noqa: BLE001
            continue
        info["session_read_only"] = Flag(str(value) in {"1", "ON"})
        break
    return info
