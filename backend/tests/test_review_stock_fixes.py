"""Review regressions: local controlled data only; not Part-DB capability proof."""
import asyncio
from datetime import datetime, timezone

import pytest

from app.adapter import build_snapshot
from app.config import Settings
from app.models import StockMovementResult, SearchRequest
from app.movements import StockWriteReceipt, apply_receipt
from app.service import CatalogService


def service(tmp_path, name="shared"):
    settings = Settings(_env_file=None, demo_mode=True, auth_mode="proxy",
                        stock_observation_path=str(tmp_path / f"{name}.sqlite3"))
    result = CatalogService(settings)
    result.raw = {"id": 77, "name": "part", "partLots": [
        {"id": 501, "amount": 8, "instock_unknown": False,
         "storage_location": {"id": 1, "name": "A"}}]}
    result._load_demo_raw = lambda: {"parts": [result.raw], "storage_locations": []}
    return result


def pending():
    return StockMovementResult(operation_id="review_operation_01", part_id=77, record_id=501,
        direction="take", quantity=2, status="pending", code="pending", message="pending",
        created_at="2026-12-24T00:00:00Z", updated_at="2026-12-24T00:00:00Z")


@pytest.mark.parametrize("before,after", [(None, None), (8, None), (None, 6)])
def test_success_requires_proven_both_historical_amounts(before, after):
    receipt = StockWriteReceipt(**{key: getattr(pending(), key) for key in
        ("operation_id", "part_id", "record_id", "direction", "quantity")},
        status="succeeded", code="ok", evidence_reference="CONTROLLED-test-only",
        location="A", before_amount=before, after_amount=after)
    with pytest.raises(ValueError):
        apply_receipt(pending(), receipt)


def test_partial_malformed_lot_keeps_good_siblings(tmp_path):
    async def run():
        catalog = service(tmp_path)
        catalog.raw["partLots"] += [{"id": 502, "amount": "bad", "instock_unknown": False},
            {"id": 503, "amount": None, "instock_unknown": True}]
        stock = await catalog.part_stock(77)
        assert stock.stock is None and stock.stock_state == "unavailable"
        assert [(row.record_id, row.amount, row.stock_state) for row in stock.stock_by_location] == [
            (501, 8, "known"), (502, None, "invalid"), (503, None, "unknown")]
        assert stock.has_unknown_stock and stock.stock_stale and stock.stock_error
        assert stock.stock_source_loaded_at
        await catalog.aclose()
    asyncio.run(run())


def test_cross_instance_serializes_source_reads_and_survives_reopen(tmp_path):
    async def run():
        a, b = service(tmp_path), service(tmp_path)
        entered, release = asyncio.Event(), asyncio.Event()
        original = a._read_part_stock
        async def delayed(pid):
            stock = await original(pid)
            entered.set()
            await release.wait()
            return stock
        a._read_part_stock = delayed
        older = asyncio.create_task(a.part_stock(77))
        await entered.wait()
        b.raw["partLots"][0]["amount"] = 6
        newer = asyncio.create_task(b.part_stock(77))
        await asyncio.sleep(0.03)
        assert not newer.done(), "another instance must not read past the source barrier"
        release.set()
        old, fresh = await asyncio.gather(older, newer)
        assert (old.stock, fresh.stock) == (8, 6)
        assert int(old.stock_revision) < int(fresh.stock_revision)
        await a.aclose()
        await b.aclose()
        reopened = service(tmp_path)
        last = await reopened.part_stock(77)
        assert int(last.stock_revision) > int(fresh.stock_revision)
        await reopened.aclose()
    asyncio.run(run())


def test_search_revalidates_shared_observation_and_does_not_pin_old_detail(tmp_path):
    async def run():
        a, b = service(tmp_path), service(tmp_path)
        await a.part_stock(77)
        b.raw["partLots"][0]["amount"] = 0
        b._snapshot = build_snapshot(raw_categories=[], raw_footprints=[], raw_parts=[b.raw],
            raw_storage_locations=[], param_map={}, rules=b.rules, loaded_at=datetime.now(timezone.utc))
        b._expires_at = float("inf")
        response = await b.search(SearchRequest(in_stock_only=True))
        assert response.total == 0
        b.raw["partLots"][0]["amount"] = 9
        response = await b.search(SearchRequest(in_stock_only=True))
        assert response.total == 1 and response.items[0].stock == 9
        await a.aclose()
        await b.aclose()
    asyncio.run(run())


def test_authoritative_execute_rejection_preserves_confirmed_balance(monkeypatch, tmp_path):
    from test_stock_movements import command_site, command, post
    with command_site(monkeypatch, tmp_path) as (client, writer, app):
        old = client.get('/api/parts/77/stock').json()
        def reject_and_break_read():
            writer.change(amount=1)
            writer.read_fail_after = True
        writer.before_execute = reject_and_break_read
        result = post(client, command(quantity=2)).json()
        assert result['status'] == 'rejected'
        stock = result['stock']
        row = next(row for row in stock['stock_by_location'] if row['record_id'] == 501)
        assert row['amount'] == 8 and row['stock_state'] == 'known'
        assert stock['stock_stale'] and stock['stock_revision'] == old['stock_revision']
        # Search in another instance will see this same retained observation.
        assert app.state.service._stock_store.load()[77].stock_revision == old['stock_revision']


