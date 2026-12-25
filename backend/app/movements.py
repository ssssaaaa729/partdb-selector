"""Controlled stock commands and recovery.

A server-injected SafeStockWriter is required; PartDBStockWriter is the local
Part-DB extension adapter. It remains uninstalled unless configured explicitly.

A verified adapter must atomically revalidate the whole target (owner, piece unit,
counting mode, version/location and balance) and apply a single delta. A process
lock or a fresh GET followed by an absolute PATCH does NOT satisfy this contract.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .concurrency import map_bounded
from .config import Settings
from .errors import ResourceNotFound, UpstreamError
from .models import MAX_SAFE_INTEGER, LocationStock, PartStock, StockMovementCommand, StockMovementResult
from .service import CatalogService


class VerifiedStockCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    # Evidence must cover ALL entry points, including Part-DB's own UI.
    evidence_reference: str = Field(min_length=1)
    atomic_owner_unit_mode_and_balance: Literal[True]
    concurrent_external_writes: Literal[True]
    durable_operation_identity: Literal[True]
    authoritative_operation_lookup: Literal[True]
    least_privilege: Literal[True]

    @field_validator("evidence_reference")
    @classmethod
    def evidence_reference_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("evidence_reference must not be blank")
        return value


class StockTarget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    part_id: int = Field(strict=True, gt=0)
    record_id: int = Field(strict=True, gt=0)
    location: str
    # A canonical, verified classification, NOT a label guessed by Selector.
    unit: Literal["piece", "unsupported", "unverified"]
    mode: Literal["counted", "unknown", "invalid"]
    amount: int | None = Field(default=None, strict=True, ge=0, le=MAX_SAFE_INTEGER)
    version: str = Field(min_length=1)


ReceiptCode = Literal["ok", "insufficient_stock", "target_changed", "unsupported_unit",
                      "unknown_stock", "target_mismatch", "upstream_denied", "pending",
                      "quantity_overflow", "location_full", "operation_conflict"]


class StockWriteReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    operation_id: str
    part_id: int
    record_id: int
    direction: Literal["take", "return"]
    quantity: int = Field(strict=True, gt=0, le=MAX_SAFE_INTEGER)
    status: Literal["succeeded", "rejected", "pending"]
    code: ReceiptCode
    # An authoritative per-operation result, never inferred from a balance.
    evidence_reference: str | None = None
    location: str | None = None
    before_amount: int | None = Field(default=None, strict=True, ge=0, le=MAX_SAFE_INTEGER)
    after_amount: int | None = Field(default=None, strict=True, ge=0, le=MAX_SAFE_INTEGER)
    # Authoritative rejection snapshot (never inferred from a later balance).
    confirmed_amount: int | None = Field(default=None, strict=True, ge=0, le=MAX_SAFE_INTEGER)
    target_observed_at: str | None = None


class SafeStockWriter(Protocol):
    """Server-injected only; no user-controlled URLs, headers, PATCH bodies or credentials.

    read_target must use live authoritative data (not a catalog cache).
    execute must atomically compare expected's entire target, reject mode/unit/owner
    races and overdrafts, and durably associate command.operation_id with its result.
    It must NOT retry ambiguous writes. A timeout/exception is ambiguous; definitive
    non-execution must be returned as a rejected receipt. Credentials stay inside
    the adapter. lookup must prove this exact operation, not compare balances.
    Recovery uses lookup only; execute is never automatically replayed.
    """
    capabilities: VerifiedStockCapabilities

    async def read_target(self, record_id: int) -> StockTarget: ...
    async def execute(self, part_id: int, command: StockMovementCommand,
                      expected: StockTarget) -> StockWriteReceipt: ...
    async def lookup(self, operation_id: str) -> StockWriteReceipt: ...


MESSAGES = {
    "ok": "操作已确认成功",
    "pending": "正在核实本次操作结果，请勿重复提交；当前未自动重发",
    "insufficient_stock": "实时库存不足，本次未执行，请核对最新可用数量后重新确认",
    "target_changed": "库存记录已变化，本次未执行，请刷新并重新确认",
    "target_mismatch": "库存记录不属于所选器件，本次未执行",
    "unsupported_unit": "该库存记录尚未验证为按个计数，本次未执行",
    "unknown_stock": "该记录已改为免计数取用，无需提交数量，本次未执行",
    "upstream_denied": "上游拒绝本次操作，未执行，请联系维护者",
    "target_unavailable": "无法核实目标记录，本次未发送数量变更",
    "quantity_overflow": "数量超出安全整数范围，本次未执行",
    "location_full": "该库存位置已标记为已满，本次未执行，请更换库存位置后重试",
    "operation_conflict": "同一操作标识已用于不同库存命令，本次未执行",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_command(part_id: int, command: StockMovementCommand) -> str:
    return json.dumps({"part_id": part_id, **command.model_dump()}, sort_keys=True, separators=(",", ":"))


def operation_identity(result: StockMovementResult | StockWriteReceipt) -> tuple:
    return (result.operation_id, result.part_id, result.record_id, result.direction, result.quantity)


def apply_receipt(result: StockMovementResult, receipt: StockWriteReceipt) -> StockMovementResult:
    # Revalidate even injected model instances (model_copy can bypass validation).
    receipt = StockWriteReceipt.model_validate(receipt.model_dump())
    if operation_identity(receipt) != operation_identity(result):
        raise ValueError("unbound receipt")
    if receipt.status == "pending":
        if receipt.code != "pending":
            raise ValueError("inconsistent pending receipt")
        return result
    if not receipt.evidence_reference or not receipt.evidence_reference.strip():
        raise ValueError("unproven result")
    if receipt.status == "succeeded":
        if receipt.code != "ok" or not receipt.location or not receipt.location.strip():
            raise ValueError("incomplete receipt")
        if receipt.before_amount is None or receipt.after_amount is None:
            raise ValueError("missing proven historical amounts")
        if receipt.before_amount is not None and receipt.after_amount is not None:
            delta = -result.quantity if result.direction == "take" else result.quantity
            if receipt.after_amount != receipt.before_amount + delta:
                raise ValueError("inconsistent receipt")
    elif (receipt.code in {"ok", "pending"}
          or (receipt.before_amount is not None and receipt.after_amount is not None
              and receipt.before_amount != receipt.after_amount)):
        raise ValueError("inconsistent rejection")
    updates = {
        "status": receipt.status, "code": receipt.code, "message": MESSAGES[receipt.code],
        "updated_at": now(), "location": receipt.location,
        "before_amount": receipt.before_amount, "after_amount": receipt.after_amount,
    }
    if receipt.status == "rejected":
        if receipt.confirmed_amount is not None:
            updates["confirmed_amount"] = receipt.confirmed_amount
        elif (receipt.code == "insufficient_stock" and receipt.before_amount is not None
              and receipt.after_amount == receipt.before_amount):
            updates["confirmed_amount"] = receipt.before_amount
        if receipt.target_observed_at:
            updates["target_observed_at"] = receipt.target_observed_at
    return result.model_copy(update=updates)


class StockJournal:
    """Durable dedupe and pending-record protection, not an inventory balance ledger.

    All Selector processes for one site MUST share this local SQLite file. Never
    rotate/delete/replace it to clear a lock, and never use :memory: or network FS.
    A committed pending row exists BEFORE anything can be sent to the upstream.
    """
    def __init__(self, path: str):
        self.path = str(Path(path).resolve())
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS stock_operations (
                    operation_id TEXT PRIMARY KEY,
                    command TEXT NOT NULL,
                    part_id INTEGER NOT NULL,
                    record_id INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','succeeded','rejected')),
                    result TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS stock_one_pending_per_record
                    ON stock_operations(record_id) WHERE status='pending';
                CREATE TABLE IF NOT EXISTS stock_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    result TEXT NOT NULL,
                    evidence_reference TEXT
                );
            """)
            # Serialize the additive migration across restarting Selector processes.
            db.execute("BEGIN IMMEDIATE")
            try:
                if "evidence_reference" not in {row[1] for row in db.execute("PRAGMA table_info(stock_events)")}:
                    db.execute("ALTER TABLE stock_events ADD COLUMN evidence_reference TEXT")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            yield db
        finally:
            db.close()

    def get(self, operation_id: str) -> StockMovementResult:
        with self.connect() as db:
            row = db.execute("SELECT result FROM stock_operations WHERE operation_id=?", (operation_id,)).fetchone()
        if row is None:
            raise ResourceNotFound("未找到该操作记录")
        return StockMovementResult.model_validate_json(row["result"])

    def pending_records(self, part_id: int) -> list[int]:
        with self.connect() as db:
            return [row[0] for row in db.execute(
                "SELECT record_id FROM stock_operations WHERE part_id=? AND status='pending'", (part_id,))]

    def pending_operations(self, part_id: int) -> list[StockMovementResult]:
        with self.connect() as db:
            return [StockMovementResult.model_validate_json(row[0]) for row in db.execute(
                "SELECT result FROM stock_operations WHERE part_id=? AND status='pending' ORDER BY operation_id",
                (part_id,))]

    def history(self, limit: int = 200) -> list[StockMovementResult]:
        with self.connect() as db:
            rows = db.execute("SELECT result FROM stock_operations").fetchall()
        results = [StockMovementResult.model_validate_json(row[0]) for row in rows]
        results.sort(key=lambda item: datetime.fromisoformat(item.updated_at), reverse=True)
        return results[:max(1, min(limit, 200))]

    def claim(self, part_id: int, command: StockMovementCommand) -> tuple[StockMovementResult, bool]:
        body = canonical_command(part_id, command)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT command,result FROM stock_operations WHERE operation_id=?",
                                 (command.operation_id,)).fetchone()
                if row:
                    if row["command"] != body:
                        raise UpstreamError("operation_conflict", "同一操作标识不能用于不同命令", 409)
                    result = StockMovementResult.model_validate_json(row["result"])
                    db.commit()
                    return result, False
                if db.execute("SELECT 1 FROM stock_operations WHERE record_id=? AND status='pending'",
                              (command.record_id,)).fetchone():
                    raise UpstreamError("record_pending", "该记录有待确认的操作，正在核实，请勿重新提交", 409)
                timestamp = now()
                result = StockMovementResult(**command.model_dump(), part_id=part_id, status="pending",
                                             code="pending", message=MESSAGES["pending"],
                                             created_at=timestamp, updated_at=timestamp)
                payload = result.model_dump_json()
                db.execute("INSERT INTO stock_operations VALUES (?,?,?,?,?,?)",
                           (command.operation_id, body, part_id, command.record_id, "pending", payload))
                db.execute("INSERT INTO stock_events(operation_id,recorded_at,result) VALUES (?,?,?)",
                           (command.operation_id, timestamp, payload))
                db.commit()
                return result, True
            except BaseException:
                db.rollback()
                raise

    def save(self, result: StockMovementResult, evidence_reference: str | None = None) -> StockMovementResult:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                original = db.execute("SELECT result FROM stock_operations WHERE operation_id=?",
                                      (result.operation_id,)).fetchone()
                if original is None:
                    raise ResourceNotFound("未找到该操作记录")
                saved = StockMovementResult.model_validate_json(original[0])
                if operation_identity(saved) != operation_identity(result):
                    raise ValueError("unbound journal result")
                # Terminal results can never be overwritten by a duplicate request.
                changed = db.execute("UPDATE stock_operations SET status=?,result=? WHERE operation_id=? AND status='pending'",
                                     (result.status, result.model_dump_json(), result.operation_id)).rowcount
                if changed:
                    db.execute("INSERT INTO stock_events(operation_id,recorded_at,result,evidence_reference) VALUES (?,?,?,?)",
                               (result.operation_id, result.updated_at, result.model_dump_json(), evidence_reference))
                db.commit()
                return result if changed else saved
            except BaseException:
                db.rollback()
                raise


