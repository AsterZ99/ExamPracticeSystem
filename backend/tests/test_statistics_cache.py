import threading
import time
import unittest

from fastapi import HTTPException

from app.services.statistics_cache import StatisticsCache


class StatisticsCacheTests(unittest.TestCase):
    def _cache(self, **overrides) -> StatisticsCache:
        values = {
            "ttl_seconds": 30,
            "max_entries": 32,
            "max_concurrent": 2,
            "wait_timeout_seconds": 2,
            "enqueue_timeout_seconds": 0.2,
        }
        values.update(overrides)
        return StatisticsCache(**values)

    def test_single_flight_computes_same_key_once(self) -> None:
        cache = self._cache()
        calls = 0
        calls_lock = threading.Lock()
        barrier = threading.Barrier(30)

        def compute() -> dict[str, int]:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.05)
            return {"value": 42}

        results: list[dict[str, int]] = []
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                barrier.wait(timeout=2)
                results.append(cache.get_or_compute(("dashboard", 1), compute))
            except BaseException as exc:  # pragma: no cover - assertion below
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(30)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)

        self.assertEqual(errors, [])
        self.assertEqual(calls, 1)
        self.assertEqual(results, [{"value": 42}] * 30)

    def test_different_keys_are_rejected_when_worker_slots_are_busy(self) -> None:
        cache = self._cache(max_concurrent=1, enqueue_timeout_seconds=0.02)
        started = threading.Event()
        release = threading.Event()

        def slow_compute() -> str:
            started.set()
            release.wait(timeout=2)
            return "ok"

        leader = threading.Thread(
            target=lambda: cache.get_or_compute(("slow",), slow_compute)
        )
        leader.start()
        self.assertTrue(started.wait(timeout=1))

        with self.assertRaises(HTTPException) as caught:
            cache.get_or_compute(("other",), lambda: "nope")
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(caught.exception.headers.get("Retry-After"), "1")

        release.set()
        leader.join(timeout=2)

    def test_invalidate_forces_recomputation(self) -> None:
        cache = self._cache()
        calls = 0

        def compute() -> int:
            nonlocal calls
            calls += 1
            return calls

        self.assertEqual(cache.get_or_compute(("x",), compute), 1)
        self.assertEqual(cache.get_or_compute(("x",), compute), 1)
        cache.clear()
        self.assertEqual(cache.get_or_compute(("x",), compute), 2)

    def test_invalidate_during_compute_does_not_break_leader(self) -> None:
        cache = self._cache()
        started = threading.Event()
        release = threading.Event()

        def compute() -> str:
            started.set()
            release.wait(timeout=2)
            return "stale"

        result: list[str] = []
        leader = threading.Thread(
            target=lambda: result.append(cache.get_or_compute(("running",), compute))
        )
        leader.start()
        self.assertTrue(started.wait(timeout=1))
        cache.clear()
        release.set()
        leader.join(timeout=2)
        self.assertEqual(result, ["stale"])

        self.assertEqual(cache.get_or_compute(("running",), lambda: "fresh"), "fresh")

    def test_follower_timeout_uses_structured_504_error(self) -> None:
        cache = self._cache(wait_timeout_seconds=0.02)
        started = threading.Event()
        release = threading.Event()

        def slow_compute() -> str:
            started.set()
            release.wait(timeout=2)
            return "ok"

        leader = threading.Thread(
            target=lambda: cache.get_or_compute(("timeout",), slow_compute)
        )
        leader.start()
        self.assertTrue(started.wait(timeout=1))
        with self.assertRaises(HTTPException) as caught:
            cache.get_or_compute(("timeout",), slow_compute)
        self.assertEqual(caught.exception.status_code, 504)
        self.assertEqual(caught.exception.detail["code"], "STATISTICS_SINGLE_FLIGHT_TIMEOUT")
        release.set()
        leader.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
