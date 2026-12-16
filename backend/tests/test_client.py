import asyncio
import json

import httpx
import pytest

from app.errors import UpstreamError
from app.partdb import PartDBClient


def test_get_collection_follows_hydra_pagination():
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        page = int(request.url.params.get("page", "1"))
        if page == 1:
            members = [{"id": 1}, {"id": 2}]
        else:
            members = [{"id": 3}]
        return httpx.Response(
            200,
            json={"hydra:member": members, "hydra:totalItems": 3},
        )

    async def run() -> list[dict]:
        client = PartDBClient(
            "https://partdb.example",
            "test-token",
            transport=httpx.MockTransport(handler),
            max_retries=0,
        )
        try:
            return await client.get_collection("/api/parts", items_per_page=2)
        finally:
            await client.aclose()

    items = asyncio.run(run())
    assert [item["id"] for item in items] == [1, 2, 3]
    assert seen[0]["itemsPerPage"] == "2"
    assert seen[0]["page"] == "1"
    assert seen[1]["page"] == "2"


def test_get_collection_maps_403_to_safe_upstream_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "secret upstream detail"})

    async def run() -> None:
        client = PartDBClient(
            "https://partdb.example",
            "test-token",
            transport=httpx.MockTransport(handler),
            max_retries=0,
        )
        try:
            await client.get_collection("/api/parts")
        finally:
            await client.aclose()

    with pytest.raises(UpstreamError) as exc:
        asyncio.run(run())
    assert exc.value.code == "upstream_unauthorized"
    assert "secret upstream detail" not in exc.value.message


def test_client_sends_read_only_get_with_bearer_header():
    seen_methods: list[str] = []
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        seen_auth.append(request.headers.get("authorization", ""))
        return httpx.Response(200, json={"version": "2.21.2"})

    async def run() -> dict:
        client = PartDBClient(
            "https://partdb.example",
            "read-only-token",
            transport=httpx.MockTransport(handler),
            max_retries=0,
        )
        try:
            return await client.get_info()
        finally:
            await client.aclose()

    payload = asyncio.run(run())
    assert payload["version"] == "2.21.2"
    assert seen_methods == ["GET"]
    assert seen_auth == ["Bearer read-only-token"]
