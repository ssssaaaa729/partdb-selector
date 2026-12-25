from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")


async def map_bounded(items: Sequence[T], limit: int, action: Callable[[T], Awaitable[R]]) -> list[R]:
    """Overlap independent work, preserving result order and draining workers on failure."""
    queue = iter(enumerate(items))
    results: dict[int, R] = {}

    async def worker() -> None:
        for index, item in queue:
            results[index] = await action(item)

    tasks = [asyncio.create_task(worker()) for _ in range(min(len(items), limit))]
    try:
        await asyncio.gather(*tasks)
    finally:
        pending = [task for task in tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    return [results[index] for index in range(len(items))]
