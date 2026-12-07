"""Bounded, process-local cache for expensive statistics aggregations.

The statistics endpoints are read-only and can safely share a short-lived
snapshot.  ``get_or_compute`` implements single-flight semantics: concurrent
requests for the same key await one calculation, while a semaphore bounds the
number of different aggregations running at once.  This module deliberately
does not retain answer payloads in logs; only cache keys and aggregate counts
are emitted by callers.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import logging
import threading
import time
from typing import Any, Callable, Hashable

from fastapi import HTTPException, status

from app.core.config import settings


logger = logging.getLogger(__name__)


@dataclass
class _Entry:
    event: threading.Event
    computing: bool = True
    value: Any = None
    error: Exception | None = None
    expires_at: float = 0.0
    invalidated: bool = False


class StatisticsCache:
    """Thread-safe TTL/LRU cache with bounded single-flight computations."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        max_entries: int,
        max_concurrent: int,
        wait_timeout_seconds: float,
        enqueue_timeout_seconds: float,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.wait_timeout_seconds = wait_timeout_seconds
        self.enqueue_timeout_seconds = enqueue_timeout_seconds
        self._entries: OrderedDict[Hashable, _Entry] = OrderedDict()
        self._lock = threading.RLock()
        self._semaphore = threading.BoundedSemaphore(max_concurrent)

    def get_or_compute(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        """Return a cached value, or compute it exactly once for ``key``.

        Followers wait at most ``wait_timeout_seconds``.  A leader that cannot
        acquire the bounded worker slot within ``enqueue_timeout_seconds`` is
        rejected with a retryable 429 response.
        """

        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and not entry.computing and entry.expires_at > now:
                self._entries.move_to_end(key)
                logger.info("statistics cache hit key=%s", key)
                return entry.value
            if entry is not None and entry.computing:
                event = entry.event
                logger.info("statistics cache single-flight wait key=%s", key)
                leader = False
            else:
                entry = _Entry(event=threading.Event())
                self._entries[key] = entry
                self._entries.move_to_end(key)
                self._trim_locked()
                event = entry.event
                logger.info("statistics cache miss key=%s", key)
                leader = True

        if not leader:
            if not event.wait(self.wait_timeout_seconds):
                logger.warning("statistics cache wait timeout key=%s", key)
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail={
                        "code": "STATISTICS_SINGLE_FLIGHT_TIMEOUT",
                        "message": "统计计算仍在进行，请稍后重试",
                    },
                )
            with self._lock:
                if entry.error is not None:
                    raise entry.error
                logger.info("statistics cache follower served key=%s", key)
                return entry.value

        if not self._semaphore.acquire(timeout=self.enqueue_timeout_seconds):
            with self._lock:
                # Wake followers and remove the failed leader entry.  A later
                # request may immediately become the next leader.
                entry.computing = False
                entry.error = HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={
                        "code": "STATISTICS_BUSY",
                        "message": "统计任务繁忙，请稍后重试",
                    },
                    headers={"Retry-After": "1"},
                )
                if self._entries.get(key) is entry:
                    self._entries.pop(key, None)
                entry.event.set()
            logger.warning("statistics cache concurrency rejected key=%s", key)
            raise entry.error

        try:
            value = compute()
        except Exception as exc:
            with self._lock:
                entry.computing = False
                entry.error = exc
                if self._entries.get(key) is entry:
                    self._entries.pop(key, None)
                entry.event.set()
            raise
        finally:
            self._semaphore.release()

        with self._lock:
            entry.value = value
            entry.expires_at = time.monotonic() + self.ttl_seconds
            entry.computing = False
            if self._entries.get(key) is entry and not entry.invalidated:
                self._entries.move_to_end(key)
            elif self._entries.get(key) is entry:
                self._entries.pop(key, None)
            entry.event.set()
        return value

    def invalidate(self, prefix: str | tuple | None = None) -> int:
        """Invalidate all entries, or entries whose key starts with prefix.

        ``prefix`` 可以是字符串（匹配 key 第一项的前缀）或 tuple（匹配 key 的前
        ``len(prefix)`` 项），后者用于「只失效某个用户」这类精确范围。
        """

        with self._lock:
            def matches(key: Hashable) -> bool:
                if prefix is None:
                    return True
                if isinstance(prefix, tuple):
                    return isinstance(key, tuple) and key[: len(prefix)] == prefix
                if isinstance(key, tuple) and key:
                    return str(key[0]).startswith(prefix)
                return str(key).startswith(prefix)

            return self._drop_locked(matches)

    def invalidate_except(self, keep: Callable[[Hashable], bool]) -> int:
        """Invalidate every entry for which ``keep`` returns False."""

        with self._lock:
            return self._drop_locked(lambda key: not keep(key))

    def _drop_locked(self, matches: Callable[[Hashable], bool]) -> int:
        keys = [key for key in self._entries if matches(key)]
        count = 0
        for key in keys:
            entry = self._entries.get(key)
            if entry is None:
                continue
            if entry.computing:
                # Let the leader finish and wake followers, but prevent
                # the now-stale result from being retained in the cache.
                entry.invalidated = True
            else:
                self._entries.pop(key, None)
            count += 1
        if count:
            logger.info("statistics cache invalidated count=%d", count)
        return count

    def clear(self) -> None:
        # 保留：兼容旧调用方（invalidate_statistics_cache 已改走 invalidate 细粒度）。
        self.invalidate()

    def _trim_locked(self) -> None:
        while len(self._entries) > self.max_entries:
            key, entry = next(iter(self._entries.items()))
            # Never evict an in-flight entry; move it to the end and inspect
            # the next oldest item instead.
            if entry.computing:
                self._entries.move_to_end(key)
                if all(item.computing for item in self._entries.values()):
                    return
                continue
            self._entries.pop(key, None)


statistics_cache = StatisticsCache(
    ttl_seconds=settings.STATISTICS_CACHE_TTL_SECONDS,
    max_entries=settings.STATISTICS_CACHE_MAX_ENTRIES,
    max_concurrent=settings.STATISTICS_CACHE_MAX_CONCURRENT,
    wait_timeout_seconds=settings.STATISTICS_CACHE_WAIT_TIMEOUT_SECONDS,
    enqueue_timeout_seconds=settings.STATISTICS_CACHE_ENQUEUE_TIMEOUT_SECONDS,
)


def invalidate_statistics_cache(user_id: int | None = None) -> None:
    """Invalidate statistics snapshots after a successful write.

    给定 ``user_id`` 时保留**其他用户**的个人看板缓存（用户 A 答题不应清空用户 B 的
    看板），其余（排行榜 / 管理员看板 / 题库统计等全局聚合）仍然全清。不传则全清
    （改题、题库、错题等影响面不确定的写路径保持原有行为）。
    """

    if user_id is None:
        statistics_cache.invalidate()
        return
    statistics_cache.invalidate_except(
        lambda key: isinstance(key, tuple)
        and len(key) == 2
        and key[0] == "users/dashboard"
        and key[1] != user_id
    )
