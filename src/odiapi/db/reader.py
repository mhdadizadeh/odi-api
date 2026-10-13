"""The only door to the ODI repository.

Layers applied on every query: static SQL guard -> SELECT-only DB account ->
READ ONLY session -> server-side execution timeout -> row cap.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from odiapi.config import RepositorySettings
from odiapi.db.guard import assert_read_only


class RowLimitExceeded(Exception):
    """A query returned more rows than the configured cap; add LIMIT/paging."""


class RepositoryReader:
    def __init__(self, settings: RepositorySettings | None = None) -> None:
        self._s = settings or RepositorySettings.load()
        self._conn: pymysql.connections.Connection | None = None
        self._lock = threading.RLock()  # one connection, many request threads
        self._in_session = False

    # -- connection -------------------------------------------------------
    def _connect(self) -> pymysql.connections.Connection:
        s = self._s
        conn = pymysql.connect(
            host=s.host, port=s.port, user=s.user, password=s.password, database=s.database,
            charset="utf8mb4", cursorclass=DictCursor, autocommit=True,
            read_timeout=s.query_timeout_s + 5, connect_timeout=10,
        )
        with conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")
            cur.execute("SET SESSION MAX_EXECUTION_TIME = %s", (s.query_timeout_s * 1000,))
        return conn

    def _connection(self) -> pymysql.connections.Connection:
        if self._conn is None or not self._conn.open:
            self._lost_session()
            self._conn = self._connect()
        else:
            try:
                self._conn.ping(reconnect=False)
            except pymysql.err.Error:
                self._lost_session()
                self._conn = self._connect()
        return self._conn

    def _lost_session(self) -> None:
        if self._in_session:
            raise ConnectionError("the connection was lost inside a consistent read")

    # -- public API -------------------------------------------------------
    def query(self, sql: str, params: Sequence[Any] | Mapping[str, Any] | None = None,
              max_rows: int | None = None) -> list[dict[str, Any]]:
        assert_read_only(sql)
        cap = max_rows or self._s.max_rows
        with self._lock, self._connection().cursor() as cur:
            cur.execute(sql, params)
            rows = list(cur.fetchmany(cap + 1))
        if len(rows) > cap:
            raise RowLimitExceeded(f"more than {cap} rows; narrow the query or page it")
        return rows

    @contextmanager
    def consistent(self) -> Iterator[None]:
        """One repository snapshot for a series of reads (InnoDB consistent snapshot, READ ONLY transaction).

        Only two fixed statements are sent; the caller never supplies SQL here. Other threads wait on the lock.
        If the connection is lost inside the block the reads fail instead of silently mixing snapshots.
        """
        with self._lock:
            conn = self._connection()
            with conn.cursor() as cur:
                cur.execute("START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT")
            self._in_session = True
            try:
                yield
            finally:
                self._in_session = False
                try:
                    with conn.cursor() as cur:
                        cur.execute("COMMIT")
                except pymysql.err.Error:
                    self.close()

    def close(self) -> None:
        if self._conn is not None and self._conn.open:
            self._conn.close()
        self._conn = None

    def __enter__(self) -> "RepositoryReader":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
