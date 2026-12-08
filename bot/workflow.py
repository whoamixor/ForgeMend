"""Idempotent workflows: per-user lock plus a SHA-256 keyed result cache."""
import asyncio
import hashlib
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

LOCKED = "WORKFLOW_LOCKED"


@dataclass
class WorkflowResult:
    value: Any
    cached: bool = False


def request_hash(request: str) -> str:
    return hashlib.sha256(request.strip().encode("utf-8")).hexdigest()


class WorkflowManager:
    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._cache: dict[int, dict[str, Any]] = {}

    def _lock(self, user_id: int) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    def is_running(self, user_id: int) -> bool:
        return self._lock(user_id).locked()

    def cached(self, user_id: int, request: str) -> bool:
        return request_hash(request) in self._cache.get(user_id, {})

    def reset(self, user_id: int) -> None:
        """Explicit user action only (New request)."""
        self._cache.pop(user_id, None)

    async def run(self, user_id: int, request: str, handler: Callable[[], Awaitable[Any]],
                  force: bool = False) -> WorkflowResult:
        key = request_hash(request)
        lock = self._lock(user_id)
        if lock.locked():
            raise RuntimeError(LOCKED)
        if not force and key in self._cache.get(user_id, {}):
            return WorkflowResult(self._cache[user_id][key], cached=True)
        async with lock:
            value = await handler()
            self._cache.setdefault(user_id, {})[key] = value
            return WorkflowResult(value, cached=False)


workflows = WorkflowManager()
