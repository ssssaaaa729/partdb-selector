from __future__ import annotations

import asyncio
from typing import Any

import httpx

from .errors import UpstreamError


class PartDBClient:
    """Strictly read-only HTTP client for the Part-DB JSON-LD API.

    Only GET requests are implemented. Authentication headers never leave this
    process and are not included in raised exception messages.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_seconds: float = 12.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "PartDB-Selector/0.1 (read-only)",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/ld+json",
            "User-Agent": user_agent,
        }
        self._client = httpx.AsyncClient(
            base_url=self.base_url + "/",
            headers=headers,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            follow_redirects=True,
        )
        self._max_retries = max(0, max_retries)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get_json(self, pathname: str, params: dict[str, Any] | None = None) -> Any:
        last_error: UpstreamError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.get(pathname, params=params)
            except httpx.TimeoutException:
                last_error = UpstreamError(
                    "upstream_timeout",
                    "Part-DB 响应超时，请稍后重试",
                    504,
                )
            except httpx.HTTPError:
                last_error = UpstreamError(
                    "upstream_unavailable",
                    "Part-DB 暂时不可用，请稍后重试",
                    503,
                )
            else:
                if response.status_code in (401, 403):
                    raise UpstreamError(
                        "upstream_unauthorized",
                        "查询服务的 Part-DB 只读权限不可用，请联系管理员检查只读令牌",
                        503,
                    )
                if response.status_code == 404:
                    raise UpstreamError("not_found", "Part-DB 中未找到该资源", 404)
                if response.status_code >= 500:
                    last_error = UpstreamError(
                        "upstream_unavailable",
                        "Part-DB 暂时不可用，请稍后重试",
                        503,
                    )
                elif response.status_code >= 400:
                    raise UpstreamError(
                        "upstream_bad_response",
                        f"Part-DB 返回了错误状态 ({response.status_code})",
                        502,
                    )
                else:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise UpstreamError(
                            "upstream_bad_response",
                            "Part-DB 返回的数据无法解析",
                            502,
                        ) from exc

            if attempt < self._max_retries:
                await asyncio.sleep(0.25 * (attempt + 1))

        raise last_error or UpstreamError(
            "upstream_unavailable", "Part-DB 暂时不可用，请稍后重试", 503
        )

    async def get_info(self) -> dict[str, Any]:
        data = await self._get_json("/api/info")
        if not isinstance(data, dict):
            raise UpstreamError("upstream_bad_response", "Part-DB 返回的数据格式不符合预期", 502)
        return data

    async def get_part(self, part_id: int) -> dict[str, Any]:
        data = await self._get_json(f"/api/parts/{int(part_id)}")
        if not isinstance(data, dict):
            raise UpstreamError("upstream_bad_response", "Part-DB 返回的器件数据格式不符合预期", 502)
        return data

    async def get_parameter(self, parameter_id: int) -> dict[str, Any]:
        data = await self._get_json(f"/api/parameters/{int(parameter_id)}")
        if not isinstance(data, dict):
            raise UpstreamError("upstream_bad_response", "Part-DB 返回的数据格式不符合预期", 502)
        return data

    async def get_collection(
        self,
        pathname: str,
        *,
        items_per_page: int = 100,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch all pages of a Hydra collection.

        API Platform pagination knobs are `page` and `itemsPerPage`; the response
        carries `hydra:member` and `hydra:totalItems`.
        """
        result: list[dict[str, Any]] = []
        page = 1
        base_params = dict(params or {})

        while True:
            query = dict(base_params)
            query["page"] = page
            query["itemsPerPage"] = int(items_per_page)
            data = await self._get_json(pathname, query)
            if not isinstance(data, dict):
                raise UpstreamError("upstream_bad_response", "Part-DB 返回的分页数据格式不符合预期", 502)
            members = data.get("hydra:member")
            if members is None:
                raise UpstreamError("upstream_bad_response", "Part-DB 分页响应缺少 hydra:member", 502)
            if not isinstance(members, list):
                raise UpstreamError("upstream_bad_response", "Part-DB 分页响应中的 hydra:member 格式不符合预期", 502)

            result.extend(item for item in members if isinstance(item, dict))
            total = data.get("hydra:totalItems")
            if isinstance(total, int) and len(result) >= total:
                break
            if not members:
                break
            # If the server exposes no total, stop when a short page arrives.
            if total is None and len(members) < items_per_page:
                break
            if page >= 1000:
                raise UpstreamError("upstream_bad_response", "Part-DB 分页数量异常", 502)
            page += 1

        return result
