#!/usr/bin/env python3
"""Read-only Part-DB connection verification.

Usage:
    python scripts/verify_partdb.py

Environment:
    PARTDB_BASE_URL          default https://microelec-lab.duckdns.org
    PARTDB_READONLY_TOKEN    read-only token (preferred)
    PARTDB_TOKEN_FILE        path to a file containing the token

The script only performs GET requests against /api/*. It never prints the token.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

BASE = os.environ.get("PARTDB_BASE_URL", "https://microelec-lab.duckdns.org").rstrip("/")


def read_token() -> str:
    token = os.environ.get("PARTDB_READONLY_TOKEN", "").strip()
    if token:
        return token
    token_file = os.environ.get("PARTDB_TOKEN_FILE", "").strip()
    if token_file:
        path = Path(token_file)
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
    raise SystemExit("缺少 PARTDB_READONLY_TOKEN 或 PARTDB_TOKEN_FILE")


def main() -> int:
    token = read_token()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/ld+json"}
    client = httpx.Client(base_url=BASE, headers=headers, timeout=30.0, follow_redirects=True)
    print(f"base_url: {BASE}")
    try:
        info = client.get("/api/info")
        if info.status_code != 200:
            print(f"FAIL /api/info -> HTTP {info.status_code}")
            return 1
        info_json = info.json()
        print(f"api_info: version={info_json.get('version')} title={info_json.get('title')}")

        token_info = client.get("/api/tokens/current")
        if token_info.status_code == 200:
            data = token_info.json()
            print(f"token_current: level={data.get('level')} valid_until={data.get('valid_until')}")
        else:
            print(f"WARN /api/tokens/current -> HTTP {token_info.status_code}")

        required = ["/api/categories", "/api/footprints", "/api/parts", "/api/storage_locations"]
        for path in required:
            response = client.get(path, params={"itemsPerPage": 1})
            if response.status_code != 200:
                print(f"FAIL {path} -> HTTP {response.status_code}")
                return 1
            data = response.json()
            total = data.get("hydra:totalItems")
            members = data.get("hydra:member", [])
            print(f"GET {path}: HTTP 200, hydra:totalItems={total}, first_page={len(members)}")

        # Verify real pagination across more than one page is possible.
        response = client.get("/api/categories", params={"itemsPerPage": 2, "page": 1})
        data = response.json()
        view = data.get('hydra:view') or {}
        print(
            "pagination_probe: "
            f"total={data.get('hydra:totalItems')} page_size={len(data.get('hydra:member', []))} "
            f"has_view={bool(view)} has_next={'hydra:next' in view}"
        )
        page_two = client.get("/api/categories", params={"itemsPerPage": 2, "page": 2})
        print(f"pagination_page2: HTTP {page_two.status_code} ids={[item.get('id') for item in page_two.json().get('hydra:member', [])]}")

        # Fetch the full category collection to locate a real parameter example.
        categories: list[dict] = []
        page = 1
        while True:
            response = client.get("/api/categories", params={"itemsPerPage": 100, "page": page})
            if response.status_code != 200:
                print(f"FAIL categories page {page} -> HTTP {response.status_code}")
                return 1
            data = response.json()
            members = data.get("hydra:member", [])
            categories.extend(members)
            total = data.get("hydra:totalItems")
            if not members or (isinstance(total, int) and len(categories) >= total):
                break
            page += 1
        print(f"categories_all: {len(categories)} items across {page} page(s)")

        param_id = None
        for category in categories:
            parameters = category.get("parameters") or []
            if parameters:
                param_id = parameters[0].get("id")
                break
        if param_id:
            p = client.get(f"/api/parameters/{param_id}")
            if p.status_code == 200:
                pj = p.json()
                keys = sorted(k for k in pj.keys() if not k.startswith("@"))
                print("parameter_sample_fields: " + ", ".join(keys))
                print(
                    "parameter_sample: "
                    f"name={pj.get('name')} symbol={pj.get('symbol')} unit={pj.get('unit')} "
                    f"value_text={pj.get('value_text')!r} value_typ={pj.get('value_typ')!r}"
                )
            else:
                print(f"WARN /api/parameters/{param_id} -> HTTP {p.status_code}")

        # Part-DB may have zero parts; make that explicit.
        response = client.get("/api/parts", params={"itemsPerPage": 1})
        total_parts = response.json().get("hydra:totalItems")
        print(f"parts_total: {total_parts}")
        if total_parts:
            sample = client.get("/api/parts", params={"itemsPerPage": 1})
            members = sample.json().get("hydra:member", [])
            if members:
                print("part_sample_fields: " + ", ".join(sorted(k for k in members[0].keys() if not k.startswith("@"))))
        else:
            print("parts_note: 当前 Part-DB 中没有器件，无法从真实响应验证 part.parameters 的嵌套形状；适配层已兼容引用和完整对象两种形态。")

        print("RESULT: read-only verification passed")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
