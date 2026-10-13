"""Atomic publication of built snapshots with last-good retention and single-flight refresh (ADR 0022)."""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Generic, TypeVar

T = TypeVar("T")


class StaleSnapshot(LookupError):
    """The requested snapshot is no longer retained; the client must restart from the current one."""


class SnapshotStore(Generic[T]):
    """`build` returns a fully built, immutable value. It is published by one reference assignment, so a reader
    sees the old value or the new one, never a mixture. A failed build leaves the last good value in place."""

    def __init__(self, build: Callable[[], T], id_of: Callable[[T], str], keep: int = 2) -> None:
        self._build, self._id_of, self._keep = build, id_of, max(1, keep)
        self._published: T | None = None
        self._retained: OrderedDict[str, T] = OrderedDict()
        self._generation = 0
        self._gate = threading.Lock()          # one build at a time
        self._state = threading.Lock()         # publication
        self.last_error: str | None = None     # exception class name only: never a message

    def loaded(self) -> bool:
        return self._published is not None

    def current(self) -> T:
        published = self._published
        return published if published is not None else self.refresh()

    def refresh(self) -> T:
        seen = self._generation
        with self._gate:
            if self._generation != seen and self._published is not None:
                return self._published          # a concurrent refresh finished while this one waited
            try:
                value = self._build()
            except Exception as err:  # noqa: BLE001
                self.last_error = type(err).__name__
                raise
            with self._state:
                self._published = value
                self._retained[self._id_of(value)] = value
                while len(self._retained) > self._keep:
                    self._retained.popitem(last=False)
                self._generation += 1
                self.last_error = None
            return value

    def get(self, snapshot_id: str) -> T:
        with self._state:
            try:
                return self._retained[snapshot_id]
            except KeyError:
                raise StaleSnapshot(snapshot_id) from None
