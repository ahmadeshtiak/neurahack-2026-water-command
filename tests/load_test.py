import argparse
import asyncio
import math
import time

import httpx


def percentile(samples: list[float], percentile_value: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = max(0, math.ceil(percentile_value * len(ordered)) - 1)
    return ordered[index]


async def run_load_test(
    url: str, workers: int, duration: float, timeout: float
) -> dict[str, float | int | str]:
    latencies: list[float] = []
    errors = 0
    start = time.perf_counter()
    deadline = start + duration
    limits = httpx.Limits(
        max_connections=workers,
        max_keepalive_connections=workers,
    )

    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:

        async def worker() -> None:
            nonlocal errors
            while time.perf_counter() < deadline:
                request_started = time.perf_counter()
                try:
                    response = await client.get(url)
                    response.raise_for_status()
                    payload = response.json()
                    if not isinstance(payload, dict) or not isinstance(
                        payload.get("queue"), list
                    ):
                        raise ValueError("Response is missing the queue array")
                except (httpx.HTTPError, ValueError):
                    errors += 1
                latencies.append(time.perf_counter() - request_started)

        await asyncio.gather(*(worker() for _ in range(workers)))

    elapsed = time.perf_counter() - start
    total = len(latencies)
    return {
        "url": url,
        "workers": workers,
        "duration_seconds": round(elapsed, 2),
        "total_requests": total,
        "requests_per_second": round(total / elapsed, 2) if elapsed else 0.0,
        "p50_ms": round(percentile(latencies, 0.50) * 1000, 2),
        "p95_ms": round(percentile(latencies, 0.95) * 1000, 2),
        "p99_ms": round(percentile(latencies, 0.99) * 1000, 2),
        "errors": errors,
        "error_rate_percent": round(errors / total * 100, 2) if total else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Load-test GET /api/queue with concurrent async workers."
    )
    parser.add_argument(
        "--url", default="http://localhost:8000/api/queue"
    )
    parser.add_argument("--workers", type=int, default=20)
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--timeout", type=float, default=15)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.duration <= 0 or args.timeout <= 0:
        parser.error("--duration and --timeout must be positive")

    results = asyncio.run(
        run_load_test(args.url, args.workers, args.duration, args.timeout)
    )
    print(f"Target: {results['url']}")
    print(f"Workers: {results['workers']}")
    print(f"Elapsed seconds: {results['duration_seconds']}")
    print(f"Total requests: {results['total_requests']}")
    print(f"Requests/second: {results['requests_per_second']}")
    print(f"p50 latency: {results['p50_ms']} ms")
    print(f"p95 latency: {results['p95_ms']} ms")
    print(f"p99 latency: {results['p99_ms']} ms")
    print(f"Errors: {results['errors']}")
    print(f"Error rate: {results['error_rate_percent']}%")


if __name__ == "__main__":
    main()
