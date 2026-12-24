"""Ticket 06 recovery contracts. Controlled fixtures ONLY, never real upstream proof.

Written for centralized acceptance; no production adapter is provided by these tests.
"""
from __future__ import annotations

import sqlite3

import pytest

from app.models import StockMovementCommand
from app.movements import StockJournal
from test_stock_movements import ControlledAtomicWriter, command, command_site, post
from conftest import auth_header


class LookupWriter(ControlledAtomicWriter):
    def __init__(self):
        super().__init__()
        self.lookups = []
        self.lookup_changes = None
        self.lookup_error = None

    async def lookup(self, operation_id):
        self.lookups.append(operation_id)
        if self.lookup_error:
            raise self.lookup_error
        receipt = self.receipts[operation_id]  # Missing receipt remains unknown, not rejected.
        return receipt.model_copy(update=self.lookup_changes or {})


def query(client, payload, **kwargs):
    return client.get(f"/api/stock-operations/{payload['operation_id']}", **kwargs)


def events(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT result,evidence_reference FROM stock_events ORDER BY sequence").fetchall()


def test_lost_write_response_reconciles_once_and_preserves_evidence(monkeypatch, tmp_path):
    writer = LookupWriter()
    writer.lose_response = True
    with command_site(monkeypatch, tmp_path, writer) as (client, _, app):
        payload = command()
        assert post(client, payload).json()['status'] == 'pending'
        assert writer.targets[501].amount == 6
        discovery = client.get('/api/parts/77/stock-operations')
        assert discovery.headers['cache-control'] == 'no-store'
        assert [item['operation_id'] for item in discovery.json()] == [payload['operation_id']]
        response = query(client, payload)
        assert response.headers['cache-control'] == 'no-store'
        assert response.json()['status'] == 'succeeded'
        assert response.json()['stock']['pending_record_ids'] == []
        assert 'evidence_reference' not in response.text
        assert 'synthetic secret' not in response.text
        assert events(app.state.stock_movements.journal.path)[-1][1] == f"test-receipt-{payload['operation_id']}"
        assert query(client, payload).json()['status'] == 'succeeded'
        assert post(client, payload).json()['status'] == 'succeeded'
        assert len(writer.calls) == 1
        assert len(writer.lookups) == 1  # Already-terminal queries never call upstream lookup.


def test_equal_balance_is_not_evidence_and_unknown_does_not_forge_events(monkeypatch, tmp_path):
    writer = LookupWriter()
    writer.lose_response = True
    with command_site(monkeypatch, tmp_path, writer) as (client, _, app):
        payload = command()
        post(client, payload)
        writer.receipts.clear()
        writer.change(amount=6)  # Someone else's same-sized change proves nothing.
        before = events(app.state.stock_movements.journal.path)
        for _ in range(3):
            assert query(client, payload).json()['status'] == 'pending'
        assert events(app.state.stock_movements.journal.path) == before
        assert client.get('/api/parts/77/stock').json()['pending_record_ids'] == [501]
        assert post(client, command()).json()['detail']['code'] == 'record_pending'
        assert post(client, command(record_id=502, direction='return')).status_code == 202
        assert len(writer.calls) == 2


@pytest.mark.parametrize('changes', [
    {'operation_id': 'wrong-operation-id'}, {'part_id': 88}, {'record_id': 502},
    {'direction': 'return'}, {'quantity': 3}, {'evidence_reference': None},
    {'evidence_reference': ' '}, {'location': None}, {'after_amount': 99},
    {'status': 'rejected', 'code': 'ok'}, {'status': 'pending', 'code': 'ok'},
    {'quantity': True}, {'status': 'rejected', 'code': 'target_changed', 'before_amount': 8, 'after_amount': 6},
])
def test_unbound_or_unproven_lookup_stays_protected(monkeypatch, tmp_path, changes):
    writer = LookupWriter()
    writer.lose_response = True
    writer.lookup_changes = changes
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        payload = command()
        post(client, payload)
        result = query(client, payload).json()
        assert result['status'] == 'pending'
        assert result['before_amount'] is None and result['after_amount'] is None
        assert len(writer.calls) == 1
        assert post(client, command()).status_code == 409


def test_authoritative_rejection_allows_new_confirmation_not_automatic_retry(monkeypatch, tmp_path):
    writer = LookupWriter()
    writer.lose_response = True
    writer.before_execute = lambda: writer.change(amount=1)
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        payload = command()
        assert post(client, payload).json()['status'] == 'pending'
        result = query(client, payload).json()
        assert (result['status'], result['code']) == ('rejected', 'insufficient_stock')
        assert writer.targets[501].amount == 1
        assert len(writer.calls) == 1
        writer.lose_response = False
        assert post(client, command(quantity=1)).json()['status'] == 'succeeded'
        assert writer.targets[501].amount == 0
        assert len(writer.calls) == 2


def test_mode_change_and_failed_balance_read_do_not_erase_success(monkeypatch, tmp_path):
    writer = LookupWriter()
    writer.lose_response = True
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        payload = command()
        post(client, payload)
        writer.change(mode='unknown', amount=None)
        writer.http_read_fail = True
        result = query(client, payload).json()
        assert result['status'] == 'succeeded'
        assert result['location'] == 'A02-H1-L5'
        assert result['stock'] is None or result['stock']['stock_stale']
        writer.http_read_fail = False
        refreshed = query(client, payload).json()
        assert refreshed['status'] == 'succeeded'
        record = next(item for item in refreshed['stock']['stock_by_location'] if item['record_id'] == 501)
        assert record['stock_state'] == 'unknown'
        assert len(writer.calls) == 1


def test_restart_same_database_shared_client_lock_and_disable_new_writes(monkeypatch, tmp_path):
    writer = LookupWriter()
    writer.lose_response = True
    with command_site(monkeypatch, tmp_path, writer) as (first, _, _):
        payload = command()
        post(first, payload)
        with command_site(monkeypatch, tmp_path, writer) as (second, _, _):
            assert post(second, command()).status_code == 409
            assert post(second, payload).json()['status'] == 'pending'
            detail = second.get('/api/parts/77')
            assert detail.status_code == 200
            assert detail.json()['pending_record_ids'] == [501]
    # Restart without a verified adapter: read-only recovery must retain protection.
    with command_site(monkeypatch, tmp_path, writer, enabled=False) as (client, _, app):
        app.state.stock_movements.writer = None
        stock = client.get('/api/parts/77/stock').json()
        assert stock['pending_record_ids'] == [501]
        assert stock['stock_write_enabled'] is False
        detail = client.get('/api/parts/77')
        assert detail.status_code == 200
        assert detail.json()['pending_record_ids'] == [501]
        assert detail.json()['stock_write_enabled'] is False
        assert query(client, payload).json()['status'] == 'pending'
        assert post(client, command()).status_code == 503
        app.state.stock_movements.writer = writer  # Explicit server injection, not a public switch.
        assert query(client, payload).json()['status'] == 'succeeded'
        assert client.get('/api/parts/77/stock-operations').json() == []
        assert len(writer.calls) == 1


def test_presend_crash_or_missing_operation_never_replays(monkeypatch, tmp_path):
    writer = LookupWriter()
    with command_site(monkeypatch, tmp_path, writer) as (client, _, app):
        payload = command()
        app.state.stock_movements.journal.claim(77, StockMovementCommand(**payload))
        assert query(client, payload).json()['status'] == 'pending'
        assert post(client, payload).json()['status'] == 'pending'
        assert not writer.calls
        missing = query(client, command())
        assert missing.status_code == 404
        assert len(writer.lookups) == 1  # No arbitrary ID is forwarded upstream.
        writer.targets.pop(501)
        other = command(record_id=502)
        writer.targets.pop(502)
        assert post(client, other).json()['code'] == 'target_unavailable'
        assert query(client, other).json()['status'] == 'rejected'
        assert not writer.calls


def test_auth_validation_and_default_off(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path, LookupWriter(), auth_mode='basic') as (client, writer, _):
        assert client.get('/api/parts/77/stock-operations').status_code == 401
        assert query(client, command()).status_code == 401
        assert client.get('/api/stock-operations/short', headers=auth_header()).status_code == 422
        assert client.get('/api/parts/0/stock-operations', headers=auth_header()).status_code == 422
        assert not writer.lookups and not writer.calls
    fresh = tmp_path / 'default-off'
    fresh.mkdir()
    with command_site(monkeypatch, fresh, LookupWriter(), enabled=False) as (client, writer, app):
        assert app.state.stock_movements.journal is None
        assert client.get('/api/parts/77/stock-operations').json() == []
        assert query(client, command()).status_code == 503
        assert not writer.calls and not writer.lookups


def test_terminal_journal_result_cannot_be_regressed_by_late_lookup(tmp_path):
    journal = StockJournal(str(tmp_path / 'operations.sqlite3'))
    original, _ = journal.claim(77, StockMovementCommand(**command()))
    terminal = original.model_copy(update={'status': 'succeeded', 'code': 'ok'})
    journal.save(terminal, 'test-only-authoritative-evidence')
    second_process = StockJournal(journal.path)
    winner = second_process.save(original)
    assert winner.status == 'succeeded'
    assert len(events(journal.path)) == 2
    assert second_process.pending_records(77) == []


@pytest.mark.parametrize('error', [TimeoutError('test-secret'), PermissionError('test-secret')])
def test_lookup_unavailable_preserves_pending_without_rewrite(monkeypatch, tmp_path, error):
    writer = LookupWriter()
    writer.lose_response = True
    writer.lookup_error = error
    with command_site(monkeypatch, tmp_path, writer) as (client, _, _):
        payload = command()
        post(client, payload)
        response = query(client, payload)
        assert response.json()['status'] == 'pending'
        assert 'test-secret' not in response.text
        assert len(writer.calls) == 1
