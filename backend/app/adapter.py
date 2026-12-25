from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

RULES_PATH = Path(__file__).resolve().parent / "data" / "parameter_rules.json"

_PARAM_KEYS = ("symbol", "unit", "value_text", "value_typ", "value_min", "value_max", "group")


@dataclass(frozen=True)
class Rules:
    stock_names: frozenset[str]
    stock_symbols: frozenset[str]
    location_prefixes: tuple[str, ...]
    datasheet_keywords: tuple[str, ...]
    enum_parameter_names: frozenset[str]
    enum_max_distinct: int
    core_parameter_limit: int
    compare_limit: int


def load_rules(path: Path = RULES_PATH) -> Rules:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Rules(
        stock_names=frozenset(str(x).strip().casefold() for x in data.get("stock_parameter_names", [])),
        stock_symbols=frozenset(str(x).strip().upper() for x in data.get("stock_parameter_symbols", [])),
        location_prefixes=tuple(str(x) for x in data.get("location_prefixes", ["位置"])),
        datasheet_keywords=tuple(str(x).casefold() for x in data.get("datasheet_keywords", ["数据手册", "datasheet"])),
        enum_parameter_names=frozenset(str(x).strip().casefold() for x in data.get("enum_parameter_names", [])),
        enum_max_distinct=int(data.get("enum_max_distinct", 12)),
        core_parameter_limit=int(data.get("core_parameter_limit", 4)),
        compare_limit=int(data.get("compare_limit", 4)),
    )


@dataclass
class ParameterValue:
    id: int | None
    name: str
    symbol: str | None
    unit: str | None
    value_text: str | None
    value_typ: float | None
    value_min: float | None
    value_max: float | None
    group: str | None
    display: str
    numeric: float | None


@dataclass
class LocationValue:
    record_id: int | None
    part_id: int
    location_id: int | None
    location: str
    amount: float | None
    origin: str
    stock_state: str
    instock_unknown: bool = False


@dataclass
class PartRecord:
    id: int
    name: str
    mpn: str
    description: str
    manufacturer_name: str | None
    category_id: int | None
    category_name: str | None
    category_path: str | None
    footprint_id: int | None
    footprint_name: str | None
    footprint_path: str | None
    parameters: list[ParameterValue]
    stock: float | None
    stock_source: str
    stock_state: str
    has_unknown_stock: bool
    locations: list[LocationValue]
    stock_by_location: list[LocationValue]
    location_notes: list[str]
    datasheet_links: list[dict[str, str]]
    manufacturer_url: str | None
    partdb_url: str | None
    updated_at: str | None


@dataclass
class Snapshot:
    tree: list[dict[str, Any]]
    categories: list[dict[str, Any]]
    category_parent: dict[int, int | None]
    category_subtree: dict[int, list[int]]
    category_params: dict[int, list[dict[str, Any]]]
    footprints: list[dict[str, Any]]
    parts: list[PartRecord]
    loaded_at: datetime
    stale: bool
    demo: bool
    partdb_version: str | None
    warnings: list[str] = field(default_factory=list)


def _iri_id(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, dict):
        for key in ("id", "@id"):
            if key in value:
                found = _iri_id(value[key])
                if found is not None:
                    return found
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        if value.isdigit():
            return int(value)
        match = re.search(r"/(\d+)(?:\.jsonld)?$", value)
        if match:
            return int(match.group(1))
    return None


