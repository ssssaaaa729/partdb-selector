"""Shared single-host ordering for source reads and Selector write barriers.

Foreground reads/writes hold the transaction across the source call. Background
reads publish only if the revision did not change while the lock was released. Revisions are durable sequence numbers, NOT response-time clocks and
NOT upstream versions. All workers of a site must use this same local database.
"""
from __future__ import annotations

import asyncio
import sqlite3
import socket
from contextlib import asynccontextmanager, closing
from pathlib import Path

from .models import PartStock


class StockObservationStore:
    def __init__(self, path: str, source: str):
        self.path = path
        self._memory = None
        self._gate = asyncio.Lock()
        if path == ":memory:":
            self._memory = self._connect()
        else:
            target = Path(path)
            if not target.is_absolute() or str(target).startswith(("\\\\", "//")):
                raise RuntimeError("库存观察协调需要同主机本地持久化绝对路径")
            target.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            # Existing workers may hold the source barrier during startup. Do
            # not issue needless schema writes/INSERT OR IGNORE in that case.
            initialized = db.execute("SELECT name FROM sqlite_master WHERE name='stock_ordering'").fetchone()
            if initialized is None:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS stock_ordering (
                        id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, source TEXT NOT NULL, host TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS stock_failures (part_id INTEGER PRIMARY KEY, message TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS stock_observations (
                        part_id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                """)
                db.execute("INSERT OR IGNORE INTO stock_ordering VALUES (1, 0, ?, ?)", (source, socket.gethostname()))
            bound_source, bound_host = db.execute("SELECT source, host FROM stock_ordering WHERE id=1").fetchone()
            if bound_source != source or bound_host != socket.gethostname():
                raise RuntimeError("库存观察数据库只能用于绑定的同主机、同 Part-DB 来源")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=0, isolation_level=None)

    @asynccontextmanager
    async def ordered(self):
        async with self._gate:
            async with self._transaction() as db:
                yield db

    @asynccontextmanager
    async def _transaction(self):
        # Retry acquisition cooperatively: no blocking busy_timeout on the event
        # loop, no thread holding a leaked lock when a waiting task is cancelled.
        with self.connection() as db:
            try:
                while True:
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        break
                    except sqlite3.OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            raise
                        await asyncio.sleep(0.01)
                yield db
                db.execute("COMMIT")
            finally:
                if db.in_transaction:
                    db.execute("ROLLBACK")

    def connection(self):
        from contextlib import nullcontext
        return nullcontext(self._memory) if self._memory is not None else closing(self._connect())

    def load(self, db=None) -> dict[int, PartStock]:
        if db is None:
            with self.connection() as connection:
                return self.load(connection)
        return {pid: PartStock.model_validate_json(payload) for pid, payload in
                db.execute("SELECT part_id, payload FROM stock_observations")}

    def get(self, db, part_id: int) -> PartStock | None:
        row = db.execute("SELECT payload FROM stock_observations WHERE part_id=?", (part_id,)).fetchone()
        return PartStock.model_validate_json(row[0]) if row else None

    def revision(self, db) -> int:
        return db.execute("SELECT revision FROM stock_ordering WHERE id=1").fetchone()[0]

    async def read_committed(self) -> tuple[int, dict[int, PartStock], set[int]]:
        def read(db):
            return self.revision(db), self.load(db), self.failures(db)

        if self._memory is not None:
            # Demo mode uses a single connection.
            async with self._gate:
                return read(self._memory)
        # A file-backed read transaction sees the last commit, not the stock
        # writer's uncommitted state. Retry briefly if SQLite is committing.
        for attempt in range(6):
            try:
                with self.connection() as db:
                    db.execute("BEGIN")
                    return read(db)
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 5:
                    raise
                await asyncio.sleep(0.01)
        raise AssertionError("unreachable")

    def failures(self, db) -> set[int]:
        return {row[0] for row in db.execute("SELECT part_id FROM stock_failures")}

    def failed(self, db, part_id: int, message: str):
        db.execute("INSERT OR REPLACE INTO stock_failures VALUES (?, ?)", (part_id, message))
        # Failed foreground reads also invalidate an in-flight background read.
        db.execute("UPDATE stock_ordering SET revision=revision+1 WHERE id=1")

    def clear_failure(self, db, part_id: int):
        db.execute("DELETE FROM stock_failures WHERE part_id=?", (part_id,))

    def save(self, db, stock: PartStock, *, advance: bool = True) -> PartStock:
        if advance:
            db.execute("UPDATE stock_ordering SET revision=revision+1 WHERE id=1")
        revision = self.revision(db) if advance else int(stock.stock_revision)
        stock = stock.model_copy(update={"stock_revision": str(revision)})
        db.execute("INSERT OR REPLACE INTO stock_observations VALUES (?, ?)",
                   (stock.id, stock.model_dump_json()))
        return stock

    def close(self):
        if self._memory is not None:
            self._memory.close()
