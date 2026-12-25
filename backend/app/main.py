from __future__ import annotations

import base64
import binascii
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Path as ApiPath, Query, Request
from fastapi.responses import JSONResponse

from .config import Settings
from .errors import ResourceNotFound, UpstreamError
from .models import (
    CategoryNode,
    FiltersResponse,
    FootprintRef,
    MetaResponse,
    PartDetail,
    PartStock,
    SearchRequest,
    SearchResponse,
    StockMovementCommand,
    StockMovementResult,
)
from .movements import SafeStockWriter, StockMovementService, normalized_origin
from .partdb import PartDBClient
from .service import CatalogService


def _unauthorized_response() -> JSONResponse:
    response = JSONResponse(
        status_code=401,
        content={"detail": {"code": "unauthorized", "message": "请输入实验室分配的访问账号和口令"}},
    )
    response.headers["WWW-Authenticate"] = 'Basic realm="PartDB Selector", charset="UTF-8"'
    return response


def _credentials_valid(header: str, expected_user: str, expected_password: str) -> bool:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        return False
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    username, separator, password = decoded.partition(":")
    if not separator:
        return False
    username_ok = secrets.compare_digest(username, expected_user)
    password_ok = secrets.compare_digest(password, expected_password)
    return username_ok and password_ok


def create_app(settings: Settings | None = None, *, stock_writer: SafeStockWriter | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logger = logging.getLogger("partdb_selector")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.validate_runtime()
        client = None
        if not settings.demo_mode:
            client = PartDBClient(
                settings.partdb_base_url,
                settings.read_token() or "",
                timeout_seconds=settings.request_timeout_seconds,
                max_retries=settings.request_retries,
            )
        service = CatalogService(settings, client)
        app.state.service = service
        # The HTTP adapter is installed only by explicit server composition:
        # create_app(settings, stock_writer=verified_writer). No env flag constructs it.
        app.state.stock_movements = StockMovementService(settings, service, stock_writer)
        service.start()
        logger.info(
            "PartDB Selector ready (demo=%s, auth_mode=%s, docs=%s)",
            settings.demo_mode,
            settings.auth_mode,
            settings.enable_docs,
        )
        try:
            yield
        finally:
            await service.aclose()

    app = FastAPI(
        title=settings.site_name,
        description="实验室元器件只读查询与参数化选型",
        version="0.1.0",
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings

    @app.middleware("http")
    async def access_guard(request: Request, call_next):
        if request.url.path == "/api/healthz":
            return await call_next(request)
        if settings.auth_mode == "proxy":
            return await call_next(request)
        assert settings.basic_auth_user is not None
        assert settings.basic_auth_password is not None
        authorization = request.headers.get("authorization", "")
        if not _credentials_valid(
            authorization,
            settings.basic_auth_user,
            settings.basic_auth_password.get_secret_value(),
        ):
            return _unauthorized_response()
        return await call_next(request)

    @app.exception_handler(UpstreamError)
    async def upstream_exception_handler(_request: Request, exc: UpstreamError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(ResourceNotFound)
    async def not_found_handler(_request: Request, exc: ResourceNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": {"code": "not_found", "message": exc.message}},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "internal_error", "message": "服务内部错误，请稍后重试"}},
        )

    @app.get("/api/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/meta", response_model=MetaResponse)
    async def get_meta(request: Request) -> MetaResponse:
        return await request.app.state.service.meta()

    @app.get("/api/categories", response_model=list[CategoryNode])
    async def get_categories(request: Request) -> list[CategoryNode]:
        return await request.app.state.service.categories()

    @app.get("/api/footprints", response_model=list[FootprintRef])
    async def get_footprints(request: Request) -> list[FootprintRef]:
        return await request.app.state.service.footprints()

    @app.get("/api/filters", response_model=FiltersResponse)
    async def get_filters(
        request: Request,
        category_id: int = Query(..., ge=1),
    ) -> FiltersResponse:
        return await request.app.state.service.filters(category_id)

    @app.post("/api/parts/search", response_model=SearchResponse)
    async def search_parts(
        request: Request, payload: SearchRequest, stock: Literal["live", "preview", "refresh"] = "live",
    ) -> SearchResponse:
        return await request.app.state.service.search(payload, stock=stock)

    @app.get("/api/parts/{part_id}/stock", response_model=PartStock)
    async def get_part_stock(request: Request, part_id: int) -> PartStock:
        stock = await request.app.state.service.part_stock(part_id)
        return await request.app.state.stock_movements.decorate(stock)

    @app.get("/api/parts/{part_id}", response_model=PartDetail)
    async def get_part(request: Request, part_id: int) -> PartDetail:
        detail = await request.app.state.service.part_detail(part_id)
        return await request.app.state.stock_movements.decorate(detail)

    @app.get("/api/parts/{part_id}/stock-operations", response_model=list[StockMovementResult])
    async def pending_stock_operations(
        request: Request, part_id: int = ApiPath(ge=1, le=9_007_199_254_740_991),
    ):
        # Discovery is site-scoped (no personal accounts), never a write or lookup.
        results = request.app.state.stock_movements.pending_operations(part_id)
        return JSONResponse(content=[item.model_dump(mode="json") for item in results],
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/stock-history")
    async def stock_history(
        request: Request,
        limit: int = Query(default=200, ge=1, le=200),
    ):
        results = request.app.state.stock_movements.history(limit)
        payload = []
        for result in results:
            item = result.model_dump(mode="json")
            item["part_name"] = request.app.state.service.part_name(result.part_id)
            payload.append(item)
        return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/stock-operations/{operation_id}", response_model=StockMovementResult)
    async def get_stock_operation(
        request: Request, operation_id: str = ApiPath(pattern=r"^[A-Za-z0-9_-]{16,80}$"),
    ):
        result = await request.app.state.stock_movements.reconcile(operation_id)
        return JSONResponse(content=result.model_dump(mode="json"),
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/parts/{part_id}/stock-movements", response_model=StockMovementResult)
    async def submit_stock_movement(request: Request, part_id: int, payload: StockMovementCommand):
        # Basic auth is ambient in browsers; require an exact explicit origin plus
        # a non-simple command header. Never trust arbitrary forwarded host/proto.
        expected = normalized_origin(settings.stock_public_origin or str(request.base_url))
        supplied = normalized_origin(request.headers.get("origin", ""))
        if (not expected or not supplied or supplied != expected
                or request.headers.get("x-selector-stock-command") != "1"
                or request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}):
            raise UpstreamError("stock_origin_denied", "数量提交必须来自本站确认页面", 403)
        if part_id < 1 or part_id > 9_007_199_254_740_991:
            raise UpstreamError("invalid_part_id", "器件编号无效", 422)
        result = await request.app.state.stock_movements.submit(part_id, payload)
        return JSONResponse(status_code=202 if result.status == "pending" else 200,
                            content=result.model_dump(mode="json"))

    return app


app = create_app()
