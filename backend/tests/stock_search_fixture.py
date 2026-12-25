"""受控 Part-DB HTTP 边界；也可启动真实 Selector API 供页面验收。"""
from contextlib import contextmanager
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import Settings
from app.main import create_app
from app.partdb import PartDBClient


def catalog():
    def part(pid, name, lots, **overrides):
        data = {
            "id": pid, "name": name, "description": "target",
            "category": "/api/categories/2", "footprint": "/api/footprints/4",
            "total_instock": 999,
            "parameters": [
                {"name": "QTY", "symbol": "QTY", "value_typ": 999},
                {"name": "通道数量", "value_text": "2"},
                {"name": "增益带宽积", "value_typ": 3, "unit": "MHz"},
            ],
        }
        if lots is not None:
            data["partLots"] = [
                {"id": pid * 10 + index, "storage_location": {"id": 10, "name": "A01"}, **lot}
                for index, lot in enumerate(lots, 1)
            ]
        data.update(overrides)
        return data

    unknown = {"instock_unknown": True}
    return {
        "/api/categories": [
            {"id": 1, "name": "模拟"},
            {"id": 2, "name": "放大器", "parent": "/api/categories/1"},
            {"id": 3, "name": "其他"},
        ],
        "/api/footprints": [{"id": 4, "name": "SOIC-8"}, {"id": 5, "name": "SOT-23"}],
        "/api/storage_locations": [{"id": 10, "name": "A01"}],
        "/api/parts": [
            part(101, "Zero", [{"amount": 0}, {"amount": 0}]),
            part(102, "Known high", [{"amount": 8}, {"amount": 12}]),
            part(103, "Unknown B", [unknown, unknown]),
            part(104, "Mixed high", [{"amount": 50}, unknown]),
            part(105, "Mixed zero", [{"amount": 0}, unknown]),
            part(106, "Known low", [{"amount": 2}]),
            part(107, "Unknown A", [unknown]),
            part(108, "Invalid", [{"amount": "broken"}]),
            part(109, "Missing amount", [{}]),
            part(110, "Zero and invalid", [{"amount": 0}, {"amount": "broken"}]),
            part(111, "Positive and invalid", [{"amount": 3}, {"amount": "broken"}]),
            part(112, "Unknown and invalid", [unknown, {"amount": "broken"}]),
            part(113, "Known low", [{"amount": 2}]),
            part(114, "Mixed low", [{"amount": 2}, unknown]),
            part(115, "Total zero", [], total_instock=0),
            part(116, "Unread", None),
            part(117, "Total positive", [], total_instock=20),
            part(118, "Other category", [{"amount": 3}], category="/api/categories/3"),
            part(119, "Other footprint", [{"amount": 4}], footprint="/api/footprints/5"),
            part(120, "Other parameter", [{"amount": 5}], parameters=[
                {"name": "通道数量", "value_text": "2"},
                {"name": "增益带宽积", "value_typ": 10, "unit": "MHz"},
            ]),
            part(121, "Outside keyword", [{"amount": 6}], description="other"),
        ],
    }


@contextmanager
def stock_search_app():
    data = catalog()
    methods = []

    def upstream(request):
        methods.append(request.method)
        if request.url.path == "/api/info":
            return httpx.Response(200, json={"version": "2.21.2"})
        items = data[request.url.path]
        return httpx.Response(200, json={"hydra:member": items, "hydra:totalItems": len(items)})

    def client_factory(*args, **kwargs):
        return PartDBClient(*args, **kwargs, transport=httpx.MockTransport(upstream))

    settings = Settings(
        _env_file=None, demo_mode=False, auth_mode="proxy",
        partdb_base_url="https://partdb.example", partdb_readonly_token="test-only",
        request_retries=0,
    )
    with patch("app.main.PartDBClient", client_factory):
        yield create_app(settings)
    assert methods and set(methods) == {"GET"}


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18033)
    args = parser.parse_args()
    with stock_search_app() as app:
        uvicorn.run(app, host="127.0.0.1", port=args.port)
