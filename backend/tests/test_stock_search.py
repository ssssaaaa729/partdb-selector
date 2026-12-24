import pytest
from fastapi.testclient import TestClient

from stock_search_fixture import stock_search_app


@pytest.fixture()
def stock_client():
    with stock_search_app() as app, TestClient(app) as client:
        yield client


def test_filter_keeps_positive_or_explicit_unknown_records_without_inventing_totals(stock_client):
    response = stock_client.post("/api/parts/search", json={"in_stock_only": True, "page_size": 50})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 15
    items = {item["id"]: item for item in payload["items"]}
    assert set(items) == {102, 103, 104, 105, 106, 107, 111, 112, 113, 114, 117, 118, 119, 120, 121}
    assert (items[103]["stock"], items[103]["stock_state"]) == (None, "unknown")
    assert (items[104]["stock"], items[104]["stock_state"]) == (50, "mixed")
    assert (items[105]["stock"], items[105]["stock_state"]) == (0, "mixed")
    assert (items[111]["stock"], items[111]["stock_state"]) == (None, "unavailable")
    assert (items[112]["stock"], items[112]["has_unknown_stock"]) == (None, True)


@pytest.mark.parametrize(("sort", "expected"), [
    ("stock_desc", [102, 117, 121, 120, 119, 118, 106, 113, 115, 101,
                    104, 114, 105, 107, 103, 108, 109, 111, 112, 116, 110]),
    ("stock_asc", [115, 101, 106, 113, 118, 119, 120, 121, 102, 117,
                   105, 114, 104, 107, 103, 108, 109, 111, 112, 116, 110]),
])
@pytest.mark.parametrize("in_stock_only", [False, True])
def test_stock_sort_groups_exact_partial_unknown_and_unavailable_before_pagination(
    stock_client, sort, expected, in_stock_only,
):
    if in_stock_only:
        excluded = {101, 108, 109, 110, 115, 116}
        expected = [pid for pid in expected if pid not in excluded]
    actual = []
    for page in range(1, (len(expected) + 3) // 4 + 1):
        response = stock_client.post("/api/parts/search", json={
            "sort": sort, "in_stock_only": in_stock_only, "page_size": 4, "page": page,
        })
        assert response.status_code == 200
        payload = response.json()
        assert (payload["total"], payload["page"], payload["page_size"]) == (len(expected), page, 4)
        page_ids = [item["id"] for item in payload["items"]]
        assert page_ids == expected[(page - 1) * 4:page * 4]
        actual.extend(page_ids)
    assert actual == expected


def test_stock_filter_composes_with_keyword_category_subtree_footprint_and_parameters(stock_client):
    response = stock_client.post("/api/parts/search", json={
        "q": "target", "category_id": 1, "footprint_id": 4, "in_stock_only": True,
        "filters": [{"name": "通道数量", "values": ["2"]},
                    {"name": "增益带宽积", "min": 1, "max": 5}],
        "sort": "stock_desc", "page_size": 50,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 11
    assert [item["id"] for item in payload["items"]] == [102, 117, 106, 113, 104, 114, 105, 107, 103, 111, 112]


def test_invalid_page_is_clamped_on_server_after_stock_filter(stock_client):
    payload = stock_client.post("/api/parts/search", json={
        "in_stock_only": True, "page_size": 4, "page": 999,
    }).json()
    assert (payload["total"], payload["page"], len(payload["items"])) == (15, 4, 3)
    empty = stock_client.post("/api/parts/search", json={"q": "no-such-part", "page": 999}).json()
    assert (empty["total"], empty["page"], empty["items"]) == (0, 1, [])
