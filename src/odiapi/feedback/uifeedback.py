"""UI feedback that may leave production: numbers and fixed words only (ADR 0042).

Three things are collected on the host and exported by `odiapi ui-feedback`: how long the API calls took (counts and a
fixed histogram per route template), what a guided check or a problem report in the browser recorded (fixed step and
page words, milliseconds, counts) and how many browser errors occurred. No name, expression, query text or user name
is ever stored: the browser can only send values of the vocabularies below and whole numbers; the server refuses the rest.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from odiapi import journal

BUNDLE_FORMAT = 1
PAGES = ("Overview", "Atlas", "Mapping", "Explorer", "Lineage", "Workflows", "Artifacts", "Quality", "Check")
CATEGORIES = ("order_differs", "name_incomplete", "value_differs", "missing_in_odiapi", "missing_in_studio",
              "unreadable", "too_slow", "display_problem", "other")
STEPS = ("api_overview", "api_atlas_structure", "api_atlas_workflow", "api_atlas_largest_folder",
         "api_atlas_largest_mapping", "api_mapping_graph", "api_atlas_flows", "api_quality", "api_search",
         "ui_atlas_render", "ui_atlas_expand", "ui_atlas_workflow_render", "ui_atlas_dataflow_render",
         "ui_quality_render", "ui_mapping_render")
STATES = ("ok", "absent", "failed", "timeout")
BROWSERS = ("chrome", "edge", "firefox", "safari", "other")
BUCKETS = (10, 25, 50, 100, 250, 500, 1000, 2500, 5000)
BUCKET_KEYS = tuple(f"le_{b}" for b in BUCKETS) + ("over_5000",)
MAX_EVENT_FILE = 2_000_000
KEEP_LINES = 1000
FLUSH_SECONDS = 10
RATE_LIMIT = (60, 600)                      # events per seconds

EVENTS_FILE = "ui-feedback.jsonl"
STATS_FILE = "request-stats.json"
FIELDS = frozenset({
    "bundle_format", "kind", "generated_at", "odiapi_version", "instance", "requests", "route", "count", "s2xx", "s3xx",
    "s4xx", "s5xx", "histogram", "p50_ms_at_most", "p95_ms_at_most", "selfchecks", "time", "browser", "completed",
    "total_ms", "js_errors", "failed_4xx", "failed_5xx", "failed_network", "steps", "id", "state", "ms",
    "problems", "counts", "recent", "page", "category", "client_errors", "events", "routes",
}) | frozenset(BUCKET_KEYS) | frozenset(PAGES) | frozenset(CATEGORIES)
_TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
_VERSION = re.compile(r"^\d+(\.\d+){0,3}([.+-][A-Za-z0-9.]{1,12})?$")
INSTANCES = ("stage", "prod")
_ROUTE = re.compile(r"^(/[A-Za-z0-9_{}.:/-]{0,120}|unmatched)$")
WORDS = frozenset(PAGES) | frozenset(CATEGORIES) | frozenset(STEPS) | frozenset(STATES) | frozenset(BROWSERS)


def directory() -> Path:
    return journal.path().parent


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("odiapi")
    except Exception:  # noqa: BLE001
        return "0"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Limiter:
    def __init__(self, events: int = RATE_LIMIT[0], seconds: int = RATE_LIMIT[1]) -> None:
        self.events, self.seconds, self.times = events, seconds, []
        self.lock = threading.Lock()

    def allow(self) -> bool:
        now = time.monotonic()
        with self.lock:
            self.times = [t for t in self.times if now - t < self.seconds]
            if len(self.times) >= self.events:
                return False
            self.times.append(now)
            return True


def append_event(event: dict[str, Any]) -> None:
    """One accepted event, with the time and the program version, appended to the local file."""
    try:
        target = directory() / EVENTS_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"time": _now(), "odiapi_version": _version(), **event}, ensure_ascii=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="ascii") as fh:
            fh.write(line + "\n")
        if target.stat().st_size > MAX_EVENT_FILE:
            lines = target.read_text(encoding="ascii").splitlines()[-KEEP_LINES:]
            tmp = target.with_suffix(".tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="ascii")
            os.replace(tmp, target)
    except Exception:  # noqa: BLE001 - feedback must never break the request
        pass


def read_events() -> list[dict[str, Any]]:
    try:
        lines = (directory() / EVENTS_FILE).read_text(encoding="ascii").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


class RequestStats:
    """Count, status class and a fixed latency histogram per route template; flushed to a small file."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.routes: dict[str, dict[str, Any]] = {}
        self.dirty = False
        self.last_flush = time.monotonic()
        self.loaded = False

    def _blank(self) -> dict[str, Any]:
        return {"count": 0, "s2xx": 0, "s3xx": 0, "s4xx": 0, "s5xx": 0, "histogram": {k: 0 for k in BUCKET_KEYS}}

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        try:
            data = json.loads((directory() / STATS_FILE).read_text(encoding="ascii"))
            for route, entry in data.get("routes", {}).items():
                if _ROUTE.match(route):
                    base = self._blank()
                    for key in ("count", "s2xx", "s3xx", "s4xx", "s5xx"):
                        base[key] = int(entry.get(key, 0))
                    for key in BUCKET_KEYS:
                        base["histogram"][key] = int(entry.get("histogram", {}).get(key, 0))
                    self.routes[route] = base
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def observe(self, route: str, status: int, milliseconds: float) -> None:
        if not _ROUTE.match(route):
            route = "unmatched"
        with self.lock:
            self._load()
            entry = self.routes.setdefault(route, self._blank())
            entry["count"] += 1
            entry[f"s{min(max(status // 100, 2), 5)}xx"] += 1
            bucket = next((f"le_{b}" for b in BUCKETS if milliseconds <= b), "over_5000")
            entry["histogram"][bucket] += 1
            self.dirty = True
            due = time.monotonic() - self.last_flush >= FLUSH_SECONDS
        if due:
            self.flush()

    def flush(self) -> None:
        with self.lock:
            self._load()
            if not self.dirty:
                return
            snapshot = json.dumps({"routes": self.routes}, ensure_ascii=True)
            self.dirty = False
            self.last_flush = time.monotonic()
        try:
            target = directory() / STATS_FILE
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(snapshot, encoding="ascii")
            os.replace(tmp, target)
        except OSError:
            pass


