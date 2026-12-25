"""Contract tests for the HTTP SafeStockWriter adapter (MockTransport only).

These tests prove adapter serialization, strict receipt handling, and
no-retry behavior. They are not Part-DB integration evidence.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.errors import UpstreamError
from app.models import StockMovementCommand
from app.movements import StockTarget, StockWriteReceipt, VerifiedStockCapabilities
from app.partdb_stock import PartDBStockWriter


TOKEN = "tcp_write_secret_should_not_leak"
BASE = "https://partdb.example"
TARGET = StockTarget(
    part_id=77,
    record_id=501,
    location="Rack A → D21",
    unit="piece",
    mode="counted",
    amount=8,
    version="v1-1-1-1",
)
COMMAND = StockMovementCommand(
    operation_id="operation-0000000001",
    record_id=501,
    direction="take",
    quantity=2,
)


def receipt_payload(**changes):
    payload = {
        "operation_id": COMMAND.operation_id,
        "part_id": 77,
        "record_id": 501,
        "direction": "take",
        "quantity": 2,
        "status": "succeeded",
        "code": "ok",
        "evidence_reference": "stock-operation:1",
        "location": TARGET.location,
        "before_amount": 8,
        "after_amount": 6,
    }
    payload.update(changes)
    return payload


def run_with_handler(handler, action):
    async def run():
        writer = PartDBStockWriter(
            BASE,
            TOKEN,
            evidence_reference="local-contract-test-only",
            transport=httpx.MockTransport(handler),
        )
        try:
            return await action(writer)
        finally:
            await writer.aclose()

    return asyncio.run(run())


def test_read_target_uses_live_endpoint_and_validates_shape():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=TARGET.model_dump())

    result = run_with_handler(handler, lambda writer: writer.read_target(501))
    assert result == TARGET
    assert len(seen) == 1
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/selector-stock-targets/501"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_read_target_rejects_malformed_response_without_leaking_body():
    secret = "upstream-body-secret"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f"{secret}: not json")

    with pytest.raises(UpstreamError) as exc:
        run_with_handler(handler, lambda writer: writer.read_target(501))
    assert "secret" not in str(exc.value)
    assert "secret" not in exc.value.message
    assert exc.value.__cause__ is None


def test_execute_posts_exact_command_and_returns_bound_receipt():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=receipt_payload())

    def action(writer):
        async def call():
            return await writer.execute(77, COMMAND, TARGET)

        return call()

    result = run_with_handler(handler, action)
    assert isinstance(result, StockWriteReceipt)
    assert result == StockWriteReceipt(**receipt_payload())
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url.path == "/api/selector-stock-operations"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["accept"] == "application/json"
    body = json.loads(request.content)
    assert body == {
        "operation_id": COMMAND.operation_id,
        "part_id": 77,
        "record_id": 501,
        "direction": "take",
        "quantity": 2,
        "expected": TARGET.model_dump(),
    }


def test_execute_timeout_is_ambiguous_and_never_retried():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ReadTimeout("synthetic-timeout-secret")

    with pytest.raises(UpstreamError) as exc:
        run_with_handler(
            handler,
            lambda writer: writer.execute(77, COMMAND, TARGET),
        )
    assert len(calls) == 1
    assert exc.value.code == "upstream_timeout"
    assert "secret" not in exc.value.message
    assert exc.value.__cause__ is None


def test_execute_server_error_is_ambiguous_and_never_retried():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503, json={"detail": "secret failure body"})

    with pytest.raises(UpstreamError) as exc:
        run_with_handler(
            handler,
            lambda writer: writer.execute(77, COMMAND, TARGET),
        )
    assert len(calls) == 1
    assert exc.value.code == "upstream_unavailable"
    assert "secret" not in exc.value.message
    assert exc.value.__cause__ is None


def test_lookup_reads_operation_specific_receipt_and_missing_stays_unknown():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(COMMAND.operation_id):
            return httpx.Response(200, json=receipt_payload())
        return httpx.Response(404, json={"error": {"code": "operation_not_found"}})

    found = run_with_handler(handler, lambda writer: writer.lookup(COMMAND.operation_id))
    assert found == StockWriteReceipt(**receipt_payload())

    with pytest.raises(UpstreamError) as exc:
        run_with_handler(handler, lambda writer: writer.lookup("operation-missing-0001"))
    assert exc.value.code == "operation_not_found"


def test_adapter_declares_explicit_evidence_reference():
    writer = PartDBStockWriter(BASE, TOKEN, evidence_reference="controlled-instance-run-42")
    try:
        assert isinstance(writer.capabilities, VerifiedStockCapabilities)
        assert writer.capabilities.evidence_reference == "controlled-instance-run-42"
        assert writer.capabilities.atomic_owner_unit_mode_and_balance is True
    finally:
        asyncio.run(writer.aclose())



def test_adapter_rejects_blank_token_or_evidence():
    with pytest.raises(ValueError):
        PartDBStockWriter(BASE, "   ", evidence_reference="evidence-1")
    with pytest.raises(ValueError):
        PartDBStockWriter(BASE, TOKEN, evidence_reference="   ")


@pytest.mark.parametrize("status,expected_code", [(400, "upstream_denied"), (401, "upstream_denied"),
    (403, "upstream_denied"), (404, "upstream_denied"), (409, "operation_conflict"),
    (422, "upstream_denied")])
def test_definitive_http_rejection_never_occupies_pending(status, expected_code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "secret upstream body"})

    result = run_with_handler(
        handler,
        lambda writer: writer.execute(77, COMMAND, TARGET),
    )
    assert result.status == "rejected"
    assert result.code == expected_code
    assert result.evidence_reference.startswith(f"http-rejected:{status}:")
    assert "secret" not in result.evidence_reference


def test_authoritative_rejection_snapshot_and_new_codes_are_accepted():
    from app.movements import apply_receipt
    from app.models import StockMovementResult

    for code in ("quantity_overflow", "location_full"):
        def handler(request: httpx.Request, code=code) -> httpx.Response:
            return httpx.Response(200, json=receipt_payload(
                status="rejected",
                code=code,
                evidence_reference="stock-operation:9",
                before_amount=None,
                after_amount=None,
                confirmed_amount=7,
                target_observed_at="2026-12-24T12:00:00+00:00",
            ))

        receipt = run_with_handler(handler, lambda writer: writer.lookup(COMMAND.operation_id))
        pending = StockMovementResult(
            operation_id=COMMAND.operation_id, part_id=77, record_id=501,
            direction="take", quantity=2, status="pending", code="pending",
            message="pending", created_at="2026-12-24T00:00:00+00:00",
            updated_at="2026-12-24T00:00:00+00:00",
        )
        applied = apply_receipt(pending, receipt)
        assert applied.status == "rejected" and applied.code == code
        assert applied.confirmed_amount == 7
        assert applied.target_observed_at == "2026-12-24T12:00:00+00:00"


def test_create_app_does_not_auto_install_writer(monkeypatch, tmp_path):
    import app.main as main_module
    from fastapi.testclient import TestClient
    from app.config import Settings

    class DummyReadClient:
        def __init__(self, *args, **kwargs):
            pass

        async def aclose(self):
            pass

    class DummyCatalog:
        def __init__(self, settings, client):
            pass

        def start(self):
            pass

        async def aclose(self):
            pass

    monkeypatch.setattr(main_module, "PartDBClient", DummyReadClient)
    monkeypatch.setattr(main_module, "CatalogService", DummyCatalog)
    settings = Settings(
        _env_file=None, demo_mode=False, auth_mode="proxy",
        partdb_base_url="https://partdb.example", partdb_readonly_token="read-token",
        stock_write_enabled=True, stock_journal_path=str(tmp_path / "operations.sqlite3"),
        stock_public_origin="https://selector.example",
    )
    with TestClient(main_module.create_app(settings)) as client:
        assert client.app.state.stock_movements.writer is None
        assert client.app.state.stock_movements.enabled is False
