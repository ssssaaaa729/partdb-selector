"""History is read from the shared Selector operation journal (controlled test DB)."""
from __future__ import annotations

import time

from test_stock_movements import command, command_site, post


def test_stock_history_lists_actions_and_operation_ids(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path) as (client, _, _):
        first = command()
        assert post(client, first).status_code == 200
        time.sleep(0.01)
        second = command(direction="return", quantity=1)
        assert post(client, second).status_code == 200

        response = client.get("/api/stock-history")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        items = response.json()
        assert [item["operation_id"] for item in items] == [second["operation_id"], first["operation_id"]]
        assert items[0]["direction"] == "return"
        assert items[0]["quantity"] == 1
        assert items[0]["status"] == "succeeded"
        assert items[0]["part_name"] == "AD8000"
        assert items[1]["direction"] == "take"
        assert items[1]["quantity"] == 2


def test_stock_history_is_empty_when_no_journal_exists(monkeypatch, tmp_path):
    with command_site(monkeypatch, tmp_path, enabled=False) as (client, _, _):
        response = client.get("/api/stock-history")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == []
