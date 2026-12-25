from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CategoryRef(BaseModel):
    id: int
    name: str
    full_path: str


class FootprintRef(BaseModel):
    id: int
    name: str
    full_path: str
    parent_id: int | None = None


class CategoryNode(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    full_path: str
    part_count: int = 0
    children: list["CategoryNode"] = Field(default_factory=list)


CategoryNode.model_rebuild()


class ParameterView(BaseModel):
    id: int | None = None
    name: str
    symbol: str | None = None
    unit: str | None = None
    value_text: str | None = None
    value_typ: float | None = None
    value_min: float | None = None
    value_max: float | None = None
    group: str | None = None
    display: str = ""


class DatasheetLink(BaseModel):
    label: str
    url: str


class LocationStock(BaseModel):
    record_id: int | None = None
    part_id: int
    location_id: int | None = None
    location: str
    amount: float | None = None
    origin: Literal["lots", "note"] = "note"
    stock_state: Literal["known", "unknown", "missing", "invalid"] = "unknown"
    instock_unknown: bool = False
    quantity_unit: Literal["piece", "unsupported", "unverified"] = "unverified"


class PartSummary(BaseModel):
    id: int
    name: str
    mpn: str = ""
    description: str = ""
    manufacturer: str | None = None
    category: CategoryRef | None = None
    footprint: FootprintRef | None = None
    stock: float | None = None
    stock_source: Literal["lots", "partdb_total", "unknown"] = "unknown"
    stock_state: Literal["known", "unknown", "mixed", "unavailable"] = "unavailable"
    has_unknown_stock: bool = False
    locations: list[LocationStock] = Field(default_factory=list)
    core_parameters: list[ParameterView] = Field(default_factory=list)
    datasheet_links: list[DatasheetLink] = Field(default_factory=list)
    partdb_url: str | None = None
    updated_at: str | None = None


class PartStock(BaseModel):
    """One atomic stock observation, independent of the catalog cache."""

    id: int
    stock: float | None = None
    stock_source: Literal["lots", "partdb_total", "unknown"] = "unknown"
    stock_state: Literal["known", "unknown", "mixed", "unavailable"] = "unavailable"
    has_unknown_stock: bool = False
    locations: list[LocationStock] = Field(default_factory=list)
    stock_by_location: list[LocationStock] = Field(default_factory=list)
    location_notes: list[str] = Field(default_factory=list)
    stock_source_loaded_at: str | None = None
    stock_stale: bool = True
    stock_revision: str = "0"
    stock_error: str | None = None
    stock_write_enabled: bool = False
    stock_write_reason: str | None = "安全写入能力尚未验证，暂不开放数量提交"
    pending_record_ids: list[int] = Field(default_factory=list)


class PartDetail(PartSummary, PartStock):
    parameters: list[ParameterView] = Field(default_factory=list)
    stock_by_location: list[LocationStock] = Field(default_factory=list)
    location_notes: list[str] = Field(default_factory=list)
    manufacturer_url: str | None = None


class FilterCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    values: list[str] | None = Field(default=None, max_length=50)
    min: float | None = None
    max: float | None = None
    text: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _validate(self) -> "FilterCriterion":
        has_values = bool(self.values)
        has_range = self.min is not None or self.max is not None
        has_text = bool(self.text and self.text.strip())
        if not (has_values or has_range or has_text):
            raise ValueError("筛选条件至少需要 values、min/max 或 text 之一")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min 不能大于 max")
        return self


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=120)
    category_id: int | None = None
    footprint_id: int | None = None
    in_stock_only: bool = False
    filters: list[FilterCriterion] = Field(default_factory=list, max_length=30)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=12, ge=1, le=100)
    sort: Literal["name", "stock_desc", "stock_asc", "updated_desc"] = "name"


class SearchResponse(BaseModel):
    items: list[PartSummary] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 12
    stale: bool = False
    source_loaded_at: str | None = None
    warnings: list[str] = Field(default_factory=list)
    stock_refresh_needed: bool = False
    stock_revision: str = "0"


class FilterOption(BaseModel):
    value: str
    label: str
    count: int = 0


class FilterSpec(BaseModel):
    name: str
    symbol: str | None = None
    unit: str | None = None
    type: Literal["range", "enum", "text"] = "text"
    options: list[FilterOption] = Field(default_factory=list)
    min: float | None = None
    max: float | None = None


class FiltersResponse(BaseModel):
    category_id: int | None = None
    parameters: list[FilterSpec] = Field(default_factory=list)


class CategoryCounts(BaseModel):
    parts: int = 0
    categories: int = 0
    footprints: int = 0


class MetaResponse(BaseModel):
    site_title: str
    demo_mode: bool
    partdb_version: str | None = None
    source_loaded_at: str | None = None
    stale: bool = False
    refreshing: bool = False
    available: bool = True
    counts: CategoryCounts = Field(default_factory=CategoryCounts)
    partdb_public_url: str
    compare_limit: int = 4


MAX_SAFE_INTEGER = 9_007_199_254_740_991


class StockMovementCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,80}$")
    record_id: int = Field(strict=True, gt=0, le=MAX_SAFE_INTEGER)
    direction: Literal["take", "return"]
    quantity: int = Field(strict=True, gt=0, le=MAX_SAFE_INTEGER)


class StockMovementResult(BaseModel):
    operation_id: str
    part_id: int
    record_id: int
    direction: Literal["take", "return"]
    quantity: int
    status: Literal["succeeded", "rejected", "pending"]
    code: str
    message: str
    created_at: str
    updated_at: str
    location: str | None = None
    before_amount: int | None = None
    after_amount: int | None = None
    # A live target read for business rejection, not a reconstructed part total.
    confirmed_amount: int | None = Field(default=None, strict=True, ge=0, le=MAX_SAFE_INTEGER)
    target_observed_at: str | None = None
    stock: PartStock | None = None
