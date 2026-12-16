import threading
import time
import unittest
from unittest.mock import patch

from app.api.v1 import rankings
from app.services.statistics_cache import StatisticsCache


class RankingsCacheContractTests(unittest.TestCase):
    def test_legacy_and_summary_endpoints_share_single_flight(self) -> None:
        cache = StatisticsCache(
            ttl_seconds=30,
            max_entries=16,
            max_concurrent=2,
            wait_timeout_seconds=2,
            enqueue_timeout_seconds=0.2,
        )
        calls = 0
        calls_lock = threading.Lock()

        def compute(_db: object, _bank_id: int | None = None) -> dict[str, list[dict[str, object]]]:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.05)
            return {
                "total_score": [{"rank": 1, "username": "u", "value": 100}],
                "avg_score": [],
                "accuracy": [],
                "attempts": [],
                "supplements": [],
                "activity": [],
            }

        errors: list[BaseException] = []
        results: list[object] = []
        barrier = threading.Barrier(30)

        def worker(index: int) -> None:
            try:
                barrier.wait(timeout=2)
                if index % 2:
                    results.append(rankings.rankings_summary(bank_id=1, db=object(), _user_id=1))
                else:
                    results.append(rankings.global_rankings(type="total_score", bank_id=1, db=object(), _user_id=1))
            except BaseException as exc:  # pragma: no cover - assertion below
                errors.append(exc)

        original_cache = rankings.statistics_cache
        rankings.statistics_cache = cache
        try:
            # The endpoint selects the facts implementation when the
            # read-enabled canary is active.  Patch both implementations so
            # this cache contract remains independent of database access in
            # either CI matrix lane.
            with patch.object(rankings, "_build_rankings", side_effect=compute), patch.object(
                rankings, "_build_rankings_from_facts_v2", side_effect=compute
            ), patch.object(rankings, "answer_facts_ready", return_value=True):
                threads = [threading.Thread(target=worker, args=(index,)) for index in range(30)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=3)
        finally:
            rankings.statistics_cache = original_cache

        self.assertEqual(errors, [])
        self.assertEqual(calls, 1)
        self.assertEqual(len(results), 30)
        self.assertTrue(all(isinstance(result, (dict, list)) for result in results))


if __name__ == "__main__":
    unittest.main()
