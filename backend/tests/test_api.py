from conftest import auth_header


def test_healthz_is_open_but_meta_requires_auth(client):
    health = client.get("/api/healthz")
    assert health.status_code == 200
    unauthorized = client.get("/api/meta")
    assert unauthorized.status_code == 401
    assert "Basic" in unauthorized.headers.get("www-authenticate", "")


def test_bad_credentials_are_rejected(client):
    response = client.get("/api/meta", headers=auth_header("lab", "wrong"))
    assert response.status_code == 401


def test_meta_categories_and_footprints(client):
    meta = client.get("/api/meta", headers=auth_header())
    assert meta.status_code == 200
    data = meta.json()
    assert data["demo_mode"] is True
    assert data["counts"]["parts"] == 12
    assert data["counts"]["categories"] == 10
    assert len(data["partdb_public_url"]) > 0

    categories = client.get("/api/categories", headers=auth_header()).json()
    assert len(categories) == 4
    assert categories[0]["children"][0]["name"] == "运算放大器"

    footprints = client.get("/api/footprints", headers=auth_header()).json()
    assert len(footprints) == 13
    leaves = [item for item in footprints if item["parent_id"] is not None]
    assert len(leaves) == 10


def test_dynamic_filters_follow_category_parameters(client):
    response = client.get("/api/filters", params={"category_id": 2}, headers=auth_header())
    assert response.status_code == 200
    specs = {spec["name"]: spec for spec in response.json()["parameters"]}
    assert specs["增益带宽积"]["type"] == "range"
    assert specs["增益带宽积"]["unit"] == "MHz"
    assert specs["通道数量"]["type"] == "enum"
    assert {option["value"] for option in specs["通道数量"]["options"]} == {"1", "2", "4"}
    assert "现存数量" not in specs


