#!/usr/bin/env python3
"""Inventory the bundled OpenAPI offline. Exit 2 means writes remain blocked.

No HTTP client, application imports, configuration, credentials, or writes.
An interface declaration is never evidence of live safety.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[1] / "docs" / "partdb-openapi-2.21.2.json"
HTTP_METHODS = ("delete", "get", "head", "options", "patch", "post", "put", "trace")


def inspect_archive(raw: bytes) -> dict:
    document = json.loads(raw)
    schemas = document["components"]["schemas"]
    lot = schemas["PartLot-Read"]["properties"]
    part = schemas["Part-Read"]["properties"]
    unit = schemas["MeasurementUnit-Read"]["properties"]
    item = document["paths"]["/api/part_lots/{id}"]
    patch = item["patch"]
    write = schemas["PartLot-Write.jsonMergePatch"]["properties"]
    # Only print finite numbers and bounded protocol vocabulary, never arbitrary
    # descriptions, examples, security definitions, URLs, headers or bodies.
    media_types = patch["requestBody"]["content"]
    if not set(media_types) <= {
        "application/json", "application/ld+json", "application/merge-patch+json",
        "application/vnd.api+json",
    }:
        raise ValueError("unrecognized media type")
    if any(not re.fullmatch(r"[1-5][0-9]{2}|default", code) for code in patch["responses"]):
        raise ValueError("invalid response code")
    amount = write["amount"]
    if amount["type"] not in ("number", "integer"):
        raise ValueError("invalid amount type")
    minimum = amount["minimum"]
    if type(minimum) not in (int, float) or not math.isfinite(minimum):
        raise ValueError("invalid amount minimum")
    headers = {
        parameter["name"].lower()
        for parameter in [*item.get("parameters", []), *patch.get("parameters", [])]
        if parameter.get("in") == "header"
    }
    return {
        "evidence_level": "offline-openapi-only",
        "write_gate": "blocked",
        "live_verification_performed": False,
        "archive_sha256": hashlib.sha256(raw).hexdigest(),
        "lot_item_methods": [method for method in HTTP_METHODS if method in item],
        "lot_read_fields": [key for key in ("id", "amount", "instock_unknown", "storage_location") if key in lot],
        "lot_read_declares_part": "part" in lot,
        "part_read_declares_lots": "partLots" in part,
        "part_read_declares_unit": "partUnit" in part,
        "patch_contract": {
            "media_types": sorted(patch["requestBody"]["content"]),
            "write_fields": [key for key in ("amount", "instock_unknown", "part", "storage_location") if key in write],
            "amount_type": write["amount"]["type"],
            "amount_minimum": write["amount"]["minimum"],
            "precondition_headers": [key for key in ("if-match", "if-unmodified-since") if key in headers],
            "responses": sorted(patch["responses"]),
        },
        "unverified_requirements": [
            "controlled-instance", "least-privilege", "cross-entry-concurrency",
            "mode-race", "operation-linked-outcome", "durable-recovery",
        ],
        "unit_read_fields": [key for key in ("unit", "is_integer", "name", "id") if key in unit],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openapi", default=str(ARCHIVE), help="local OpenAPI JSON file only")
    args = parser.parse_args()
    try:
        if "://" in args.openapi or args.openapi.startswith(("//", "\\")):
            raise ValueError("local files only")
        report = inspect_archive(Path(args.openapi).read_bytes())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        print(json.dumps({
            "evidence_level": "offline-openapi-only", "write_gate": "blocked",
            "live_verification_performed": False, "error": "invalid-local-openapi",
        }))
        return 1
    print(json.dumps(report, indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())