def _s(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _opt_s(value: Any) -> str | None:
    text = _s(value)
    return text or None


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _s(value).replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
        return float(match.group(0)) if match else None


def _stock_amount(value: Any) -> float | None:
    """Parse balances strictly; electrical parameter parsing stays permissive."""
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _parse_text_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _s(value).replace(",", "")
    if not text:
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def _fmt_num(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def _valid_url(value: Any) -> str | None:
    text = _s(value).rstrip(".,;")
    if not text:
        return None
    try:
        parsed = urlparse(text)
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return text
    return None


def _has_full_param_fields(value: Any) -> bool:
    return isinstance(value, dict) and any(key in value for key in _PARAM_KEYS)


def is_stock_parameter(name: str | None, symbol: str | None, rules: Rules) -> bool:
    if name and name.strip().casefold() in rules.stock_names:
        return True
    if symbol and symbol.strip().upper() in rules.stock_symbols:
        return True
    return False


def parse_location_notes(comment: str, rules: Rules) -> list[str]:
    values: list[str] = []
    for line in (comment or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        text = re.sub(r"^\s*[-*+]\s+", "", line.strip())
        for prefix in rules.location_prefixes:
            pattern = re.compile(
                r"^(?:\*\*)?" + re.escape(prefix) + r"(?:\*\*)?\s*[：:]\s*(?:\*\*)?\s*(.+?)\s*$"
            )
            match = pattern.match(text)
            if match:
                location = match.group(1).strip().strip("*").strip()
                if location and location not in values:
                    values.append(location)
                break
    return values


def parse_datasheet_links(comment: str, rules: Rules) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    md_link = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", re.IGNORECASE)
    raw_url = re.compile(r"(https?://[^\s<>)\]]+)", re.IGNORECASE)

    for line in (comment or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        # A markdown link is accepted only when "数据手册"/"datasheet" appears
        # in its label or in the text before the link on the same line. This
        # prevents a URL merely containing the word "datasheet" from qualifying.
        for match in md_link.finditer(line):
            label = _s(match.group(1)) or "数据手册"
            url = _valid_url(match.group(2))
            prefix = line[: match.start()].casefold()
            if not url:
                continue
            if not any(keyword in prefix or keyword in label.casefold() for keyword in rules.datasheet_keywords):
                continue
            if url not in seen:
                links.append({"label": label, "url": url})
                seen.add(url)
        for match in raw_url.finditer(line):
            url = _valid_url(match.group(1))
            if not url or url in seen:
                continue
            prefix = line[: match.start()].casefold()
            matched_keyword = next((keyword for keyword in rules.datasheet_keywords if keyword in prefix), None)
            if matched_keyword is None:
                continue
            links.append({"label": "数据手册" if matched_keyword == "数据手册" else "Datasheet", "url": url})
            seen.add(url)
    return links


def _merge_parameter(ref: Any, param_map: dict[int, dict[str, Any]], fallback: dict[str, Any] | None = None) -> tuple[dict[str, Any], int | None]:
    pid = _iri_id(ref)
    source: dict[str, Any] = dict(param_map.get(pid, {})) if pid else {}
    if isinstance(ref, dict):
        for key, value in ref.items():
            if key in ("@id", "@type", "element"):
                continue
            if value is not None and (key not in source or value != "" or key not in source):
                if key in _PARAM_KEYS or key in ("name", "id"):
                    if value != "" or key not in source:
                        source[key] = value
    if fallback:
        if not _s(source.get("name")) and _s(fallback.get("name")):
            source["name"] = fallback["name"]
        for key in ("symbol", "unit"):
            if not _s(source.get(key)) and _s(fallback.get(key)):
                source[key] = fallback[key]
    if pid is None:
        pid = _iri_id(source.get("id"))
    return source, pid


def _parameter_from_source(source: dict[str, Any], pid: int | None) -> ParameterValue:
    name = _s(source.get("name")) or "未命名参数"
    symbol = _opt_s(source.get("symbol"))
    unit = _opt_s(source.get("unit"))
    value_text = _opt_s(source.get("value_text"))
    value_typ = _num(source.get("value_typ"))
    value_min = _num(source.get("value_min"))
    value_max = _num(source.get("value_max"))
    numeric = value_typ
    if numeric is None and value_text:
        numeric = _parse_text_number(value_text)
    if numeric is None:
        numeric = value_max if value_max is not None else value_min

    display = ""
    if value_text:
        display = value_text
        if unit and re.fullmatch(r"[-+]?\d+(?:\.\d+)?", value_text) and unit not in value_text:
            display = f"{value_text} {unit}"
    elif value_typ is not None:
        display = _fmt_num(value_typ) + (f" {unit}" if unit else "")
    elif value_min is not None and value_max is not None:
        display = f"{_fmt_num(value_min)}–{_fmt_num(value_max)}" + (f" {unit}" if unit else "")
    elif value_max is not None:
        display = "≤" + _fmt_num(value_max) + (f" {unit}" if unit else "")
    elif value_min is not None:
        display = "≥" + _fmt_num(value_min) + (f" {unit}" if unit else "")

    return ParameterValue(
        id=pid,
        name=name,
        symbol=symbol,
        unit=unit,
        value_text=value_text,
        value_typ=value_typ,
        value_min=value_min,
        value_max=value_max,
        group=_opt_s(source.get("group")),
        display=display,
        numeric=numeric,
    )


def _ref_info(value: Any, lookup: dict[int, dict[str, Any]], fallback_id: int | None = None) -> tuple[int | None, str | None, str | None]:
    ref_id = _iri_id(value) if value is not None else fallback_id
    name: str | None = None
    path: str | None = None
    if isinstance(value, dict):
        name = _opt_s(value.get("name"))
        path = _opt_s(value.get("full_path"))
    if ref_id is not None and ref_id in lookup:
        info = lookup[ref_id]
        name = name or info.get("name")
        path = path or info.get("full_path")
    return ref_id, name, path


def _build_part(
    raw: dict[str, Any],
    *,
    category_nodes: dict[int, dict[str, Any]],
    footprint_nodes: dict[int, dict[str, Any]],
    storage_nodes: dict[int, dict[str, Any]],
    category_params: dict[int, list[dict[str, Any]]],
    param_map: dict[int, dict[str, Any]],
    rules: Rules,
    public_base_url: str,
) -> PartRecord:
    part_id = _iri_id(raw.get("id")) or _iri_id(raw.get("@id")) or 0
    cat_id, cat_name, cat_path = _ref_info(raw.get("category"), category_nodes)
    fp_id, fp_name, fp_path = _ref_info(raw.get("footprint"), footprint_nodes)
    manufacturer_name = None
    manufacturer = raw.get("manufacturer")
    if isinstance(manufacturer, dict):
        manufacturer_name = _opt_s(manufacturer.get("name"))

    comment = _s(raw.get("comment"))
    location_notes = parse_location_notes(comment, rules)
    datasheet_links = parse_datasheet_links(comment, rules)
    manufacturer_url = _valid_url(raw.get("manufacturer_product_url"))

    cat_defs = category_params.get(cat_id, []) if cat_id is not None else []
    fallback_by_name = {_s(item.get("name")): item for item in cat_defs if _s(item.get("name"))}
    order = {name: index for index, name in enumerate(fallback_by_name.keys())}
    parameters: list[ParameterValue] = []
    for ref in raw.get("parameters") or []:
        source, pid = _merge_parameter(ref, param_map)
        name_for_fallback = _s(source.get("name"))
        fallback = fallback_by_name.get(name_for_fallback)
        source, pid = _merge_parameter(ref, param_map, fallback)
        if _s(source.get("name")):
            parameters.append(_parameter_from_source(source, pid))
    parameters.sort(key=lambda p: (order.get(p.name, 10_000), p.name.casefold(), p.id or 0))

    lot_locations: list[LocationValue] = []
    raw_lots = raw.get("partLots")
    lots_available = isinstance(raw_lots, list)
    malformed_lots = False
    for lot in raw_lots if lots_available else []:
        if not isinstance(lot, dict):
            malformed_lots = True
            continue
        loc_id, loc_name, loc_path = _ref_info(lot.get("storage_location"), storage_nodes)
        unknown = lot.get("instock_unknown") is True
        amount = None if unknown else _stock_amount(lot.get("amount"))
        if unknown:
            state = "unknown"
        elif lot.get("instock_unknown", False) is not False:
            state, amount = "invalid", None
        elif lot.get("amount") is None:
            state = "missing"
        else:
            state = "known" if amount is not None else "invalid"
        lot_locations.append(LocationValue(
            record_id=_iri_id(lot.get("id")) or _iri_id(lot.get("@id")),
            part_id=part_id,
            location_id=loc_id,
            location=loc_path or loc_name or "未指定库位",
            amount=amount,
            origin="lots",
            stock_state=state,
            instock_unknown=unknown,
        ))

    valid_amounts = [item.amount for item in lot_locations if item.stock_state == "known"]
    has_unknown_stock = any(item.stock_state == "unknown" for item in lot_locations)
    unavailable = malformed_lots or any(item.stock_state in {"missing", "invalid"} for item in lot_locations)
    total_instock = _stock_amount(raw.get("total_instock"))
    if lot_locations or malformed_lots:
        stock_source = "lots"
        if unavailable:
            stock, stock_state = None, "unavailable"
        elif has_unknown_stock:
            stock = float(sum(valid_amounts)) if valid_amounts else None
            stock_state = "mixed" if valid_amounts else "unknown"
        else:
            stock, stock_state = float(sum(valid_amounts)), "known"
    elif lots_available and total_instock is not None:
        stock, stock_source, stock_state = total_instock, "partdb_total", "known"
    else:
        stock, stock_source, stock_state = None, "unknown", "unavailable"

    locations: list[LocationValue] = [LocationValue(**vars(item)) for item in lot_locations]
    for note in location_notes:
        if not any(item.location == note for item in locations):
            locations.append(
                LocationValue(
                    record_id=None,
                    part_id=part_id,
                    location_id=None,
                    location=note,
                    amount=None,
                    origin="note",
                    stock_state="missing",
                )
            )

    return PartRecord(
        id=part_id,
        name=_s(raw.get("name")) or "未命名器件",
        mpn=_s(raw.get("manufacturer_product_number")),
        description=_s(raw.get("description")),
        manufacturer_name=manufacturer_name,
        category_id=cat_id,
        category_name=cat_name,
        category_path=cat_path,
        footprint_id=fp_id,
        footprint_name=fp_name,
        footprint_path=fp_path,
        parameters=parameters,
        stock=stock,
        stock_source=stock_source,
        stock_state=stock_state,
        has_unknown_stock=has_unknown_stock,
        locations=locations,
        stock_by_location=lot_locations,
        location_notes=location_notes,
        datasheet_links=datasheet_links,
        manufacturer_url=manufacturer_url,
        partdb_url=f"{public_base_url}/zh/part/{part_id}" if part_id else None,
        updated_at=_opt_s(raw.get("lastModified")),
    )


def build_snapshot(
    *,
    raw_categories: list[dict[str, Any]],
    raw_footprints: list[dict[str, Any]],
    raw_parts: list[dict[str, Any]],
    raw_storage_locations: list[dict[str, Any]] | None,
    param_map: dict[int, dict[str, Any]],
    rules: Rules,
    loaded_at: datetime | None = None,
    demo: bool = False,
    partdb_version: str | None = None,
    warnings: list[str] | None = None,
    public_base_url: str = "",
) -> Snapshot:
    loaded_at = loaded_at or datetime.now(timezone.utc)
    category_nodes: dict[int, dict[str, Any]] = {}
    for raw in raw_categories:
        cid = _iri_id(raw.get("id")) or _iri_id(raw.get("@id"))
        if cid is None:
            continue
        category_nodes[cid] = {
            "id": cid,
            "name": _s(raw.get("name")) or "未命名类别",
            "parent_id": _iri_id(raw.get("parent")),
            "full_path": _s(raw.get("full_path")) or _s(raw.get("name")),
            "part_count": 0,
            "children": [],
        }
    for node in category_nodes.values():
        parent = category_nodes.get(node["parent_id"]) if node["parent_id"] is not None else None
        if parent is not None:
            parent["children"].append(node)
    tree = sorted(
        (node for node in category_nodes.values() if node["parent_id"] not in category_nodes or node["parent_id"] is None),
        key=lambda node: node["id"],
    )
    for node in category_nodes.values():
        node["children"].sort(key=lambda item: item["id"])
    tree.sort(key=lambda item: item["id"])

    category_subtree: dict[int, list[int]] = {}
    def collect(node: dict[str, Any]) -> list[int]:
        ids = [node["id"]]
        for child in node["children"]:
            ids.extend(collect(child))
        category_subtree[node["id"]] = ids
        return ids
    for root in tree:
        collect(root)

    category_params: dict[int, list[dict[str, Any]]] = {}
    for cid in category_nodes:
        raw = next((item for item in raw_categories if (_iri_id(item.get("id")) or _iri_id(item.get("@id"))) == cid), {})
        defs: list[dict[str, Any]] = []
        for ref in raw.get("parameters") or []:
            source, pid = _merge_parameter(ref, param_map)
            if not _s(source.get("name")):
                continue
            defs.append({
                "id": pid,
                "name": _s(source.get("name")),
                "symbol": _opt_s(source.get("symbol")),
                "unit": _opt_s(source.get("unit")),
            })
        category_params[cid] = defs

    footprint_nodes: dict[int, dict[str, Any]] = {}
    footprints: list[dict[str, Any]] = []
    for raw in raw_footprints:
        fid = _iri_id(raw.get("id")) or _iri_id(raw.get("@id"))
        if fid is None:
            continue
        node = {
            "id": fid,
            "name": _s(raw.get("name")) or "未命名封装",
            "full_path": _s(raw.get("full_path")) or _s(raw.get("name")),
            "parent_id": _iri_id(raw.get("parent")),
        }
        footprint_nodes[fid] = node
        footprints.append(node)
    footprints.sort(key=lambda item: item["id"])

    storage_nodes: dict[int, dict[str, Any]] = {}
    for raw in raw_storage_locations or []:
        sid = _iri_id(raw.get("id")) or _iri_id(raw.get("@id"))
        if sid is None:
            continue
        storage_nodes[sid] = {
            "id": sid,
            "name": _s(raw.get("name")),
            "full_path": _s(raw.get("full_path")) or _s(raw.get("name")),
        }

    parts = [
        _build_part(
            raw,
            category_nodes=category_nodes,
            footprint_nodes=footprint_nodes,
            storage_nodes=storage_nodes,
            category_params=category_params,
            param_map=param_map,
            rules=rules,
            public_base_url=public_base_url.rstrip("/"),
        )
        for raw in raw_parts
    ]
    parts.sort(key=lambda part: part.name.casefold())

    for part in parts:
        cat_id = part.category_id
        guard = 0
        while cat_id is not None and cat_id in category_nodes and guard < 100:
            category_nodes[cat_id]["part_count"] += 1
            cat_id = category_nodes[cat_id]["parent_id"]
            guard += 1

    return Snapshot(
        tree=tree,
        categories=list(sorted(category_nodes.values(), key=lambda item: item["id"])),
        category_parent={cid: node["parent_id"] for cid, node in category_nodes.items()},
        category_subtree=category_subtree,
        category_params=category_params,
        footprints=footprints,
        parts=parts,
        loaded_at=loaded_at,
        stale=False,
        demo=demo,
        partdb_version=partdb_version,
        warnings=list(warnings or []),
    )


def collect_missing_parameter_ids(
    raw_categories: list[dict[str, Any]], raw_parts: list[dict[str, Any]]
) -> list[int]:
    ids: set[int] = set()
    for category in raw_categories:
        for ref in category.get("parameters") or []:
            pid = _iri_id(ref)
            if pid is not None and not _has_full_param_fields(ref):
                ids.add(pid)
    for part in raw_parts:
        for ref in part.get("parameters") or []:
            pid = _iri_id(ref)
            if pid is not None and not _has_full_param_fields(ref):
                ids.add(pid)
    return sorted(ids)
