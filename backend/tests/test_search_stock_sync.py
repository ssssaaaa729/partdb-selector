"""07: full search API + controlled 05 writes; never a production Part-DB proof."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from threading import Event

import httpx
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings
from app.movements import StockTarget
from app.partdb import PartDBClient
from test_stock_movements import ControlledAtomicWriter, command, post


@contextmanager
def search_site(monkeypatch, tmp_path, *, upstream_concurrency=8):
    writer = ControlledAtomicWriter()
    writer.targets.pop(503)  # 77 is counted; 99 is mixed, including counted zero.
    writer.change(502, amount=0)
    for rid, mode, amount in [(901, "counted", 0), (902, "unknown", None)]:
        writer.targets[rid] = StockTarget(part_id=99, record_id=rid, location="MIXED",
                                         unit="piece", mode=mode, amount=amount, version="1")

    def raw(pid):
        return {"id": pid, "name": f"Part {pid}", "description": "target",
                "category": "/api/categories/2", "footprint": "/api/footprints/4",
                "parameters": [{"name": "带宽", "value_typ": 10, "unit": "MHz"}],
                "partLots": [{"id": t.record_id, "amount": t.amount,
                              "instock_unknown": t.mode == "unknown",
                              "storage_location": {"id": t.record_id, "name": t.location}}
                             for t in writer.targets.values() if t.part_id == pid]}

    state = {"directory": [deepcopy(raw(pid)) for pid in [77, 88, 99]]}

    async def upstream(request):
        path = request.url.path
        if path == "/api/info":
            return httpx.Response(200, json={"version": "test-only"})
        if path.startswith("/api/parts/"):
            pid = int(path.rsplit("/", 1)[1])
            if capture := state.get("capture_stock_read"):
                captured = raw(pid)
                await capture(pid)
                return httpx.Response(200, json=captured)
            if probe := state.get("stock_read_probe"):
                await probe()
            if writer.http_read_fail:
                return httpx.Response(503)
            return httpx.Response(200, json=raw(int(path.rsplit("/", 1)[1])))
        if path == "/api/parts":
            members = deepcopy(state["directory"])
            hold = state.pop("hold_catalog", None)
            if hold:
                started, release = hold
                started.set()
                await asyncio.to_thread(release.wait, 5)
        elif path == "/api/categories":
            members = [{"id": 1, "name": "模拟"}, {"id": 2, "name": "放大器", "parent": "/api/categories/1"}]
        elif path == "/api/footprints":
            members = [{"id": 4, "name": "SOIC-8"}]
        else:
            members = []
        return httpx.Response(200, json={"hydra:member": members, "hydra:totalItems": len(members)})

    monkeypatch.setattr(main, "PartDBClient", lambda *args, **kwargs:
                        PartDBClient(*args, **kwargs, transport=httpx.MockTransport(upstream)))
    settings = Settings(_env_file=None, demo_mode=False, auth_mode="proxy",
                        partdb_base_url="https://test-partdb.invalid", partdb_readonly_token="test-only",
                        stock_write_enabled=True, stock_public_origin="https://selector.test",
                        stock_journal_path=str(tmp_path / "journal.sqlite3"), request_retries=0,
                        upstream_concurrency=upstream_concurrency)
    app = main.create_app(settings, stock_writer=writer)
    with TestClient(app) as client:
        yield client, writer, state, app.state.service


def search(client, *, stock="live", **changes):
    response = client.post("/api/parts/search", params={"stock": stock}, json={
        "q": "target", "category_id": 1, "footprint_id": 4,
        "filters": [{"name": "带宽", "min": 5, "max": 15}],
        "in_stock_only": True, "sort": "stock_desc", "page_size": 1, **changes,
    })
    assert response.status_code == 200
    return response.json()


def test_take_to_zero_return_and_mixed_stock_recompute_all_pages(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        assert search(client, page=3)["items"][0]["id"] == 99
        taken = post(client, command(quantity=8)).json()
        assert taken["status"] == "succeeded"
        reduced = search(client, page=3)
        assert (reduced["page"], reduced["total"], reduced["items"][0]["id"]) == (2, 2, 99)
        mixed = reduced["items"][0]
        assert (mixed["stock"], mixed["stock_state"], mixed["has_unknown_stock"]) == (0, "mixed", True)
        assert search(client)["items"][0]["id"] == 88
        returned = post(client, command(direction="return", quantity=20)).json()
        assert returned["status"] == "succeeded"
        first = search(client)
        assert (first["total"], first["items"][0]["id"], first["items"][0]["stock"]) == (3, 77, 20)
        assert search(client, page=2)["items"][0]["id"] == 88
        # Later reliable observations can decrease OR increase, not a numeric maximum.
        for amount in [1, 30, 2]:
            writer.change(501, amount=amount)
            assert client.get("/api/parts/77/stock").json()["stock"] == amount
            all_parts = search(client, page_size=50)["items"]
            assert next(p for p in all_parts if p["id"] == 77)["stock"] == amount


def test_old_directory_finishing_after_confirmed_write_never_overwrites_it(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        client.get("/api/parts/77/stock")
        started, release = Event(), Event()
        state["hold_catalog"] = (started, release)
        with ThreadPoolExecutor(max_workers=1) as pool:
            older = pool.submit(client.portal.call, service._refresh_loop)
            try:
                assert started.wait(2)
                assert post(client, command(quantity=8)).json()["status"] == "succeeded"
            finally:
                release.set()
            older.result(timeout=3)
        assert [p["id"] for p in search(client, page_size=50)["items"]] == [88, 99]
        # Even another directory fetch has no per-part source revision.
        client.portal.call(service._refresh_loop)
        assert search(client)["total"] == 2
        assert post(client, command(direction="return", quantity=15)).json()["status"] == "succeeded"
        client.portal.call(service._refresh_loop)
        assert search(client)["items"][0]["stock"] == 15


def test_failed_return_read_keeps_confirmed_values_and_marks_search_stale(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        assert post(client, command(direction="return", quantity=12)).json()["status"] == "succeeded"
        writer.http_read_fail = True
        stock = client.get("/api/parts/77/stock").json()
        assert (stock["stock"], stock["stock_stale"]) == (20, True)
        retained = search(client)
        assert retained["stale"] is True
        assert (retained["items"][0]["id"], retained["items"][0]["stock"], retained["total"]) == (77, 20, 3)
        writer.http_read_fail = False
        writer.change(501, amount=4)
        client.get("/api/parts/77/stock")
        assert search(client)["stale"] is False
        assert search(client)["items"][0]["id"] == 88


def test_unread_balance_after_success_does_not_resurrect_directory_amount(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        client.get("/api/parts/77/stock")
        writer.read_fail_after = True
        result = post(client, command(quantity=8)).json()
        assert result["status"] == "succeeded"
        payload = search(client, in_stock_only=False, page_size=50)
        item = next(p for p in payload["items"] if p["id"] == 77)
        assert (payload["stale"], item["stock"], item["stock_state"]) == (True, None, "unavailable")
        assert client.get("/api/parts/77/stock").json()["stock_revision"] == result["stock"]["stock_revision"]


def test_first_detail_read_failure_retains_directory_value_but_marks_it_stale(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        writer.http_read_fail = True
        assert client.get("/api/parts/77/stock").status_code == 503
        payload = search(client, page_size=50)
        item = next(p for p in payload["items"] if p["id"] == 77)
        assert (payload["stale"], item["stock"], item["stock_state"]) == (True, 8, "known")


def test_reliable_read_can_change_counting_mode_without_using_amount_order(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, service):
        client.get("/api/parts/77/stock")
        writer.change(501, amount=None, mode="unknown")
        client.get("/api/parts/77/stock")
        payload = search(client, page_size=50)
        item = next(p for p in payload["items"] if p["id"] == 77)
        assert (item["stock"], item["stock_state"], item["has_unknown_stock"]) == (0, "mixed", True)
        writer.change(501, amount=0, mode="counted")
        client.get("/api/parts/77/stock")
        assert [p["id"] for p in search(client, page_size=50)["items"]] == [88, 99]


def test_search_revalidates_with_bounded_overlap_before_stock_sorting(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path, upstream_concurrency=2) as (client, writer, state, _):
        for pid in (77, 88, 99):
            assert client.get(f"/api/parts/{pid}/stock").status_code == 200
        writer.change(501, amount=20)
        active = peak = reads = 0

        async def slow_read():
            nonlocal active, peak, reads
            reads += 1
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.04)
            finally:
                active -= 1

        state["stock_read_probe"] = slow_read
        result = search(client)
        assert (result["total"], result["items"][0]["id"], result["items"][0]["stock"]) == (3, 77, 20)
        assert (reads, peak) == (3, 2)


def test_search_preview_uses_committed_stock_while_a_shared_refresh_waits(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path, upstream_concurrency=2) as (client, writer, state, _):
        assert client.get("/api/parts/77/stock").json()["stock"] == 8
        writer.change(501, amount=20)
        started, release = Event(), Event()
        reads = 0

        async def slow_read():
            nonlocal reads
            reads += 1
            started.set()
            await asyncio.to_thread(release.wait, 4)

        state["stock_read_probe"] = slow_read
        preview = search(client, stock="preview")
        assert (preview["items"][0]["id"], preview["items"][0]["stock"]) == (88, 10)
        assert preview["stock_refresh_needed"] is True and reads == 0
        with ThreadPoolExecutor(3) as pool:
            first = pool.submit(search, client, stock="refresh")
            try:
                assert started.wait(1)
                second = pool.submit(search, client, stock="refresh")
                cached = pool.submit(search, client, stock="preview", q="Part 77").result(timeout=1)
                assert cached["items"][0]["stock"] == 8
                assert cached["stock_refresh_needed"] is True
            finally:
                release.set()
            for future in (first, second):
                updated = future.result(timeout=2)
                assert (updated["items"][0]["id"], updated["items"][0]["stock"]) == (77, 20)
                assert updated["stock_refresh_needed"] is False
        assert reads == 1
        assert search(client, stock="preview")["stock_refresh_needed"] is False


def test_background_search_cannot_block_detail_or_publish_a_pre_movement_balance(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, _, state, _):
        assert client.get("/api/parts/77/stock").json()["stock"] == 8
        entered, release = Event(), Event()
        reads_77 = 0

        async def blocked_first_read(pid):
            nonlocal reads_77
            if pid == 77:
                reads_77 += 1
                if reads_77 == 1:
                    entered.set()
                    await asyncio.to_thread(release.wait, 4)

        state["capture_stock_read"] = blocked_first_read
        with ThreadPoolExecutor(3) as pool:
            sweep = pool.submit(search, client, stock="refresh")
            try:
                assert entered.wait(1)
                detail = pool.submit(client.get, "/api/parts/88/stock").result(timeout=1)
                assert detail.status_code == 200
                movement = pool.submit(post, client, command(direction="return", quantity=12)).result(timeout=1)
                assert movement.json()["status"] == "succeeded"
                cached = search(client, stock="preview", q="Part 77")
                assert cached["items"][0]["stock"] == 20
            finally:
                release.set()
            final = sweep.result(timeout=2)
        assert reads_77 == 3  # Old background read, movement readback, then guarded retry.
        assert (final["items"][0]["id"], final["items"][0]["stock"]) == (77, 20)


def test_background_search_read_failure_preserves_last_confirmed_stock(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, _, _):
        assert client.get("/api/parts/77/stock").json()["stock"] == 8
        writer.http_read_fail = True
        fallback = search(client, stock="refresh", q="Part 77")
        assert fallback["stale"] is True and fallback["stock_refresh_needed"] is False
        assert fallback["items"][0]["stock"] == 8


def test_search_preview_does_not_wait_for_foreground_inventory_lock(monkeypatch, tmp_path):
    with search_site(monkeypatch, tmp_path) as (client, writer, state, _):
        assert client.get("/api/parts/77/stock").json()["stock"] == 8
        writer.change(501, amount=20)
        entered, release = Event(), Event()

        async def slow_read():
            entered.set()
            await asyncio.to_thread(release.wait, 4)

        state["stock_read_probe"] = slow_read
        with ThreadPoolExecutor(2) as pool:
            foreground = pool.submit(client.get, "/api/parts/77/stock")
            try:
                assert entered.wait(1)
                cached = pool.submit(search, client, stock="preview", q="Part 77").result(timeout=1)
                assert cached["items"][0]["stock"] == 8
            finally:
                release.set()
            assert foreground.result(timeout=2).json()["stock"] == 20
        assert search(client, stock="preview", q="Part 77")["items"][0]["stock"] == 20