def test_search_model_and_stock_fields(client):
    response = client.post(
        "/api/parts/search",
        headers=auth_header(),
        json={"q": "LM358", "page": 1, "page_size": 12, "sort": "name"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["name"] == "LM358DR"
    assert item["mpn"] == "LM358DR"
    assert item["stock"] == 0
    assert item["stock_source"] == "partdb_total"
    assert item["stock_state"] == "known"
    assert item["locations"][0]["location"] == "D21-H2-L5"
    assert item["locations"][0]["stock_state"] == "missing"
    assert item["locations"][0]["origin"] == "note"
    assert item["core_parameters"][0]["name"] == "增益带宽积"
    assert all(param["name"] != "现存数量" for param in item["core_parameters"])
    assert item["datasheet_links"][0]["url"] == "https://www.ti.com/lit/ds/symlink/lm358.pdf"
    # Raw Part-DB comments and other non-whitelisted fields are not forwarded.
    assert "comment" not in item
    assert "ipn" not in item


def test_parameter_range_and_enum_filters_are_combined(client):
    body = {
        "category_id": 2,
        "filters": [
            {"name": "通道数量", "values": ["2"]},
            {"name": "增益带宽积", "min": 1, "max": 5},
        ],
        "page_size": 50,
    }
    response = client.post("/api/parts/search", headers=auth_header(), json=body)
    assert response.status_code == 200
    names = sorted(item["name"] for item in response.json()["items"])
    assert names == ["LM358DR", "TL072CDR"]


def test_in_stock_filter_keeps_positive_and_uncounted_stock(client):
    response = client.post(
        "/api/parts/search",
        headers=auth_header(),
        json={"in_stock_only": True, "page_size": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert {item["id"] for item in payload["items"]} == {1002, 1004, 1005, 1006}


def test_part_detail_exposes_lot_stock_and_datasheet_links(client):
    response = client.get("/api/parts/1005", headers=auth_header())
    assert response.status_code == 200
    detail = response.json()
    assert detail["stock"] == 120
    assert detail["stock_source"] == "lots"
    assert [(loc["record_id"], loc["location"], loc["amount"]) for loc in detail["stock_by_location"]] == [
        (10051, "主货架 → D21 盒", 80),
        (10052, "主货架 → A3 盒", 40),
    ]
    assert detail["datasheet_links"][0]["label"] == "Murata 产品页面"
    assert any(param["name"] == "容值" for param in detail["parameters"])


def test_missing_part_and_bad_category_return_404(client):
    assert client.get("/api/parts/999999", headers=auth_header()).status_code == 404
    assert client.get("/api/filters", params={"category_id": 999}, headers=auth_header()).status_code == 404
    assert client.post("/api/parts/search", headers=auth_header(), json={"category_id": 999}).status_code == 404


def test_stock_states_are_distinct_in_search(client):
    response = client.post("/api/parts/search", headers=auth_header(), json={"page_size": 50})
    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["items"]}
    assert items[1002]["stock_state"] == "unknown"
    assert items[1002]["has_unknown_stock"] is True
    assert items[1003]["stock"] == 0
    assert items[1003]["stock_state"] == "known"
    assert items[1004]["stock_state"] == "mixed"
    lot_rows = [row for row in items[1004]["locations"] if row["record_id"] is not None]
    assert [(row["record_id"], row["location"]) for row in lot_rows] == [(10041, "主货架 → D21 备用盒"), (10042, "主货架 → D21 盒")]


def test_stock_http_boundary_preserves_records_and_rejects_bad_amounts(monkeypatch):
    import httpx
    from fastapi.testclient import TestClient
    import app.main as main
    from app.config import Settings
    from app.partdb import PartDBClient

    lots = [
        {"id": 501, "amount": 8, "instock_unknown": False, "storage_location": {"id": 10, "name": "A"}},
        {"id": 502, "amount": 0, "instock_unknown": False, "storage_location": {"id": 10, "name": "A"}},
        {"id": 503, "instock_unknown": True, "storage_location": {"id": 11, "name": "B"}},
    ]
    parts = [{"id": 77, "name": "MIXED", "total_instock": 999,
              "parameters": [{"name": "QTY", "symbol": "QTY", "value_typ": 999}], "partLots": lots}]
    for pid, lot in enumerate([
        {"amount": "8 broken"}, {"amount": "NaN"}, {"amount": -1},
        {"amount": True}, {}, {"amount": 0}, {"instock_unknown": "false", "amount": 0},
        {"instock_unknown": True},
    ], start=80):
        parts.append({"id": pid, "name": f"PART-{pid}", "total_instock": 0, "partLots": [lot]})
    parts.append({"id": 90, "name": "UNREAD", "total_instock": 0})
    parts.append({"id": 91, "name": "PARTIAL", "partLots": [{"id": 601, "amount": 3}, {"id": 602, "amount": "broken"}]})
    seen = []

    def upstream(request):
        seen.append(request.method)
        path = request.url.path
        if path == "/api/info":
            return httpx.Response(200, json={"version": "2.21.2"})
        if path == "/api/parts/77":
            return httpx.Response(200, json=parts[0])
        return httpx.Response(200, json={"hydra:member": parts if path == "/api/parts" else [],
                                         "hydra:totalItems": len(parts) if path == "/api/parts" else 0})

    def client_factory(*args, **kwargs):
        return PartDBClient(*args, **kwargs, transport=httpx.MockTransport(upstream))

    monkeypatch.setattr(main, "PartDBClient", client_factory)
    settings = Settings(_env_file=None, demo_mode=False, auth_mode="proxy",
                        partdb_base_url="https://partdb.example", partdb_readonly_token="test-only", request_retries=0)
    with TestClient(main.create_app(settings)) as client:
        response = client.get("/api/parts/77")
        assert response.status_code == 200
        detail = response.json()
        assert (detail["stock"], detail["stock_state"], detail["has_unknown_stock"]) == (8, "mixed", True)
        assert [(r["record_id"], r["part_id"], r["location_id"], r["amount"], r["stock_state"]) for r in detail["stock_by_location"]] == [
            (501, 77, 10, 8, "known"), (502, 77, 10, 0, "known"), (503, 77, 11, None, "unknown")]
        results = client.post("/api/parts/search", json={"page_size": 50})
        assert results.status_code == 200
        items = {item["id"]: item for item in results.json()["items"]}
        for pid in (80, 81, 82, 83, 84, 86, 90, 91):
            assert (items[pid]["stock"], items[pid]["stock_state"], items[pid]["has_unknown_stock"]) == (None, "unavailable", False)
        assert items[85]["stock"] == 0
        assert items[87]["stock"] is None
        assert items[87]["stock_state"] == "unknown"
        assert items[87]["locations"][0]["record_id"] is None
    assert seen and set(seen) == {"GET"}
