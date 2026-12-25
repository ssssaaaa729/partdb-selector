from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .adapter import (
    LocationValue,
    PartRecord,
    ParameterValue,
    Snapshot,
    build_snapshot,
    collect_missing_parameter_ids,
    is_stock_parameter,
    load_rules,
)
from .concurrency import map_bounded
from .config import Settings
from .errors import ResourceNotFound, UpstreamError
from .models import (
    CategoryCounts,
    CategoryNode,
    CategoryRef,
    DatasheetLink,
    FilterOption,
    FilterSpec,
    FiltersResponse,
    FootprintRef,
    LocationStock,
    MetaResponse,
    ParameterView,
    PartDetail,
    PartSummary,
    PartStock,
    SearchRequest,
    SearchResponse,
)
from .partdb import PartDBClient
from .stock_observations import StockObservationStore

logger = logging.getLogger(__name__)
STOCK_SWEEP_INTERVAL = 15
STOCK_SWEEP_READ_TIMEOUT = 4
STOCK_SWEEP_WAIT = 5

DEMO_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "demo_catalog.json"


class CatalogService:
    """Builds a normalized, cached read-only snapshot from Part-DB.

    The service never writes to Part-DB. It filters, normalizes and paginates
    data itself so that the browser-facing API only returns whitelisted fields.
    """

    def __init__(self, settings: Settings, client: PartDBClient | None = None) -> None:
        self.settings = settings
        self.client = client
        self.rules = load_rules()
        self._snapshot: Snapshot | None = None
        self._expires_at = 0.0
        self._refresh_task: asyncio.Task[None] | None = None
        self._last_refresh_error = False
        self._stock_refresh_task: asyncio.Task[None] | None = None
        self._stock_refresh_after = 0.0
        self._stock_refresh_incomplete = False
        observation_path = settings.stock_observation_path
        if observation_path is None:
            observation_path = (str(Path(settings.stock_journal_path).with_suffix(".observations.sqlite3")) if settings.stock_journal_path
                                else ":memory:" if settings.demo_mode
                                else str(Path(__file__).resolve().parents[2] / "runtime" / "stock-observations.sqlite3"))
        if (settings.stock_journal_path and observation_path != ":memory:"
                and Path(observation_path).resolve() == Path(settings.stock_journal_path).resolve()):
            raise RuntimeError("观察协调数据库必须与操作流水分文件，避免跨事务死锁")
        if observation_path == ":memory:" and not settings.demo_mode:
            raise RuntimeError("真实库存观察不能使用进程内协调")
        self._stock_store = StockObservationStore(observation_path, settings.partdb_base_url.rstrip("/"))

    async def aclose(self) -> None:
        for task in (self._refresh_task, self._stock_refresh_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if self.client is not None:
            await self.client.aclose()
        self._stock_store.close()

    def _load_demo_raw(self) -> dict[str, Any]:
        return json.loads(DEMO_CATALOG_PATH.read_text(encoding="utf-8"))

    def part_name(self, part_id: int) -> str | None:
        snapshot = self._snapshot
        if snapshot is None:
            return None
        for part in snapshot.parts:
            if part.id == part_id:
                return part.name
        return None

    async def _fetch_parameters(self, ids: list[int]) -> tuple[dict[int, dict[str, Any]], list[str]]:
        if self.client is None or not ids:
            return {}, []
        semaphore = asyncio.Semaphore(self.settings.upstream_concurrency)
        warnings: list[str] = []

        async def fetch_one(pid: int) -> tuple[int, dict[str, Any] | None]:
            async with semaphore:
                try:
                    return pid, await self.client.get_parameter(pid)
                except UpstreamError as exc:
                    if exc.code == "upstream_unauthorized":
                        raise
                    if exc.code != "not_found":
                        warnings.append(f"读取参数 {pid} 失败")
                    return pid, None

        results = await asyncio.gather(*(fetch_one(pid) for pid in ids))
        param_map = {pid: data for pid, data in results if data is not None}
        failed = len(ids) - len(param_map)
        if failed:
            warnings.append(f"有 {failed} 个参数定义未能读取，相关字段可能为空")
        return param_map, warnings

    async def _build_live_snapshot(self) -> Snapshot:
        if self.client is None:
            raise RuntimeError("Part-DB 客户端未初始化")
        loaded_at = datetime.now(timezone.utc)
        raw_categories, raw_footprints, raw_parts, raw_storage_locations, info = await asyncio.gather(
            self.client.get_collection("/api/categories"),
            self.client.get_collection("/api/footprints"),
            self.client.get_collection("/api/parts"),
            self.client.get_collection("/api/storage_locations"),
            self.client.get_info(),
        )
        parameter_ids = collect_missing_parameter_ids(raw_categories, raw_parts)
        param_map, warnings = await self._fetch_parameters(parameter_ids)
        return build_snapshot(
            raw_categories=raw_categories,
            raw_footprints=raw_footprints,
            raw_parts=raw_parts,
            raw_storage_locations=raw_storage_locations,
            param_map=param_map,
            rules=self.rules,
            loaded_at=loaded_at,
            demo=False,
            partdb_version=str(info.get("version") or ""),
            warnings=warnings,
            public_base_url=self.settings.public_base_url,
        )

    def _build_demo_snapshot(self) -> Snapshot:
        raw = self._load_demo_raw()
        return build_snapshot(
            raw_categories=raw.get("categories", []),
            raw_footprints=raw.get("footprints", []),
            raw_parts=raw.get("parts", []),
            raw_storage_locations=raw.get("storage_locations", []),
            param_map={},
            rules=self.rules,
            loaded_at=datetime.now(timezone.utc),
            demo=True,
            partdb_version="demo",
            warnings=["当前显示的是演示数据，不代表实验室真实库存。"],
            public_base_url=self.settings.public_base_url,
        )

    async def _load_snapshot(self) -> Snapshot:
        if self.settings.demo_mode:
            return self._build_demo_snapshot()
        return await self._build_live_snapshot()

    def start(self) -> None:
        """Begin warming the shared catalog without delaying application startup."""
        self._ensure_refresh()

    def _ensure_refresh(self) -> None:
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._refresh_loop())

    async def _refresh_loop(self) -> None:
        while True:
            try:
                snapshot = await self._load_snapshot()
            except asyncio.CancelledError:
                raise
            except Exception:
                self._last_refresh_error = True
                # Keep the service available and retry in the background.
                await asyncio.sleep(15)
                continue
            # A single reference swap keeps every endpoint on the same generation.
            self._snapshot = snapshot
            self._expires_at = time.monotonic() + self.settings.cache_ttl_seconds
            self._last_refresh_error = False
            return

    async def get_snapshot(self, *, force: bool = False) -> Snapshot:
        now = time.monotonic()
        if self._snapshot is None:
            self._ensure_refresh()
            raise UpstreamError("catalog_unavailable", "目录数据暂不可用，正在加载，请稍后重试")
        if force or now >= self._expires_at:
            self._ensure_refresh()
        if now >= self._expires_at or self._last_refresh_error:
            return replace(self._snapshot, stale=True)
        return self._snapshot

    @staticmethod
    def _iso(dt: datetime) -> str:
        return dt.astimezone(timezone.utc).isoformat()

    def _summary_fields(self, record: PartRecord) -> dict[str, Any]:
        category = None
        if record.category_id is not None:
            category = CategoryRef(
                id=record.category_id,
                name=record.category_name or "未命名类别",
                full_path=record.category_path or record.category_name or "",
            )
        footprint = None
        if record.footprint_id is not None:
            footprint = FootprintRef(
                id=record.footprint_id,
                name=record.footprint_name or "未命名封装",
                full_path=record.footprint_path or record.footprint_name or "",
            )
        core_parameters = [
            self._parameter_view(param)
            for param in record.parameters
            if not is_stock_parameter(param.name, param.symbol, self.rules) and param.display
        ][: self.rules.core_parameter_limit]
        return {
            "id": record.id,
            "name": record.name,
            "mpn": record.mpn,
            "description": record.description,
            "manufacturer": record.manufacturer_name,
            "category": category,
            "footprint": footprint,
            "stock": record.stock,
            "stock_source": record.stock_source,
            "stock_state": record.stock_state,
            "has_unknown_stock": record.has_unknown_stock,
            "locations": [
                LocationStock(
                    record_id=item.record_id,
                    part_id=item.part_id,
                    location_id=item.location_id,
                    location=item.location,
                    amount=item.amount,
                    origin=item.origin,  # type: ignore[arg-type]
                    stock_state=item.stock_state,  # type: ignore[arg-type]
                    instock_unknown=item.instock_unknown,
                )
                for item in record.locations
            ],
            "core_parameters": core_parameters,
            "datasheet_links": [DatasheetLink(**link) for link in record.datasheet_links],
            "partdb_url": record.partdb_url,
            "updated_at": record.updated_at,
        }

    @staticmethod
    def _parameter_view(param: ParameterValue) -> ParameterView:
        return ParameterView(
            id=param.id,
            name=param.name,
            symbol=param.symbol,
            unit=param.unit,
            value_text=param.value_text,
            value_typ=param.value_typ,
            value_min=param.value_min,
            value_max=param.value_max,
            group=param.group,
            display=param.display,
        )

    async def meta(self) -> MetaResponse:
        snapshot = self._snapshot
        available = snapshot is not None
        expired = available and time.monotonic() >= self._expires_at
        return MetaResponse(
            site_title=self.settings.site_name,
            demo_mode=bool(snapshot and snapshot.demo),
            partdb_version=snapshot.partdb_version if snapshot else None,
            source_loaded_at=self._iso(snapshot.loaded_at) if snapshot else None,
            stale=bool(available and (expired or self._last_refresh_error)),
            refreshing=bool(self._refresh_task and not self._refresh_task.done()),
            available=available,
            counts=CategoryCounts(
                parts=len(snapshot.parts) if snapshot else 0,
                categories=len(snapshot.categories) if snapshot else 0,
                footprints=len(snapshot.footprints) if snapshot else 0,
            ),
            partdb_public_url=self.settings.public_base_url,
            compare_limit=self.rules.compare_limit,
        )

    async def categories(self) -> list[CategoryNode]:
        snapshot = await self.get_snapshot()
        return [CategoryNode(**node) for node in snapshot.tree]

    async def footprints(self) -> list[FootprintRef]:
        snapshot = await self.get_snapshot()
        return [
            FootprintRef(
                id=node["id"],
                name=node["name"],
                full_path=node["full_path"],
                parent_id=node.get("parent_id"),
            )
            for node in snapshot.footprints
        ]

    def _part_subset(self, snapshot: Snapshot, category_id: int | None) -> list[PartRecord]:
        if category_id is None:
            return list(snapshot.parts)
        if category_id not in snapshot.category_subtree:
            raise ResourceNotFound("分类不存在")
        allowed = set(snapshot.category_subtree[category_id])
        return [part for part in snapshot.parts if part.category_id in allowed]

    @staticmethod
    def _value_filter(instances: list[ParameterValue], criterion_name: str, criterion: Any) -> bool:
        if not instances:
            return False
        for param in instances:
            if param.name != criterion_name:
                continue
            ok = True
            if criterion.values:
                allowed = {str(value).casefold() for value in criterion.values}
                if (param.display or "").casefold() not in allowed and (param.value_text or "").casefold() not in allowed:
                    ok = False
            if ok and criterion.text:
                needle = criterion.text.casefold()
                if needle not in (param.display or "").casefold() and needle not in (param.value_text or "").casefold():
                    ok = False
            if ok and (criterion.min is not None or criterion.max is not None):
                if param.numeric is None:
                    ok = False
                else:
                    if criterion.min is not None and param.numeric < criterion.min:
                        ok = False
                    if criterion.max is not None and param.numeric > criterion.max:
                        ok = False
            if ok:
                return True
        return False

    @staticmethod
    def _haystack(part: PartRecord) -> str:
        return " ".join(
            [
                part.name,
                part.mpn,
                part.description,
                part.manufacturer_name or "",
                part.category_name or "",
                " ".join(part.location_notes),
            ]
        ).casefold()

    def _search_snapshot(
        self, snapshot: Snapshot, observations: dict[int, PartStock], failures: set[int],
    ) -> Snapshot:
        """Overlay shared, ordered observations BEFORE membership/order/pagination."""
        def locations(values: list[LocationStock]) -> list[LocationValue]:
            return [LocationValue(**{
                key: getattr(value, key) for key in LocationValue.__dataclass_fields__
            }) for value in values]

        parts: list[PartRecord] = []
        stale = snapshot.stale
        for part in snapshot.parts:
            observed = observations.get(part.id)
            stale = stale or part.id in failures
            if observed is None:
                parts.append(part)
                continue
            parts.append(replace(
                part, stock=observed.stock, stock_source=observed.stock_source,
                stock_state=observed.stock_state,
                has_unknown_stock=observed.has_unknown_stock,
                locations=locations(observed.locations),
                stock_by_location=locations(observed.stock_by_location),
                location_notes=list(observed.location_notes),
            ))
            stale = stale or observed.stock_stale
        return replace(snapshot, parts=parts, stale=stale)

    async def _sweep_stock(self, ids: list[int]) -> None:
        async def fetch(part_id: int) -> PartStock | str:
            try:
                return await asyncio.wait_for(self._read_part_stock(part_id), STOCK_SWEEP_READ_TIMEOUT)
            except (UpstreamError, ResourceNotFound, TimeoutError) as exc:
                return getattr(exc, "message", "库存回查超时或不可用")

        self._stock_refresh_incomplete = False
        try:
            # Keep upstream capacity for interactive reads. No network await
            # ever runs inside the stock write barrier in this path.
            batch_size = min(2, self.settings.upstream_concurrency)
            for offset in range(0, len(ids), batch_size):
                batch = ids[offset : offset + batch_size]
                for _ in range(2):
                    async with self._stock_store.ordered() as db:
                        guard = self._stock_store.revision(db)
                    values = await map_bounded(batch, batch_size, fetch)
                    async with self._stock_store.ordered() as db:
                        if self._stock_store.revision(db) != guard:
                            # A read or movement overlapped the fetch. Re-read
                            # rather than assigning a newer revision to old data.
                            continue
                        for part_id, value in zip(batch, values):
                            if isinstance(value, PartStock):
                                self._stock_store.clear_failure(db, part_id)
                                self._stock_store.save(db, value)
                            else:
                                self._retain_failed_stock(db, part_id, value)
                    break
                else:
                    self._stock_refresh_incomplete = True
        except Exception as exc:
            self._stock_refresh_incomplete = True
            logger.warning("Stock search refresh stopped (%s)", type(exc).__name__)
        finally:
            self._stock_refresh_after = time.monotonic() + STOCK_SWEEP_INTERVAL

    async def search(
        self, request: SearchRequest, *, stock: Literal["live", "preview", "refresh"] = "live",
    ) -> SearchResponse:
        snapshot = await self.get_snapshot()
        if request.category_id is not None and request.category_id not in snapshot.category_subtree:
            raise ResourceNotFound("分类不存在")
        needed = False
        if stock == "live":
            # Compatibility path for existing API consumers.
            async with self._stock_store.ordered() as db:
                observations = self._stock_store.load(db)
                failures = self._stock_store.failures(db)
                ids = [part.id for part in snapshot.parts if part.id in observations or part.id in failures]

                async def refresh_one(part_id: int) -> None:
                    try:
                        await self._observe_stock(part_id, db)
                    except (UpstreamError, ResourceNotFound):
                        pass

                await map_bounded(ids, self.settings.upstream_concurrency, refresh_one)
                revision = self._stock_store.revision(db)
                if ids:
                    observations = self._stock_store.load(db)
                    failures = self._stock_store.failures(db)
                snapshot = self._search_snapshot(snapshot, observations, failures)
        else:
            revision, observations, failures = await self._stock_store.read_committed()
            ids = [part.id for part in snapshot.parts if part.id in observations or part.id in failures]
            task = self._stock_refresh_task
            due = bool(ids) and time.monotonic() >= self._stock_refresh_after
            if stock == "refresh" and due and (task is None or task.done()):
                task = self._stock_refresh_task = asyncio.create_task(self._sweep_stock(ids))
            if stock == "refresh":
                catalog_job = self._refresh_task if snapshot.stale and not self._last_refresh_error else None
                tasks = [job for job in (task, catalog_job) if job is not None and not job.done()]
                if tasks:
                    # All clients join the same sweep. A slow upstream cannot
                    # hold a single HTTP request open indefinitely.
                    await asyncio.wait(tasks, timeout=STOCK_SWEEP_WAIT)
                    revision, observations, failures = await self._stock_store.read_committed()
                    snapshot = await self.get_snapshot()
            running = self._stock_refresh_task is not None and not self._stock_refresh_task.done()
            catalog_loading = (snapshot.stale and not self._last_refresh_error and self._refresh_task is not None
                               and not self._refresh_task.done())
            needed = running or catalog_loading or (stock == "preview" and due and (task is None or task.done()))
            snapshot = self._search_snapshot(snapshot, observations, failures)
            if self._stock_refresh_incomplete:
                snapshot = replace(snapshot, stale=True)
        result = self._filter_search_snapshot(request, snapshot)
        return result.model_copy(update={"stock_refresh_needed": needed, "stock_revision": str(revision)})

    def _filter_search_snapshot(self, request: SearchRequest, snapshot: Snapshot) -> SearchResponse:
        if request.category_id is not None and request.category_id not in snapshot.category_subtree:
            raise ResourceNotFound("分类不存在")
        category_ids = set(snapshot.category_subtree[request.category_id]) if request.category_id is not None else None

        tokens = [token.casefold() for token in request.q.split() if token.strip()]
        filters_by_name: dict[str, list[Any]] = defaultdict(list)
        for criterion in request.filters:
            filters_by_name[criterion.name].append(criterion)

        results: list[PartRecord] = []
        for part in snapshot.parts:
            if category_ids is not None and part.category_id not in category_ids:
                continue
            if request.footprint_id is not None and part.footprint_id != request.footprint_id:
                continue
            if request.in_stock_only:
                # A broken sibling record makes the total unavailable, but does
                # not erase an explicitly positive or unknown stock record.
                available = part.has_unknown_stock or (part.stock is not None and part.stock > 0)
                if not available and not any(
                    row.stock_state == "known" and row.amount is not None and row.amount > 0
                    for row in part.stock_by_location
                ):
                    continue
            if tokens:
                haystack = self._haystack(part)
                if not all(token in haystack for token in tokens):
                    continue
            if filters_by_name:
                grouped: dict[str, list[ParameterValue]] = defaultdict(list)
                for param in part.parameters:
                    if param.name in filters_by_name:
                        grouped[param.name].append(param)
                if not all(
                    any(self._value_filter(grouped.get(name, []), name, criterion) for criterion in criteria)
                    for name, criteria in filters_by_name.items()
                ):
                    continue
            results.append(part)

        if request.sort in {"stock_desc", "stock_asc"}:
            def stock_key(part: PartRecord) -> tuple:
                # Exact totals and counted subtotals have separate rankings.
                # Unknown/unavailable records have no numeric sort key.
                label = (part.name.casefold(), part.id)
                if part.stock_state in {"known", "mixed"} and part.stock is not None:
                    group = 0 if part.stock_state == "known" else 1
                    amount = -part.stock if request.sort == "stock_desc" else part.stock
                    return (group, amount, *label)
                return (2 if part.stock_state == "unknown" else 3, *label)

            results.sort(key=stock_key)
        elif request.sort == "updated_desc":
            results.sort(key=lambda part: (part.updated_at or "", part.name.casefold(), part.id), reverse=True)
        else:
            results.sort(key=lambda part: (part.name.casefold(), part.id))

        total = len(results)
        page_size = min(max(request.page_size, 1), self.settings.page_size_max)
        page = min(max(request.page, 1), max(1, (total + page_size - 1) // page_size))
        start = (page - 1) * page_size
        page_parts = results[start : start + page_size]
        return SearchResponse(
            items=[PartSummary(**self._summary_fields(part)) for part in page_parts],
            total=total,
            page=page,
            page_size=page_size,
            stale=snapshot.stale,
            source_loaded_at=self._iso(snapshot.loaded_at),
            warnings=snapshot.warnings,
        )

    @asynccontextmanager
    async def stock_mutation(self, part_id: int, record_id: int | None = None):
        """Shared read/write barrier, NOT proof of upstream atomicity.

        Callers mark changed/ambiguous only; a proven rejection changes no balance.
        Commit the conservative mask even if writing the operation journal fails.
        """
        failure = None
        async with self._stock_store.ordered() as db:
            state = {"invalidate": False}
            try:
                yield state
            except BaseException as exc:
                failure = exc
            finally:
                if state["invalidate"]:
                    previous = self._stock_store.get(db, part_id)
                    def mask(record: LocationStock) -> LocationStock:
                        if record.stock_state != "known" or (record_id is not None and record.record_id != record_id):
                            return record
                        return record.model_copy(update={"amount": None, "stock_state": "invalid"})
                    stock = PartStock(
                        id=part_id,
                        stock_source=previous.stock_source if previous else "unknown",
                        has_unknown_stock=previous.has_unknown_stock if previous else False,
                        location_notes=previous.location_notes if previous else [],
                        stock_source_loaded_at=previous.stock_source_loaded_at if previous else None,
                        locations=[mask(item) for item in previous.locations] if previous else [],
                        stock_by_location=[mask(item) for item in previous.stock_by_location] if previous else [],
                        stock_error="变动后的库存余额尚未核实",
                    )
                    self._stock_store.save(db, stock)
        if failure is not None:
            raise failure

    def _retain_failed_stock(self, db, part_id: int, message: str) -> PartStock | None:
        self._stock_store.failed(db, part_id, message)
        previous = self._stock_store.get(db, part_id)
        if previous is None:
            return None
        return self._stock_store.save(db, previous.model_copy(update={"stock_stale": True, "stock_error": message}),
                                      advance=False)

    async def _observe_stock(self, part_id: int, db) -> PartStock:
        try:
            observation = await self._read_part_stock(part_id)
        except (UpstreamError, ResourceNotFound) as exc:
            retained = self._retain_failed_stock(db, part_id, exc.message)
            if retained is None:
                raise
            return retained
        self._stock_store.clear_failure(db, part_id)
        return self._stock_store.save(db, observation)

    async def part_stock(self, part_id: int) -> PartStock:
        failure = None
        async with self._stock_store.ordered() as db:
            try:
                observation = await self._observe_stock(part_id, db)
            except (UpstreamError, ResourceNotFound) as exc:
                failure = exc
        if failure is not None:
            raise failure
        return observation

    async def _read_part_stock(self, part_id: int) -> PartStock:
        if self.settings.demo_mode:
            demo = self._load_demo_raw()
            raw = next((part for part in demo["parts"] if part["id"] == part_id), None)
            if raw is None:
                raise ResourceNotFound("未找到该器件")
            storage = demo.get("storage_locations", [])
        else:
            if self.client is None:
                raise RuntimeError("Part-DB 客户端未初始化")
            raw = await self.client.get_part(part_id)
            # Preserve resolved paths for IRI-only references without coupling
            # stock freshness to a background catalog snapshot.
            storage = [
                {"id": item.location_id, "full_path": item.location}
                for part in self._snapshot.parts if part.id == part_id
                for item in part.stock_by_location if item.location_id is not None
            ] if self._snapshot is not None else []
        loaded_at = datetime.now(timezone.utc)
        normalized = build_snapshot(
            raw_categories=[], raw_footprints=[],
            raw_parts=[{key: raw[key] for key in ("id", "@id", "partLots", "total_instock", "comment") if key in raw}],
            raw_storage_locations=storage,
            param_map={}, rules=self.rules, loaded_at=loaded_at,
        ).parts[0]
        if (normalized.id != part_id
                or (normalized.stock_state == "unavailable" and not any(
                    row.stock_state in {"known", "unknown"} for row in normalized.stock_by_location))):
            raise UpstreamError("upstream_bad_response", "Part-DB 库存数据不完整或无法解析", 502)
        fields = self._summary_fields(normalized)
        return PartStock(
            **fields,
            stock_by_location=[LocationStock(**vars(item)) for item in normalized.stock_by_location],
            location_notes=normalized.location_notes,
            stock_source_loaded_at=self._iso(loaded_at),
            stock_stale=normalized.stock_state == "unavailable",
            stock_error="部分库存记录缺失或无法解析；正常记录仍可查看" if normalized.stock_state == "unavailable" else None,
        )

    async def part_detail(self, part_id: int) -> PartDetail:
        snapshot = await self.get_snapshot()
        record = next((part for part in snapshot.parts if part.id == part_id), None)
        if record is None:
            # Do not force a full upstream refresh for every unknown id. A newly
            # added part becomes visible after the normal cache TTL expires.
            raise ResourceNotFound("未找到该器件")

        fields = self._summary_fields(record)
        fields.update(
            {
                "parameters": [self._parameter_view(param) for param in record.parameters],
                "stock_by_location": [
                    LocationStock(**vars(item))
                    for item in record.stock_by_location
                ],
                "location_notes": record.location_notes,
                "manufacturer_url": record.manufacturer_url,
            }
        )
        try:
            stock = await self.part_stock(part_id)
        except UpstreamError as exc:
            stock = PartStock(id=part_id, stock_error=exc.message)
        fields.update(stock.model_dump())
        return PartDetail(**fields)

    async def filters(self, category_id: int) -> FiltersResponse:
        snapshot = await self.get_snapshot()
        if category_id not in snapshot.category_subtree:
            raise ResourceNotFound("分类不存在")
        cat_ids = set(snapshot.category_subtree[category_id])
        parts = self._part_subset(snapshot, category_id)

        defs_by_name: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for cid in snapshot.category_subtree[category_id]:
            for definition in snapshot.category_params.get(cid, []):
                if is_stock_parameter(definition.get("name"), definition.get("symbol"), self.rules):
                    continue
                name = str(definition.get("name") or "").strip()
                if not name:
                    continue
                if name not in defs_by_name:
                    defs_by_name[name] = dict(definition)
                    order.append(name)

        instances: dict[str, list[ParameterValue]] = defaultdict(list)
        extra_names: set[str] = set()
        for part in parts:
            for param in part.parameters:
                if is_stock_parameter(param.name, param.symbol, self.rules):
                    continue
                if param.name in defs_by_name:
                    instances[param.name].append(param)
                else:
                    extra_names.add(param.name)
                    instances[param.name].append(param)
        order.extend(sorted(extra_names))

        specs: list[FilterSpec] = []
        for name in order:
            definition = defs_by_name.get(name, {})
            values = instances.get(name, [])
            unit = definition.get("unit") or next((p.unit for p in values if p.unit), None)
            symbol = definition.get("symbol") or next((p.symbol for p in values if p.symbol), None)
            distinct = sorted({p.display for p in values if p.display}, key=lambda value: value.casefold())
            numeric_values = [p.numeric for p in values if p.numeric is not None]

            if name.casefold() in self.rules.enum_parameter_names:
                kind = "enum"
            elif numeric_values:
                kind = "range"
            elif distinct and len(distinct) <= self.rules.enum_max_distinct:
                kind = "enum"
            elif unit or symbol:
                kind = "range" if not values else "text"
            else:
                kind = "text"

            options: list[FilterOption] = []
            if kind == "enum":
                counts: dict[str, int] = defaultdict(int)
                for part in parts:
                    seen_values: set[str] = set()
                    for param in part.parameters:
                        if param.name != name or not param.display:
                            continue
                        if param.display not in seen_values:
                            counts[param.display] += 1
                            seen_values.add(param.display)
                options = [
                    FilterOption(value=value, label=value, count=count)
                    for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
                ]

            specs.append(
                FilterSpec(
                    name=name,
                    symbol=symbol,
                    unit=unit,
                    type=kind,  # type: ignore[arg-type]
                    options=options,
                    min=min(numeric_values) if numeric_values else None,
                    max=max(numeric_values) if numeric_values else None,
                )
            )
        return FiltersResponse(category_id=category_id, parameters=specs)
