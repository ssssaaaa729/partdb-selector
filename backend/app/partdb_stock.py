from __future__ import annotations

from typing import Literal
from urllib.parse import quote

import httpx

from .errors import UpstreamError
from .models import StockMovementCommand
from .movements import StockTarget, StockWriteReceipt, VerifiedStockCapabilities

RequestKind = Literal["target", "execute", "lookup"]
_DEFINITIVE_REJECTION_STATUSES = {400, 401, 403, 404, 409, 422}


class PartDBStockWriter:
    """HTTP adapter for the locally extended, atomic Part-DB stock endpoints.

    The adapter validates wire shapes and never retries a stock-changing POST.
    Any timeout or transport failure is ambiguous; recovery must use ``lookup``
    with the same operation_id and must never replay ``execute``.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        evidence_reference: str,
        timeout_seconds: float = 12.0,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "PartDB-Selector/0.1 (stock-writer)",
    ) -> None:
        token = token.strip()
        evidence_reference = evidence_reference.strip()
        if not token:
            raise ValueError("stock writer token is required")
        if not evidence_reference:
            raise ValueError("stock writer evidence reference is required")
        self.base_url = base_url.rstrip("/")
        self.capabilities = VerifiedStockCapabilities(
            evidence_reference=evidence_reference,
            atomic_owner_unit_mode_and_balance=True,
            concurrent_external_writes=True,
            durable_operation_identity=True,
            authoritative_operation_lookup=True,
            least_privilege=True,
        )
        self._client = httpx.AsyncClient(
            base_url=self.base_url + "/",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": user_agent,
            },
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def read_target(self, record_id: int) -> StockTarget:
        response = await self._request("GET", f"/api/selector-stock-targets/{int(record_id)}", "target")
        self._raise_for_status(response, "target")
        payload = self._decode_json(response)
        try:
            target = StockTarget.model_validate(payload)
        except Exception:
            raise self._bad_response("Part-DB 返回的库存目标格式不符合预期") from None
        if target.record_id != int(record_id):
            raise self._bad_response("Part-DB 返回了不匹配的库存目标")
        return target

    async def execute(
        self,
        part_id: int,
        command: StockMovementCommand,
        expected: StockTarget,
    ) -> StockWriteReceipt:
        payload = {
            "operation_id": command.operation_id,
            "part_id": int(part_id),
            "record_id": command.record_id,
            "direction": command.direction,
            "quantity": command.quantity,
            "expected": expected.model_dump(mode="json"),
        }
        # POST is intentionally performed exactly once. Do not loop or retry here.
        response = await self._request("POST", "/api/selector-stock-operations", "execute", json=payload)
        if response.status_code in _DEFINITIVE_REJECTION_STATUSES:
            return self._definitive_rejection(response.status_code, int(part_id), command)
        self._raise_for_status(response, "execute")
        receipt = self._decode_receipt(response)
        if not self._receipt_matches_command(receipt, int(part_id), command):
            raise self._bad_response("Part-DB 返回的库存回执与本次命令不匹配")
        return receipt

    async def lookup(self, operation_id: str) -> StockWriteReceipt:
        safe_id = quote(operation_id, safe="")
        response = await self._request("GET", f"/api/selector-stock-operations/{safe_id}", "lookup")
        self._raise_for_status(response, "lookup")
        receipt = self._decode_receipt(response)
        if receipt.operation_id != operation_id:
            raise self._bad_response("Part-DB 返回了不匹配的操作回执")
        return receipt

    async def _request(self, method: str, url: str, kind: RequestKind, **kwargs) -> httpx.Response:
        try:
            return await self._client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            message = (
                "Part-DB 写请求响应超时，结果待确认"
                if kind == "execute"
                else "Part-DB 响应超时，请稍后重试"
            )
            raise UpstreamError("upstream_timeout", message, 504) from None
        except httpx.HTTPError:
            message = (
                "Part-DB 写请求未获得响应，结果待确认"
                if kind == "execute"
                else "Part-DB 暂时不可用，请稍后重试"
            )
            raise UpstreamError("upstream_unavailable", message, 503) from None

    def _definitive_rejection(self, status: int, part_id: int, command: StockMovementCommand) -> StockWriteReceipt:
        code = "operation_conflict" if status == 409 else "upstream_denied"
        return StockWriteReceipt(
            operation_id=command.operation_id,
            part_id=part_id,
            record_id=command.record_id,
            direction=command.direction,
            quantity=command.quantity,
            status="rejected",
            code=code,
            evidence_reference=f"http-rejected:{status}:{command.operation_id}",
        )

    def _raise_for_status(self, response: httpx.Response, kind: RequestKind) -> None:
        status = response.status_code
        if status in (401, 403):
            raise UpstreamError(
                "upstream_unauthorized",
                "库存写入服务的 Part-DB 凭据或权限不可用，请联系管理员检查",
                503,
            )
        if status == 404:
            code = "target_not_found" if kind == "target" else "operation_not_found"
            raise UpstreamError(code, "Part-DB 中未找到该库存操作或目标", 404)
        if status == 409:
            raise UpstreamError("operation_conflict", "同一操作标识不能用于不同库存命令", 409)
        if status >= 500:
            message = (
                "Part-DB 写请求未获得确定响应，结果待确认"
                if kind == "execute"
                else "Part-DB 暂时不可用，请稍后重试"
            )
            raise UpstreamError("upstream_unavailable", message, 503)
        if status >= 400:
            raise self._bad_response("Part-DB 拒绝了库存请求")

    def _decode_json(self, response: httpx.Response):
        try:
            return response.json()
        except ValueError:
            raise self._bad_response("Part-DB 返回的数据无法解析") from None

    def _decode_receipt(self, response: httpx.Response) -> StockWriteReceipt:
        payload = self._decode_json(response)
        try:
            return StockWriteReceipt.model_validate(payload)
        except Exception:
            raise self._bad_response("Part-DB 返回的库存回执格式不符合预期") from None

    @staticmethod
    def _receipt_matches_command(receipt: StockWriteReceipt, part_id: int, command: StockMovementCommand) -> bool:
        return (
            receipt.operation_id == command.operation_id
            and receipt.part_id == part_id
            and receipt.record_id == command.record_id
            and receipt.direction == command.direction
            and receipt.quantity == command.quantity
        )

    @staticmethod
    def _bad_response(message: str) -> UpstreamError:
        return UpstreamError("upstream_bad_response", message, 502)
