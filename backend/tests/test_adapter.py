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
    assert lm358.stock == 56
    assert lm358.stock_source == "parameter"
    assert lm358.location_notes == ["D21-H2-L5"]
    assert lm358.locations[0].location == "D21-H2-L5"
    assert lm358.locations[0].amount == 56
    assert lm358.datasheet_links[0]["url"] == "https://www.ti.com/lit/ds/symlink/lm358.pdf"
    assert lm358.partdb_url == "https://example.test/zh/part/1001"
    # Stock parameter must be visible in the raw parameter list but not as a core parameter.
    assert any(param.name == "现存数量" for param in lm358.parameters)
    # Capacitor uses native lots and derives the sum from total_instock.
    cap = next(part for part in snapshot.parts if part.id == 1005)
    assert cap.stock == 120
    assert cap.stock_source == "lots"
    assert [(loc.location, loc.amount) for loc in cap.stock_by_location] == [
        ("主货架 → D21 盒", 80),
        ("主货架 → A3 盒", 40),
    ]
    # Parent category counts include child categories.
    root = next(node for node in snapshot.tree if node["id"] == 1)
    assert root["part_count"] == 4
