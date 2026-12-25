"""Ticket 04: exercise the full Selector API against a controlled Part-DB HTTP source."""
import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event
from copy import deepcopy
from contextlib import contextmanager
from tempfile import TemporaryDirectory

import httpx
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings
from app.partdb import PartDBClient


@contextmanager
def live_catalog(monkeypatch):
    state = {
        "part": {"id": 77, "name": "AD8000", "description": "资料保留",
                 "parameters": [{"name": "带宽", "value_typ": 1500}],
                 "partLots": [{"id": 501, "amount": 8, "instock_unknown": False,
                               "storage_location": {"id": 10, "name": "A02-H1-L5"}}]},
        "status": 200, "requests": [],
    }

    async def upstream(request):
        state["requests"].append((request.method, request.url.path))
        if request.url.path == "/api/info":
            return httpx.Response(200, json={"version": "2.21.2"})
        if request.url.path == "/api/parts/77":
            part, status = deepcopy(state["part"]), state["status"]
            hold = state.pop("hold_next", None)
            if hold:
                started, release = hold
                started.set()
                await asyncio.to_thread(release.wait, 5)
            return httpx.Response(status, json=part)
        members = [deepcopy(state["part"])] if request.url.path == "/api/parts" else []
        return httpx.Response(200, json={"hydra:member": members, "hydra:totalItems": len(members)})

    def client_factory(*args, **kwargs):
        return PartDBClient(*args, **kwargs, transport=httpx.MockTransport(upstream))

    monkeypatch.setattr(main, "PartDBClient", client_factory)
    settings = Settings(_env_file=None, demo_mode=False, auth_mode="proxy",
                        partdb_base_url="https://partdb.example", partdb_readonly_token="test-only",
                        request_retries=0, cache_ttl_seconds=300)
    # Observations now intentionally survive app/worker restart. Each isolated
    # controlled site needs a fresh local database, not the real default path.
    with TemporaryDirectory(prefix="selector-refresh-test-") as directory:
        settings = settings.model_copy(update={"stock_observation_path": f"{directory}/observations.sqlite3"})
        with TestClient(main.create_app(settings)) as client:
            yield client, state


def test_detail_stock_reads_real_source_within_catalog_cache_ttl(monkeypatch):
    with live_catalog(monkeypatch) as (client, state):
        first = client.get("/api/parts/77/stock")
        assert first.status_code == 200
        first = first.json()
        assert (first["stock"], first["stock_stale"]) == (8, False)
        assert first["stock_source_loaded_at"]
        state["part"]["partLots"][0]["amount"] = 3
        second = client.get("/api/parts/77/stock").json()
        assert (second["stock"], second["stock_by_location"][0]["amount"]) == (3, 3)
        assert int(second["stock_revision"]) > int(first["stock_revision"])
        assert second["stock_source_loaded_at"] >= first["stock_source_loaded_at"]
        assert set(method for method, _ in state["requests"]) == {"GET"}


def test_failed_stock_refresh_preserves_last_success_and_its_read_time(monkeypatch):
    with live_catalog(monkeypatch) as (client, state):
        first = client.get("/api/parts/77/stock").json()
        for status, part in [(403, state["part"]), (503, state["part"]),
                             (200, {"id": 77, "partLots": [{"id": 501, "amount": "broken"}]}),
                             (200, {"id": 77}), (200, {"id": 99, "partLots": []})]:
            state.update(status=status, part=part)
            response = client.get("/api/parts/77/stock")
            assert response.status_code == 200
            stale = response.json()
            assert (stale["stock"], stale["stock_state"], stale["stock_stale"]) == (8, "known", True)
            assert stale["stock_source_loaded_at"] == first["stock_source_loaded_at"]
            assert stale["stock_revision"] == first["stock_revision"]
            assert stale["stock_error"]
            assert stale["stock_by_location"] == first["stock_by_location"]


def test_detail_keeps_parameters_when_first_stock_read_fails_and_retry_recovers(monkeypatch):
    with live_catalog(monkeypatch) as (client, state):
        state["status"] = 403
        detail = client.get("/api/parts/77").json()
        assert detail["name"] == "AD8000"
        assert detail["description"] == "资料保留"
        assert detail["parameters"][0]["name"] == "带宽"
        assert (detail["stock"], detail["stock_state"], detail["stock_source_loaded_at"]) == (None, "unavailable", None)
        assert detail["stock_stale"] is True
        assert detail["stock_error"]
        assert client.get("/api/parts/77/stock").status_code == 503
        state["status"] = 200
        recovered = client.get("/api/parts/77/stock").json()
        assert (recovered["stock"], recovered["stock_stale"], recovered["stock_error"]) == (8, False, None)
        state["part"]["partLots"][0]["amount"] = 14
        refreshed_detail = client.get("/api/parts/77").json()
        assert refreshed_detail["stock"] == 14
        assert refreshed_detail["stock_source_loaded_at"]



def test_overlapping_source_reads_never_replace_new_stock_with_an_older_read(monkeypatch):
    with live_catalog(monkeypatch) as (client, state):
        started, release = Event(), Event()
        state["hold_next"] = (started, release)
        with ThreadPoolExecutor(max_workers=2) as pool:
            older = pool.submit(client.get, "/api/parts/77/stock")
            assert started.wait(2)
            state["part"]["partLots"][0]["amount"] = 14
            newer = pool.submit(client.get, "/api/parts/77/stock")
            try:
                newer.result(timeout=0.1)
            except TimeoutError:
                pass
            finally:
                release.set()
            assert older.result(timeout=3).json()["stock"] == 8
            latest = newer.result(timeout=3).json()
        assert latest["stock"] == 14
        state["status"] = 503
        retained = client.get("/api/parts/77/stock").json()
        assert retained["stock"] == 14
        assert retained["stock_revision"] == latest["stock_revision"]
