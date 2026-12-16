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
    assert item["stock"] == 56
    assert item["stock_source"] == "parameter"
    assert item["locations"][0]["location"] == "D21-H2-L5"
    assert item["locations"][0]["amount"] == 56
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


def test_in_stock_filter_excludes_zero_stock(client):
    response = client.post(
        "/api/parts/search",
        headers=auth_header(),
        json={"in_stock_only": True, "page_size": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 11
    assert all(item["stock"] > 0 for item in payload["items"])


def test_part_detail_exposes_lot_stock_and_datasheet_links(client):
    response = client.get("/api/parts/1005", headers=auth_header())
    assert response.status_code == 200
    detail = response.json()
    assert detail["stock"] == 120
    assert detail["stock_source"] == "lots"
    assert [(loc["location"], loc["amount"]) for loc in detail["stock_by_location"]] == [
        ("主货架 → D21 盒", 80),
        ("主货架 → A3 盒", 40),
    ]
    assert detail["datasheet_links"][0]["label"] == "Murata 产品页面"
    assert any(param["name"] == "容值" for param in detail["parameters"])


def test_missing_part_and_bad_category_return_404(client):
    assert client.get("/api/parts/999999", headers=auth_header()).status_code == 404
    assert client.get("/api/filters", params={"category_id": 999}, headers=auth_header()).status_code == 404
    assert client.post("/api/parts/search", headers=auth_header(), json={"category_id": 999}).status_code == 404