def test_insufficient_response_retains_live_target_if_full_read_fails(monkeypatch, tmp_path):
    from test_stock_movements import command_site, command, post
    with command_site(monkeypatch, tmp_path) as (client, writer, _):
        client.get('/api/parts/77/stock')
        writer.change(amount=1)
        writer.http_read_fail = True
        payload = command(quantity=2)
        result = post(client, payload).json()
        assert result['status'] == 'rejected' and result['code'] == 'insufficient_stock'
        assert result['confirmed_amount'] == 1 and result['target_observed_at']
        assert result['location'] == 'A02-H1-L5' and not writer.calls
        replay = post(client, payload).json()
        assert replay['confirmed_amount'] == 1 and replay['target_observed_at'] == result['target_observed_at']


def test_mask_is_committed_even_if_journal_save_raises(tmp_path):
    async def run():
        catalog = service(tmp_path)
        await catalog.part_stock(77)
        with pytest.raises(RuntimeError, match='disk'):
            async with catalog.stock_mutation(77, 501) as barrier:
                barrier['invalidate'] = True
                raise RuntimeError('disk unavailable')
        other = service(tmp_path)
        masked = other._stock_store.load()[77]
        assert masked.stock is None and masked.stock_by_location[0].amount is None
        await catalog.aclose()
        await other.aclose()
    asyncio.run(run())


def test_cancelled_waiter_does_not_leak_shared_source_lock(tmp_path):
    async def run():
        a, b = service(tmp_path), service(tmp_path)
        async with a.stock_mutation(77):
            waiter = asyncio.create_task(b.part_stock(77))
            await asyncio.sleep(0.02)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
        assert (await asyncio.wait_for(b.part_stock(77), 1)).stock == 8
        await a.aclose()
        await b.aclose()
    asyncio.run(run())


@pytest.mark.parametrize('path', ['relative.sqlite3', r'\\server\share\stock.sqlite3', '//server/share/stock.sqlite3'])
def test_nonlocal_or_relative_coordination_is_rejected(path):
    with pytest.raises(RuntimeError):
        CatalogService(Settings(_env_file=None, demo_mode=True, stock_observation_path=path))


def test_unsupported_topology_and_live_memory_fail_closed():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(_env_file=None, stock_observation_topology='multi_host')
    with pytest.raises(RuntimeError):
        CatalogService(Settings(_env_file=None, demo_mode=False, stock_observation_path=':memory:'))


def test_new_instance_can_start_while_another_is_observing(tmp_path):
    async def run():
        a = service(tmp_path)
        async with a.stock_mutation(77):
            b = service(tmp_path)
            pending_read = asyncio.create_task(b.part_stock(77))
            await asyncio.sleep(0.02)
            assert not pending_read.done()
        assert (await pending_read).stock == 8
        await a.aclose()
        await b.aclose()
    asyncio.run(run())


def test_coordination_database_cannot_be_opened_from_another_host(tmp_path):
    import sqlite3
    catalog = service(tmp_path)
    with sqlite3.connect(str(tmp_path / 'shared.sqlite3')) as db:
        db.execute("UPDATE stock_ordering SET host='not-this-host'")
    with pytest.raises(RuntimeError, match='同主机'):
        service(tmp_path)
    asyncio.run(catalog.aclose())


def test_actual_second_process_cannot_overtake_older_source_read(tmp_path):
    import json
    import os
    import sys
    from pathlib import Path
    async def run():
        catalog = service(tmp_path)
        child_code = '''
import asyncio, json, sys
from app.config import Settings
from app.service import CatalogService
async def run():
    catalog = CatalogService(Settings(_env_file=None, demo_mode=True, auth_mode="proxy", stock_observation_path=sys.argv[1]))
    catalog._load_demo_raw = lambda: {"parts": [{"id": 77, "partLots": [{"id": 501, "amount": 6, "instock_unknown": False}]}]}
    original = catalog._read_part_stock
    async def traced(pid):
        print("SOURCE_READ", flush=True)
        return await original(pid)
    catalog._read_part_stock = traced
    print("READY", flush=True)
    stock = await catalog.part_stock(77)
    print(stock.model_dump_json(), flush=True)
    await catalog.aclose()
asyncio.run(run())
'''
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTHONIOENCODING="utf-8")
        process = None
        try:
            async with catalog.stock_mutation(77):
                process = await asyncio.create_subprocess_exec(sys.executable, '-c', child_code,
                    str(tmp_path / 'shared.sqlite3'), env=env,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                assert (await asyncio.wait_for(process.stdout.readline(), 10)).strip() == b'READY'
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(process.stdout.readline(), 0.1)
            assert (await asyncio.wait_for(process.stdout.readline(), 5)).strip() == b'SOURCE_READ'
            child_stock = json.loads(await asyncio.wait_for(process.stdout.readline(), 5))
            assert child_stock['stock'] == 6
            assert await asyncio.wait_for(process.wait(), 5) == 0
            later = await catalog.part_stock(77)
            assert int(later.stock_revision) > int(child_stock['stock_revision'])
        finally:
            if process is not None and process.returncode is None:
                process.kill()
                await process.wait()
            await catalog.aclose()
    asyncio.run(run())


def test_fully_invalid_payload_keeps_last_trusted_amount_and_read_time(tmp_path):
    async def run():
        catalog = service(tmp_path)
        first = await catalog.part_stock(77)
        catalog.raw['partLots'][0]['amount'] = 'bad'
        retained = await catalog.part_stock(77)
        assert retained.stock_stale and retained.stock == first.stock
        assert retained.stock_revision == first.stock_revision
        assert retained.stock_source_loaded_at == first.stock_source_loaded_at
        await catalog.aclose()
    asyncio.run(run())
