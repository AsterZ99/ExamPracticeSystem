"""Read-only concurrency check for the statistics single-flight guard.

Example::

    python scripts/stress-statistics.py --base-url http://127.0.0.1:18000/api/v1 \
      --username admin --password "$ADMIN_PASSWORD" --path /analysis/dashboard

For shells that rewrite embedded JSON quotes, pass a UTF-8 file with
``--business-body-file`` instead of ``--business-body``.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request_json(
    url: str,
    *,
    token: str | None = None,
    body: object | None = None,
    method: str | None = None,
) -> tuple[int, float]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=data, headers=headers, method=method or ("POST" if data else "GET"))
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=15) as response:
            response.read()
            return response.status, time.perf_counter() - started
    except HTTPError as exc:
        exc.read()
        return exc.code, time.perf_counter() - started


def percentile(samples: list[float], percentile_rank: int) -> float:
    """Return a bounded percentile for a non-empty latency sample set."""
    if not samples:
        raise ValueError("latency samples must not be empty")
    if len(samples) == 1:
        return samples[0]
    # ``inclusive`` keeps the estimate stable for small canary batches while
    # avoiding an index calculation that would under-report the tail.
    return statistics.quantiles(samples, n=100, method="inclusive")[percentile_rank - 1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--path", default="/analysis/dashboard?bank_id=1")
    parser.add_argument("--concurrency", type=int, default=30)
    parser.add_argument(
        "--max-p95-seconds",
        type=float,
        default=None,
        help="Fail when the statistics request P95 exceeds this threshold.",
    )
    parser.add_argument(
        "--business-path",
        default=None,
        help="Optional authenticated business endpoint to probe concurrently with statistics.",
    )
    parser.add_argument(
        "--business-method",
        default="GET",
        choices=("GET", "POST", "PUT", "PATCH", "DELETE"),
    )
    parser.add_argument(
        "--business-body",
        default=None,
        help="JSON request body for --business-path (for example a draft/save payload).",
    )
    parser.add_argument(
        "--business-body-file",
        default=None,
        help="Read the JSON request body for --business-path from a UTF-8 file.",
    )
    parser.add_argument("--business-concurrency", type=int, default=1)
    parser.add_argument("--business-rounds", type=int, default=5)
    parser.add_argument(
        "--business-max-p95-seconds",
        type=float,
        default=0.5,
        help="Fail when the business probe P95 exceeds this threshold (default: 0.5s).",
    )
    args = parser.parse_args()

    if args.business_body is not None and args.business_body_file is not None:
        parser.error("--business-body and --business-body-file are mutually exclusive")

    if args.concurrency < 1 or args.business_concurrency < 1 or args.business_rounds < 1:
        parser.error("concurrency and rounds must be positive")
    if args.max_p95_seconds is not None and args.max_p95_seconds <= 0:
        parser.error("--max-p95-seconds must be positive")
    if args.business_max_p95_seconds is not None and args.business_max_p95_seconds <= 0:
        parser.error("--business-max-p95-seconds must be positive")

    login_url = f"{args.base_url.rstrip('/')}/users/login"
    login_data = {"username": args.username, "password": args.password}
    request = Request(
        login_url,
        data=json.dumps(login_data).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=15) as response:
        token = json.loads(response.read())["access_token"]

    url = f"{args.base_url.rstrip('/')}/{args.path.lstrip('/')}"
    business_body = None
    business_body_source = args.business_body
    if args.business_body_file is not None:
        try:
            from pathlib import Path

            business_body_source = Path(args.business_body_file).read_text(encoding="utf-8")
        except OSError as exc:
            parser.error(f"cannot read --business-body-file: {exc}")
    if business_body_source is not None:
        try:
            business_body = json.loads(business_body_source)
        except json.JSONDecodeError as exc:
            source_name = "--business-body-file" if args.business_body_file is not None else "--business-body"
            parser.error(f"{source_name} must contain valid JSON: {exc}")
    business_url = (
        f"{args.base_url.rstrip('/')}/{args.business_path.lstrip('/')}"
        if args.business_path
        else None
    )

    # Submit statistics and optional business probes to the same executor so
    # the business latency is measured while aggregation workers are busy.
    total_workers = args.concurrency + (
        args.business_concurrency * args.business_rounds if business_url else 0
    )
    with ThreadPoolExecutor(max_workers=total_workers) as pool:
        stat_futures = [pool.submit(request_json, url, token=token) for _ in range(args.concurrency)]
        business_futures = []
        if business_url:
            business_futures = [
                pool.submit(
                    request_json,
                    business_url,
                    token=token,
                    body=business_body,
                    method=args.business_method,
                )
                for _ in range(args.business_concurrency * args.business_rounds)
            ]
        samples = [future.result() for future in stat_futures]
        business_samples = [future.result() for future in business_futures]

    statuses = {status: sum(1 for current, _ in samples if current == status) for status, _ in samples}
    durations = [elapsed for _, elapsed in samples]
    p95 = percentile(durations, 95)
    p99 = percentile(durations, 99)
    result = {
        "url": url,
        "concurrency": args.concurrency,
        "statuses": statuses,
        "p95_seconds": round(p95, 4),
        "p99_seconds": round(p99, 4),
    }
    failed = any(status >= 500 for status, _ in samples)
    if args.max_p95_seconds is not None and p95 > args.max_p95_seconds:
        failed = True
        result["p95_limit_exceeded"] = args.max_p95_seconds

    if business_samples:
        business_statuses = {
            status: sum(1 for current, _ in business_samples if current == status)
            for status, _ in business_samples
        }
        business_durations = [elapsed for _, elapsed in business_samples]
        business_p95 = percentile(business_durations, 95)
        business_p99 = percentile(business_durations, 99)
        result["business"] = {
            "url": business_url,
            "method": args.business_method,
            "concurrency": args.business_concurrency,
            "rounds": args.business_rounds,
            "statuses": business_statuses,
            "p95_seconds": round(business_p95, 4),
            "p99_seconds": round(business_p99, 4),
        }
        if any(status >= 500 for status, _ in business_samples):
            failed = True
        if args.business_max_p95_seconds is not None and business_p95 > args.business_max_p95_seconds:
            failed = True
            result["business"]["p95_limit_exceeded"] = args.business_max_p95_seconds

    print(json.dumps(result, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
