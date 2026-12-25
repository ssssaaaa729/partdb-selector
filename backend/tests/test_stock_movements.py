"""Ticket 05 API tests against a CONTROLLED fake atomic writer, not Part-DB proof.

Run centrally after all tickets. These tests never contact a real upstream.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import contextmanager
from threading import Event, Lock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings
from app.movements import StockTarget, StockWriteReceipt, VerifiedStockCapabilities
from app.partdb import PartDBClient
from conftest import auth_header


class ControlledAtomicWriter:
    capabilities = VerifiedStockCapabilities(
        evidence_reference="TEST-DOUBLE-ONLY-not-PartDB-verification",
        atomic_owner_unit_mode_and_balance=True, concurrent_external_writes=True,
        durable_operation_identity=True, authoritative_operation_lookup=True, least_privilege=True,
    )

    def __init__(self):
        self.targets = {
            501: StockTarget(part_id=77, record_id=501, location="A02-H1-L5", unit="piece",
                             mode="counted", amount=8, version="1"),
            502: StockTarget(part_id=77, record_id=502, location="A10-H3-L7", unit="piece",
                             mode="counted", amount=3, version="1"),
            503: StockTarget(part_id=77, record_id=503, location="A11-H1-L4", unit="piece",
                             mode="unknown", amount=None, version="1"),
            601: StockTarget(part_id=88, record_id=601, location="OTHER", unit="piece",
                             mode="counted", amount=10, version="1"),
        }
        self.calls = []
        self.receipts = {}
        self.lock = Lock()
        self.hold = None
        self.before_execute = None
        self.lose_response = False
        self.read_fail_after = False
        self.http_read_fail = False
        self.bad_receipt = False

    def change(self, record_id=501, **changes):
        old = self.targets[record_id]
        self.targets[record_id] = old.model_copy(update={"version": str(int(old.version) + 1), **changes})

    async def read_target(self, record_id):
        return self.targets[record_id]

    async def execute(self, part_id, command, expected):
        self.calls.append(command)
        if self.hold:
            entered, release = self.hold
            entered.set()
            await asyncio.to_thread(release.wait, 5)
        with self.lock:
            if command.operation_id in self.receipts:
                return self.receipts[command.operation_id]
            if self.before_execute:
                action, self.before_execute = self.before_execute, None
                action()
            current = self.targets[command.record_id]
            code = "ok"
            if current.part_id != part_id:
                code = "target_mismatch"
            elif current.mode == "unknown":
                code = "unknown_stock"
            elif current.unit != "piece":
                code = "unsupported_unit"
            elif command.direction == "take" and current.amount < command.quantity:
                code = "insufficient_stock"
            elif current.version != expected.version:
                code = "target_changed"
            before, after = current.amount, current.amount
            if code == "ok":
                after = before + (-command.quantity if command.direction == "take" else command.quantity)
                self.change(command.record_id, amount=after)
            receipt = StockWriteReceipt(**command.model_dump(), part_id=part_id,
                                        status="succeeded" if code == "ok" else "rejected", code=code,
                                        evidence_reference=f"test-receipt-{command.operation_id}",
                                        location=current.location, before_amount=before, after_amount=after)
            self.receipts[command.operation_id] = receipt
            self.http_read_fail = self.read_fail_after
            if self.lose_response:
                raise TimeoutError("synthetic secret must not escape")
            if self.bad_receipt:
                return receipt.model_copy(update={"record_id": 999})
            return receipt

    async def lookup(self, operation_id):
        # Ticket 05 must never call lookup or automatically retry execute.
        raise AssertionError("lookup belongs to ticket 06")


@contextmanager
def command_site(monkeypatch, tmp_path, writer=None, *, enabled=True, auth_mode="proxy", upstream_concurrency=8):
    writer = writer or ControlledAtomicWriter()

    async def source(request):
        if request.url.path == "/api/info":
            return httpx.Response(200, json={"version": "test-only"})
        if request.url.path == "/api/parts/77":
            if writer.http_read_fail:
                return httpx.Response(503)
            lots = [{"id": target.record_id, "amount": target.amount,
                     "instock_unknown": target.mode == "unknown",
                     "storage_location": {"id": target.record_id, "name": target.location}}
                    for target in writer.targets.values() if target.part_id == 77]
            return httpx.Response(200, json={"id": 77, "name": "AD8000", "partLots": lots})
        if request.url.path == "/api/parts":
            # Detail first resolves the part from the catalog. An empty catalog
            # falsely turns recovery's detail assertion into a 404/KeyError.
            return httpx.Response(200, json={"hydra:member": [
                {"id": 77, "name": "AD8000"}], "hydra:totalItems": 1})
        return httpx.Response(200, json={"hydra:member": [], "hydra:totalItems": 0})

    monkeypatch.setattr(main, "PartDBClient", lambda *args, **kwargs:
                        PartDBClient(*args, **kwargs, transport=httpx.MockTransport(source)))
    settings = Settings(_env_file=None, demo_mode=False, auth_mode=auth_mode,
                        basic_auth_user="lab", basic_auth_password="secret",
                        partdb_base_url="https://test-partdb.invalid", partdb_readonly_token="synthetic-read-secret",
                        stock_write_enabled=enabled, stock_journal_path=str(tmp_path / "operations.sqlite3"),
                        stock_public_origin="https://selector.test", request_retries=0,
                        upstream_concurrency=upstream_concurrency)
    app = main.create_app(settings, stock_writer=writer)
    with TestClient(app) as client:
        yield client, writer, app


def command(**changes):
    return {"operation_id": str(uuid4()), "record_id": 501, "direction": "take", "quantity": 2, **changes}


def post(client, payload, **kwargs):
    headers = {"Origin": "https://selector.test", "X-Selector-Stock-Command": "1"}
    headers.update(kwargs.pop("headers", {}))
    return client.post("/api/parts/77/stock-movements", json=payload, headers=headers, **kwargs)


def test_success_take_to_zero_return_and_exact_record(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, app):
        take = command(quantity=8)
        result = post(client, take).json()
        assert (result["status"], result["before_amount"], result["after_amount"]) == ("succeeded", 8, 0)
        assert result["location"] == "A02-H1-L5"
        records = {record["record_id"]: record for record in result["stock"]["stock_by_location"]}
        assert records[501]["amount"] == 0
        assert records[502]["amount"] == 3
        assert records[503]["stock_state"] == "unknown"
        returned = post(client, command(direction="return", quantity=5)).json()
        assert (returned["status"], returned["after_amount"]) == ("succeeded", 5)
        assert returned["stock"]["stock"] == 8
        assert int(returned["stock"]["stock_revision"]) > int(result["stock"]["stock_revision"])
        persisted = app.state.stock_movements.get(take["operation_id"])
        assert persisted.status == "succeeded"
        assert persisted.location == "A02-H1-L5"
        assert persisted.created_at and persisted.updated_at
        assert persisted.stock is None  # The journal is NOT a second inventory balance cache.


@pytest.mark.parametrize("quantity", [0, -1, 1.5, 1.0, "2", "", "abc", None, True, 9007199254740992])
def test_quantity_is_a_strict_safe_positive_integer(monkeypatch, tmp_path, quantity):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        assert post(client, command(quantity=quantity)).status_code == 422
        assert not writer.calls


@pytest.mark.parametrize("changes", [{"record_id": 0}, {"record_id": True}, {"record_id": "501"},
                                     {"record_id": 9007199254740992}, {"direction": "patch"},
                                     {"operation_id": "short"}, {"url": "https://evil.invalid"}])
def test_command_cannot_be_a_generic_write_proxy(monkeypatch, tmp_path, changes):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        assert post(client, command(**changes)).status_code == 422
        assert not writer.calls


@pytest.mark.parametrize("target,code", [({"part_id": 88}, "target_mismatch"),
    ({"unit": "unsupported"}, "unsupported_unit"), ({"unit": "unverified"}, "unsupported_unit"),
    ({"mode": "unknown", "amount": None}, "unknown_stock"), ({"amount": 0}, "insufficient_stock")])
def test_live_target_validation_not_snapshot_authorization(monkeypatch, tmp_path, target, code):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        writer.change(**target)
        result = post(client, command()).json()
        assert (result["status"], result["code"]) == ("rejected", code)
        assert not writer.calls


def test_missing_or_forged_target_never_writes(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        assert post(client, command(record_id=601)).json()["code"] == "target_mismatch"
        assert post(client, command(record_id=999)).json()["code"] == "target_unavailable"
        assert not writer.calls


@pytest.mark.parametrize("changes,code", [({"amount": 1}, "insufficient_stock"),
    ({"mode": "unknown", "amount": None}, "unknown_stock"),
    ({"unit": "unsupported"}, "unsupported_unit"), ({"location": "MOVED"}, "target_changed")])
def test_external_race_is_rejected_atomically(monkeypatch, tmp_path, changes, code):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        writer.before_execute = lambda: writer.change(**changes)
        result = post(client, command()).json()
        assert (result["status"], result["code"]) == ("rejected", code)
        assert len(writer.calls) == 1
        assert writer.targets[502].amount == 3


def test_same_id_same_command_is_durable_but_changed_command_conflicts(monkeypatch, tmp_path):
    writer = ControlledAtomicWriter()
    original = command()
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        assert post(client, original).json()["status"] == "succeeded"
        assert post(client, original).json()["status"] == "succeeded"
        for changes in [{"quantity": 3}, {"direction": "return"}, {"record_id": 502}]:
            assert post(client, {**original, **changes}).status_code == 409
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        assert post(client, original).json()["status"] == "succeeded"
    assert len(writer.calls) == 1
    assert writer.targets[501].amount == 6


def test_pending_is_durable_blocks_same_record_not_other_records(monkeypatch, tmp_path):
    writer = ControlledAtomicWriter()
    writer.lose_response = True
    original = command()
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        first = post(client, original)
        assert first.status_code == 202
        assert first.json()["status"] == "pending"
        assert "synthetic secret" not in first.text
        assert post(client, command()).json()["detail"]["code"] == "record_pending"
        writer.lose_response = False
        assert post(client, command(record_id=502, quantity=1)).json()["status"] == "succeeded"
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        assert post(client, original).json()["status"] == "pending"
        assert post(client, command()).status_code == 409
        assert 501 in client.get("/api/parts/77/stock").json()["pending_record_ids"]
    assert len([call for call in writer.calls if call.record_id == 501]) == 1
    assert writer.targets[501].amount == 6


def test_duplicate_and_new_command_race_cannot_double_execute(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        entered, release = Event(), Event()
        writer.hold = entered, release
        original = command()
        with ThreadPoolExecutor(max_workers=2) as pool:
            running = pool.submit(post, client, original)
            try:
                assert entered.wait(3)
                assert post(client, original).status_code == 202
                assert post(client, command()).status_code == 409
                assert post(client, {**original, "quantity": 3}).status_code == 409
            finally:
                release.set()
            assert running.result(timeout=5).json()["status"] == "succeeded"
        assert len(writer.calls) == 1


def test_confirmed_write_and_failed_balance_read_stays_successful(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, app):
        before = client.get("/api/parts/77/stock").json()
        writer.read_fail_after = True
        payload = command()
        result = post(client, payload).json()
        assert result["status"] == "succeeded"
        assert result["after_amount"] == 6
        assert result["stock"]["stock"] is None
        assert result["stock"]["stock_stale"] is True
        assert int(result["stock"]["stock_revision"]) > int(before["stock_revision"])
        assert result["stock"]["stock_by_location"][0]["amount"] is None
        assert app.state.stock_movements.get(payload["operation_id"]).status == "succeeded"
        assert post(client, payload).json()["status"] == "succeeded"
        assert len(writer.calls) == 1


def test_unbound_receipt_is_pending_never_false_success(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        writer.bad_receipt = True
        result = post(client, command())
        assert result.status_code == 202
        assert result.json()["status"] == "pending"
        assert post(client, command()).status_code == 409


def test_site_auth_and_origin_and_custom_header_are_required(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path, auth_mode="basic") as (client, writer, _):
        assert post(client, command()).status_code == 401
        auth = auth_header()
        assert client.post("/api/parts/77/stock-movements", json=command(), headers=auth).status_code == 403
        assert post(client, command(), headers={**auth, "Origin": "https://evil.invalid"}).status_code == 403
        assert post(client, command(), headers={**auth, "Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert post(client, command(), headers={**auth, "X-Selector-Stock-Command": ""}).status_code == 403
        assert not writer.calls
        assert post(client, command(), headers=auth).json()["status"] == "succeeded"


def test_env_flag_or_read_client_does_not_unlock_unverified_upstream(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path, enabled=False) as (client, writer, _):
        assert post(client, command()).json()["detail"]["code"] == "stock_write_disabled"
        assert not writer.calls
    app = main.create_app(Settings(_env_file=None, demo_mode=True, auth_mode="proxy", stock_write_enabled=True))
    with TestClient(app) as client:
        response = client.post("/api/parts/77/stock-movements", json=command(), headers={
            "Origin": "http://testserver", "X-Selector-Stock-Command": "1"})
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "stock_write_disabled"


def test_pending_record_claim_is_shared_by_two_selector_instances(monkeypatch, tmp_path):
    writer = ControlledAtomicWriter()
    entered, release = Event(), Event()
    writer.hold = entered, release
    with command_site(monkeypatch, tmp_path, writer) as (first, _, _):
        with command_site(monkeypatch, tmp_path, writer) as (second, _, _):
            original = command()
            with ThreadPoolExecutor(max_workers=1) as pool:
                running = pool.submit(post, first, original)
                try:
                    assert entered.wait(3)
                    assert post(second, original).status_code == 202
                    assert post(second, command()).json()["detail"]["code"] == "record_pending"
                finally:
                    release.set()
                assert running.result(timeout=5).json()["status"] == "succeeded"
    assert len(writer.calls) == 1


def test_stock_read_during_write_cannot_publish_prewrite_balance(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        before = client.get("/api/parts/77/stock").json()
        entered, release = Event(), Event()
        writer.hold = entered, release
        with ThreadPoolExecutor(max_workers=2) as pool:
            running = pool.submit(post, client, command())
            assert entered.wait(3)
            read = pool.submit(client.get, "/api/parts/77/stock")
            try:
                with pytest.raises(FutureTimeout):
                    read.result(timeout=0.1)
            finally:
                release.set()
            assert running.result(timeout=5).json()["status"] == "succeeded"
            observed = read.result(timeout=5).json()
        record = next(item for item in observed["stock_by_location"] if item["record_id"] == 501)
        assert record["amount"] == 6
        assert int(observed["stock_revision"]) > int(before["stock_revision"])


def test_return_cannot_overflow_safe_integer_balance(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        writer.change(amount=9007199254740991)
        result = post(client, command(direction="return", quantity=1)).json()
        assert (result["status"], result["code"]) == ("rejected", "quantity_overflow")
        assert not writer.calls


def test_stock_receipt_reads_record_units_with_bounded_overlap(monkeypatch, tmp_path):
    writer = ControlledAtomicWriter()
    active = peak = 0

    async def read_target(record_id):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.04)
            if record_id == 502:
                raise TimeoutError("unavailable unit")
            return writer.targets[record_id]
        finally:
            active -= 1

    writer.read_target = read_target
    with command_site(monkeypatch, tmp_path, writer, upstream_concurrency=2) as (client, _, _):
        result = post(client, command(quantity=2)).json()
    assert result["status"] == "succeeded"
    assert result["after_amount"] == 6
    assert len(writer.calls) == 1
    assert {row["record_id"]: row["quantity_unit"] for row in result["stock"]["stock_by_location"]} == {
        501: "piece", 502: "unverified", 503: "piece",
    }
    assert peak == 2
