from datetime import datetime, timezone
from pathlib import Path
import json

from app.adapter import build_snapshot, load_rules, parse_datasheet_links, parse_location_notes

DEMO = Path(__file__).resolve().parents[1] / "app" / "data" / "demo_catalog.json"


def test_parse_location_notes_supports_plain_and_bold_lines():
    rules = load_rules()
    comment = "位置：D21-H2-L5\n**位置：** E27-H1-L2\n备注：靠窗一侧"
    assert parse_location_notes(comment, rules) == ["D21-H2-L5", "E27-H1-L2"]


def test_parse_datasheet_links_only_from_keyword_lines():
    rules = load_rules()
    comment = (
        "位置：D21-H2-L5\n"
        "数据手册：[TI 数据手册](https://www.ti.com/lit/ds/symlink/lm358.pdf)\n"
        "其他参考：https://example.com/not-a-datasheet"
    )
    links = parse_datasheet_links(comment, rules)
    assert links == [{"label": "TI 数据手册", "url": "https://www.ti.com/lit/ds/symlink/lm358.pdf"}]


def test_parse_datasheet_links_accepts_link_on_keyword_line_with_generic_label():
    rules = load_rules()
    links = parse_datasheet_links("数据手册：[下载](https://example.com/a.pdf)", rules)
    assert links == [{"label": "下载", "url": "https://example.com/a.pdf"}]


def test_demo_snapshot_normalizes_stock_location_and_parameters():
    rules = load_rules()
    raw = json.loads(DEMO.read_text(encoding="utf-8"))
    snapshot = build_snapshot(
        raw_categories=raw["categories"],
        raw_footprints=raw["footprints"],
        raw_parts=raw["parts"],
        raw_storage_locations=raw["storage_locations"],
        param_map={},
        rules=rules,
        loaded_at=datetime.now(timezone.utc),
        demo=True,
        partdb_version="demo",
        public_base_url="https://example.test",
    )
    assert len(snapshot.parts) == 12
    lm358 = next(part for part in snapshot.parts if part.id == 1001)
    assert lm358.stock == 0
    assert lm358.stock_source == "partdb_total"
    assert lm358.stock_state == "known"
    assert lm358.location_notes == ["D21-H2-L5"]
    assert lm358.locations[0].location == "D21-H2-L5"
    assert lm358.locations[0].amount is None
    assert lm358.datasheet_links[0]["url"] == "https://www.ti.com/lit/ds/symlink/lm358.pdf"
    assert lm358.partdb_url == "https://example.test/zh/part/1001"
    # Stock parameter must be visible in the raw parameter list but not as a core parameter.
    assert any(param.name == "现存数量" for param in lm358.parameters)
    # Capacitor stock is the sum of its native lots.
    cap = next(part for part in snapshot.parts if part.id == 1005)
    assert cap.stock == 120
    assert cap.stock_source == "lots"
    assert [(loc.record_id, loc.location, loc.amount) for loc in cap.stock_by_location] == [
        (10051, "主货架 → D21 盒", 80),
        (10052, "主货架 → A3 盒", 40),
    ]
    # Parent category counts include child categories.
    root = next(node for node in snapshot.tree if node["id"] == 1)
    assert root["part_count"] == 4


def test_stock_records_keep_identity_and_never_use_qty_parameter():
    rules = load_rules()
    raw_part = {
        "id": 77,
        "name": "MIXED",
        "parameters": [{"id": 9, "name": "现存数量", "symbol": "QTY", "value_typ": 999}],
        "partLots": [
            {"id": 501, "amount": 3, "instock_unknown": False, "storage_location": {"id": 10, "name": "A", "full_path": "Rack → A"}},
            {"id": 502, "amount": 0, "instock_unknown": False, "storage_location": {"id": 10, "name": "A", "full_path": "Rack → A"}},
            {"id": 503, "instock_unknown": True, "storage_location": {"id": 11, "name": "B", "full_path": "Rack → B"}},
        ],
        "total_instock": 3,
    }
    snapshot = build_snapshot(
        raw_categories=[], raw_footprints=[], raw_parts=[raw_part], raw_storage_locations=[],
        param_map={}, rules=rules, demo=True,
    )
    part = snapshot.parts[0]
    assert part.stock == 3
    assert part.stock_source == "lots"
    assert part.has_unknown_stock is True
    assert [(item.record_id, item.part_id, item.location, item.amount, item.instock_unknown) for item in part.stock_by_location] == [
        (501, 77, "Rack → A", 3, False),
        (502, 77, "Rack → A", 0, False),
        (503, 77, "Rack → B", None, True),
    ]


def test_missing_and_invalid_lot_amounts_are_not_zero_or_unknown():
    rules = load_rules()
    raw_part = {
        "id": 78, "name": "BROKEN", "parameters": [], "partLots": [
            {"id": 601, "storage_location": {"id": 20, "name": "C"}},
            {"id": 602, "amount": "not-a-number", "storage_location": {"id": 21, "name": "D"}},
        ],
    }
    snapshot = build_snapshot(raw_categories=[], raw_footprints=[], raw_parts=[raw_part], raw_storage_locations=[], param_map={}, rules=rules)
    records = snapshot.parts[0].stock_by_location
    assert [(item.record_id, item.stock_state, item.amount) for item in records] == [
        (601, "missing", None), (602, "invalid", None)
    ]
    assert snapshot.parts[0].stock is None