class StockMovementService:
    def __init__(self, settings: Settings, catalog: CatalogService, writer: SafeStockWriter | None = None):
        self.settings, self.catalog, self.writer = settings, catalog, writer
        self.journal: StockJournal | None = None
        self.enabled = False
        self.reason = "安全写入能力尚未验证，暂不开放数量提交"
        # Recovery must survive disabling new writes. Only reopen an explicitly
        # configured existing journal; default-off startup creates no journal.
        path = settings.stock_journal_path
        valid_path = bool(path and path != ":memory:" and Path(path).is_absolute())
        if valid_path and Path(path).is_file():
            self.journal = StockJournal(path)
        # A boolean alone cannot install or validate a writer.
        if not settings.stock_write_enabled or writer is None:
            return
        if not isinstance(getattr(writer, "capabilities", None), VerifiedStockCapabilities):
            return
        if not valid_path:
            raise RuntimeError("安全写入需要持久化流水绝对路径")
        origin = settings.stock_public_origin
        if not origin or origin.rstrip("/") != normalized_origin(origin):
            raise RuntimeError("安全写入需要明确的公开站点 Origin")
        self.journal = self.journal or StockJournal(path)
        self.enabled, self.reason = True, ""

    async def decorate(self, stock: PartStock) -> PartStock:
        # Add permissions/locks to responses, never use catalog fields to authorize a write.
        updates = {"stock_write_enabled": self.enabled, "stock_write_reason": self.reason or None,
                   "pending_record_ids": self.journal.pending_records(stock.id) if self.journal else []}
        writer = self.writer
        if self.enabled and writer:
            async def verify_unit(record: LocationStock) -> LocationStock:
                unit = "unverified"
                if record.record_id is not None:
                    try:
                        target = await asyncio.wait_for(writer.read_target(record.record_id),
                                                        self.settings.request_timeout_seconds)
                        if target.part_id == stock.id and target.record_id == record.record_id:
                            unit = target.unit
                    except Exception:
                        pass  # Read permission/freshness failure cannot grant write permission.
                return record.model_copy(update={"quantity_unit": unit})

            records = await map_bounded(stock.stock_by_location, self.settings.upstream_concurrency, verify_unit)
            updates["stock_by_location"] = records
            units = {record.record_id: record.quantity_unit for record in records}
            updates["locations"] = [record.model_copy(update={
                "quantity_unit": units.get(record.record_id, "unverified")}) for record in stock.locations]
        return stock.model_copy(update=updates)

    def get(self, operation_id: str) -> StockMovementResult:
        if self.journal is None:
            raise UpstreamError("stock_write_disabled", self.reason, 503)
        return self.journal.get(operation_id)

    def pending_operations(self, part_id: int) -> list[StockMovementResult]:
        return self.journal.pending_operations(part_id) if self.journal else []

    def history(self, limit: int = 200) -> list[StockMovementResult]:
        return self.journal.history(limit) if self.journal else []

    async def reconcile(self, operation_id: str) -> StockMovementResult:
        result = self.get(operation_id)
        if (result.status == "pending" and self.writer is not None
                and isinstance(getattr(self.writer, "capabilities", None), VerifiedStockCapabilities)):
            try:
                receipt = await asyncio.wait_for(self.writer.lookup(operation_id),
                                                self.settings.request_timeout_seconds)
                verified = apply_receipt(result, receipt)
                if verified.status != "pending":
                    # Orders subsequent inventory observations; never executes a write.
                    async with self.catalog.stock_mutation(result.part_id, result.record_id) as barrier:
                        barrier["invalidate"] = verified.status == "succeeded"
                        self.journal.save(verified, receipt.evidence_reference)
            except Exception:
                # A missing lookup result is NOT proof that execute never happened.
                # No exception text, credentials or evidence are returned to clients.
                pass
            result = self.get(operation_id)  # Read the winner of concurrent reconciliation.
        if result.status == "pending":
            return result
        return await self.with_current_stock(result)

    async def submit(self, part_id: int, command: StockMovementCommand) -> StockMovementResult:
        if not self.enabled or self.writer is None or self.journal is None:
            raise UpstreamError("stock_write_disabled", self.reason, 503)
        result, is_new = self.journal.claim(part_id, command)
        if not is_new:
            # Persisted results only; never execute/replay, including after restart.
            return result.model_copy(update={"stock": None})

        def reject(code: str) -> StockMovementResult:
            return result.model_copy(update={"status": "rejected", "code": code,
                                             "message": MESSAGES[code], "updated_at": now()})

        try:
            target = await asyncio.wait_for(self.writer.read_target(command.record_id),
                                            self.settings.request_timeout_seconds)
            if target.record_id != command.record_id or target.part_id != part_id:
                result = reject("target_mismatch")
            elif target.mode == "unknown":
                result = reject("unknown_stock")
            elif target.unit != "piece":
                result = reject("unsupported_unit")
            elif target.mode != "counted" or target.amount is None:
                result = reject("target_changed")
            elif command.direction == "take" and target.amount < command.quantity:
                result = reject("insufficient_stock")
            elif command.direction == "return" and target.amount + command.quantity > MAX_SAFE_INTEGER:
                result = reject("quantity_overflow")
        except Exception:
            result = reject("target_unavailable")
        if result.status == "rejected":
            if (result.code in {"insufficient_stock", "quantity_overflow"}
                    and target.part_id == part_id and target.record_id == command.record_id):
                result = result.model_copy(update={"location": target.location,
                    "confirmed_amount": target.amount, "target_observed_at": now()})
            self.journal.save(result)
            return await self.with_current_stock(result)

        # The journal claim already protects duplicate submissions across processes.
        # This shared barrier orders observations; the adapter provides atomicity.
        async with self.catalog.stock_mutation(part_id, command.record_id) as barrier:
            barrier["invalidate"] = True
            evidence = None
            try:
                receipt = await asyncio.wait_for(self.writer.execute(part_id, command, target),
                                                 self.settings.request_timeout_seconds)
                result = apply_receipt(result, receipt)
                evidence = receipt.evidence_reference if result.status != "pending" else None
            except Exception:
                # Could have committed. Never log raw exception/receipt or retry a write.
                result = result.model_copy(update={"updated_at": now()})
            barrier["invalidate"] = result.status != "rejected"
            # If this durable save fails the PRE-SEND pending row remains protective.
            result = self.journal.save(result, evidence)
        return await self.with_current_stock(result)

    async def with_current_stock(self, result: StockMovementResult) -> StockMovementResult:
        try:
            stock = await self.catalog.part_stock(result.part_id)
            stock = await self.decorate(stock)
        except Exception:
            # Success remains success. No balance is calculated from stale UI values.
            stock = None
        return result.model_copy(update={"stock": stock})


def normalized_origin(value: str) -> str | None:
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            return None
        if url.path not in {"", "/"} or url.query or url.fragment:
            return None
        port = url.port
        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        return f"{url.scheme}://{host}" + (f":{port}" if port and port != {"http": 80, "https": 443}[url.scheme] else "")
    except ValueError:
        return None