def _percentile(histogram: dict[str, int], fraction: float) -> int:
    total = sum(histogram.values())
    if not total:
        return 0
    seen = 0
    for bucket, key in zip(BUCKETS, BUCKET_KEYS):
        seen += histogram.get(key, 0)
        if seen >= fraction * total:
            return bucket
    return 10_000                                         # slower than the last bucket


def _stats_section() -> list[dict[str, Any]]:
    try:
        data = json.loads((directory() / STATS_FILE).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return []
    rows = []
    for route, entry in sorted(data.get("routes", {}).items()):
        if not _ROUTE.match(route):
            continue
        histogram = {k: int(entry.get("histogram", {}).get(k, 0)) for k in BUCKET_KEYS}
        rows.append({"route": route, "count": int(entry.get("count", 0)), "s2xx": int(entry.get("s2xx", 0)),
                     "s3xx": int(entry.get("s3xx", 0)), "s4xx": int(entry.get("s4xx", 0)),
                     "s5xx": int(entry.get("s5xx", 0)), "histogram": histogram,
                     "p50_ms_at_most": _percentile(histogram, 0.5), "p95_ms_at_most": _percentile(histogram, 0.95)})
    return rows


def build_export(instance: str) -> dict[str, Any]:
    if instance not in INSTANCES:
        raise ExportRejected("the instance must be stage or prod")
    events = read_events()
    selfchecks = [e for e in events if e.get("kind") == "selfcheck"][-20:]
    problems = [e for e in events if e.get("kind") == "problem"]
    counts: dict[str, dict[str, int]] = {}
    for e in problems:
        counts.setdefault(e["page"], {}).setdefault(e["category"], 0)
        counts[e["page"]][e["category"]] += 1
    client = [e for e in events if e.get("kind") in ("selfcheck", "client_errors")]
    return {
        "bundle_format": BUNDLE_FORMAT, "kind": "ui_feedback", "generated_at": _now(), "odiapi_version": _version(),
        "instance": instance, "requests": _stats_section(),
        "selfchecks": [{"time": e["time"], "browser": e["browser"], "completed": e["completed"],
                        "total_ms": e["total_ms"], "js_errors": e["js_errors"], "failed_4xx": e["failed_4xx"],
                        "failed_5xx": e["failed_5xx"], "failed_network": e["failed_network"],
                        "steps": [{"id": s["id"], "state": s["state"], "ms": s["ms"], "count": s["count"]}
                                  for s in e["steps"]]} for e in selfchecks],
        "problems": {"counts": counts, "recent": [{"time": e["time"], "page": e["page"], "category": e["category"]}
                                                   for e in problems[-50:]]},
        "client_errors": {"events": len(client), "js_errors": sum(e.get("js_errors", 0) for e in client),
                          "failed_4xx": sum(e.get("failed_4xx", 0) for e in client),
                          "failed_5xx": sum(e.get("failed_5xx", 0) for e in client),
                          "failed_network": sum(e.get("failed_network", 0) for e in client)},
    }


class ExportRejected(Exception):
    """The export contains something outside the closed vocabulary."""


def _string_ok(key: str, value: str) -> bool:
    if key == "route":
        return bool(_ROUTE.match(value))
    if key in ("time", "generated_at"):
        return bool(_TIME.match(value))
    if key == "odiapi_version":
        return bool(_VERSION.match(value))
    if key == "instance":
        return value in INSTANCES
    return value in WORDS or value == "ui_feedback"


def audit(node: Any, key: str = "", path: str = "") -> list[str]:
    """Every key is a known field and every string is valid for its key: a fixed word, a time, a version, an instance
    or a route template. Nothing else can be written, so repository content cannot be exported by accident."""
    problems: list[str] = []
    if isinstance(node, dict):
        for name, value in node.items():
            if name not in FIELDS and not (key == "histogram_or_routes" and _ROUTE.match(name)):
                problems.append(f"key:{path}/{name}")
            problems += audit(value, name, f"{path}/{name}")
    elif isinstance(node, list):
        for item in node:
            problems += audit(item, key, path)
    elif isinstance(node, bool) or node is None or isinstance(node, int):
        pass
    elif isinstance(node, str):
        if not _string_ok(key, node):
            problems.append(f"string:{path}")
    else:
        problems.append(f"type:{path}")
    return problems


def export_ui_feedback(out_dir: Path, instance: str) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tree = build_export(instance)
    violations = audit(tree)
    if violations:
        raise ExportRejected(f"{len(violations)} violation(s) in the UI feedback export")
    target = out_dir / f"odiapi-ui-feedback-{instance}.json"
    target.write_text(json.dumps(tree, indent=1, sort_keys=True, ensure_ascii=True) + "\n", encoding="ascii")
    return target
