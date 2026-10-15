#!/usr/bin/env python3
"""HTTP latency harness for the gateway before/after comparison (docs/rust/gateway-inventory.md 9.4).

Measures one base URL and writes JSON; `compare` turns two or more result files
into a Markdown table. Run it against the same demo-mode upstream directly
(before) and through the gateway (after), on the same host, so the only variable
is the hop. Claims from it are relative and only for that host.

Scenarios:
  reads      GET mix with keep-alive at concurrency 1, 8 and 32: /api/runtime,
             /api/symbols (plain and with If-None-Match -> 304),
             /api/companies/AAPL/overview, /api/filings/recent,
             /api/market/AAPL/quote, /api/calendar
  financials /api/companies/AAPL/financials, raw bytes, identity and gzip
  answers    demo POST /api/answers: time to headers, to the first `status`
             frame and to `done`, and the gaps between frames

Usage:
  python scripts/http_latency.py measure --base-url http://127.0.0.1:8530 --label direct --out direct.json
  python scripts/http_latency.py compare direct.json gateway.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

CSRF = {"X-Requested-With": "filings-analyst"}
QUESTION = {"question": "What was Apple's revenue last quarter?", "conversation_id": "conv-12345678"}
READ_PATHS = ["/api/runtime", "/api/symbols", "/api/symbols#etag", "/api/companies/AAPL/overview",
              "/api/filings/recent", "/api/market/AAPL/quote", "/api/calendar"]


def percentiles(samples: list[float]) -> dict[str, float | int | None]:
    if not samples:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "mean": None, "max": None}
    ordered = sorted(samples)
    if len(ordered) == 1:
        cuts = [ordered[0]] * 99
    else:
        cuts = statistics.quantiles(ordered, n=100, method="inclusive")
    return {"n": len(ordered), "p50": round(cuts[49], 3), "p95": round(cuts[94], 3), "p99": round(cuts[98], 3),
            "mean": round(statistics.fmean(ordered), 3), "max": round(ordered[-1], 3)}


def new_client(base_url: str, connections: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, trust_env=False, timeout=120.0,
                             limits=httpx.Limits(max_connections=connections, max_keepalive_connections=connections))


async def mint_session(client: httpx.AsyncClient) -> None:
    # The SPA's first request; the cookie then rides on every later request, so the
    # app does not mint (and sign) a new session per request.
    await client.get("/api/health/live")


async def read_mix(base_url: str, concurrency: int, per_path: int) -> dict:
    async with new_client(base_url, concurrency) as client:
        await mint_session(client)
        etag = (await client.get("/api/symbols")).headers.get("etag")
        for path in READ_PATHS:  # warm the app's caches and the pool
            await fetch(client, path, etag)
        work = [path for _ in range(per_path) for path in READ_PATHS]
        queue: asyncio.Queue[str] = asyncio.Queue()
        for path in work:
            queue.put_nowait(path)
        timings: dict[str, list[float]] = {path: [] for path in READ_PATHS}
        errors: dict[str, int] = {path: 0 for path in READ_PATHS}

        async def worker() -> None:
            while True:
                try:
                    path = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                started = time.perf_counter()
                try:
                    status = await fetch(client, path, etag)
                    ok = status == (304 if path.endswith("#etag") else 200)
                except httpx.HTTPError:
                    ok = False
                elapsed = (time.perf_counter() - started) * 1000
                if ok:
                    timings[path].append(elapsed)
                else:
                    errors[path] += 1

        wall = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        wall = time.perf_counter() - wall
    every = [value for values in timings.values() for value in values]
    total = len(work)
    return {"concurrency": concurrency, "requests": total, "wall_seconds": round(wall, 3),
            "throughput_rps": round(total / wall, 1), "error_rate": round(sum(errors.values()) / total, 4),
            "all_ms": percentiles(every),
            "by_path_ms": {path: percentiles(values) | {"errors": errors[path]} for path, values in timings.items()}}


async def fetch(client: httpx.AsyncClient, path: str, etag: str | None) -> int:
    headers = {}
    if path.endswith("#etag"):
        path = path.removesuffix("#etag")
        if etag:
            headers["If-None-Match"] = etag
    response = await client.get(path, headers=headers)
    return response.status_code


async def financials(base_url: str, encoding: str, count: int) -> dict:
    async with new_client(base_url, 1) as client:
        await mint_session(client)
        timings, sizes, errors = [], [], 0
        for index in range(count + 2):
            started = time.perf_counter()
            size = 0
            try:
                async with client.stream("GET", "/api/companies/AAPL/financials",
                                         headers={"Accept-Encoding": encoding}) as response:
                    async for chunk in response.aiter_raw():
                        size += len(chunk)
                    ok = response.status_code == 200
            except httpx.HTTPError:
                ok = False
            elapsed = (time.perf_counter() - started) * 1000
            if index < 2:  # warm-up
                continue
            if ok:
                timings.append(elapsed)
                sizes.append(size)
            else:
                errors += 1
    return {"accept_encoding": encoding, "requests": count, "error_rate": round(errors / count, 4),
            "wire_bytes": max(sizes) if sizes else None, "total_ms": percentiles(timings)}


async def answers(base_url: str, count: int, per_session: int) -> dict:
    """`count` measured questions after one warm-up, one at a time, with a fresh
    session every `per_session` questions so the demo quota never runs out."""
    headers_ms, first_status_ms, done_ms, gaps_ms = [], [], [], []
    errors = 0
    client: httpx.AsyncClient | None = None
    asked = 0
    for index in range(count + 1):
        if client is None or asked >= per_session:
            if client is not None:
                await client.aclose()
            client = new_client(base_url, 1)
            await mint_session(client)
            asked = 0
        asked += 1
        started = time.perf_counter()
        frames_at: list[tuple[str, float]] = []
        at_headers = 0.0
        try:
            async with client.stream("POST", "/api/answers", json=QUESTION,
                                     headers=CSRF | {"Accept": "text/event-stream"}) as response:
                at_headers = (time.perf_counter() - started) * 1000
                buffer = b""
                async for chunk in response.aiter_raw():
                    buffer += chunk
                    while b"\n\n" in buffer:
                        block, buffer = buffer.split(b"\n\n", 1)
                        name = "keepalive" if block.startswith(b":") else block.split(b"\n", 1)[0].removeprefix(b"event: ").decode()
                        frames_at.append((name, (time.perf_counter() - started) * 1000))
                ok = response.status_code == 200 and bool(frames_at) and frames_at[-1][0] == "done"
        except httpx.HTTPError:
            ok = False
        if index == 0:  # warm-up
            continue
        if not ok:
            errors += 1
            continue
        headers_ms.append(at_headers)
        first_status_ms.append(next(at for name, at in frames_at if name == "status"))
        done_ms.append(frames_at[-1][1])
        gaps_ms.extend(later - earlier for (_, earlier), (_, later) in zip(frames_at, frames_at[1:]))
    if client is not None:
        await client.aclose()
    return {"requests": count, "error_rate": round(errors / count, 4), "frames_per_answer": len(frames_at),
            "headers_ms": percentiles(headers_ms), "first_status_ms": percentiles(first_status_ms),
            "done_ms": percentiles(done_ms), "inter_frame_gap_ms": percentiles(gaps_ms)}


def environment(base_url: str) -> dict:
    def run(command: list[str]) -> str:
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    root = Path(__file__).resolve().parents[1]
    return {
        "base_url": base_url,
        "measured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": platform.platform(),
        "cpu": run(["sysctl", "-n", "machdep.cpu.brand_string"]) if sys.platform == "darwin" else platform.processor(),
        "logical_cpus": run(["sysctl", "-n", "hw.logicalcpu"]) if sys.platform == "darwin" else "unknown",
        "python": platform.python_version(),
        "httpx": httpx.__version__,
        "commit": run(["git", "-C", str(root), "rev-parse", "HEAD"]),
    }


async def measure(args: argparse.Namespace) -> dict:
    result = {"label": args.label, "environment": environment(args.base_url), "reads": [], "financials": []}
    for concurrency in args.concurrency:
        result["reads"].append(await read_mix(args.base_url, concurrency, args.per_path))
        print(f"reads c={concurrency}: {result['reads'][-1]['all_ms']}", file=sys.stderr)
    for encoding in ("identity", "gzip"):
        result["financials"].append(await financials(args.base_url, encoding, args.financials))
        print(f"financials {encoding}: {result['financials'][-1]['total_ms']}", file=sys.stderr)
    result["answers"] = await answers(args.base_url, args.answers, per_session=10)
    print(f"answers: done {result['answers']['done_ms']}", file=sys.stderr)
    return result


def fmt(stats: dict) -> str:
    if not stats or stats.get("p50") is None:
        return "n/a"
    return f"{stats['p50']:.2f} / {stats['p95']:.2f} / {stats['p99']:.2f}"


def compare(paths: list[Path]) -> str:
    runs = [json.loads(path.read_text()) for path in paths]
    labels = [run["label"] for run in runs]
    header = "| Scenario | " + " | ".join(f"{label} p50 / p95 / p99 (ms)" for label in labels) + " | errors |"
    lines = [header, "|" + "---|" * (len(labels) + 2)]
    for index, level in enumerate(runs[0]["reads"]):
        row = [f"GET mix, concurrency {level['concurrency']} ({level['requests']} req)"]
        row += [fmt(run["reads"][index]["all_ms"]) for run in runs]
        row.append(" / ".join(f"{run['reads'][index]['error_rate']:.2%}" for run in runs))
        lines.append("| " + " | ".join(row) + " |")
    for index, entry in enumerate(runs[0]["financials"]):
        row = [f"financials, {entry['accept_encoding']} ({entry['wire_bytes']:,} B on the wire)"]
        row += [fmt(run["financials"][index]["total_ms"]) for run in runs]
        row.append(" / ".join(f"{run['financials'][index]['error_rate']:.2%}" for run in runs))
        lines.append("| " + " | ".join(row) + " |")
    for key, name in (("headers_ms", "time to headers"), ("first_status_ms", "time to first status"),
                      ("done_ms", "time to done"), ("inter_frame_gap_ms", "inter-frame gap")):
        row = [f"answers stream, {name}"] + [fmt(run["answers"][key]) for run in runs]
        row.append(" / ".join(f"{run['answers']['error_rate']:.2%}" for run in runs))
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("Throughput (requests/s) for the GET mix: " + "; ".join(
        f"c={level['concurrency']}: " + ", ".join(f"{run['label']} {run['reads'][i]['throughput_rps']}" for run in runs)
        for i, level in enumerate(runs[0]["reads"])))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("measure")
    run.add_argument("--base-url", required=True)
    run.add_argument("--label", required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--concurrency", type=int, nargs="+", default=[1, 8, 32])
    run.add_argument("--per-path", type=int, default=60, help="requests per path per concurrency level")
    run.add_argument("--financials", type=int, default=30)
    run.add_argument("--answers", type=int, default=40)
    table = commands.add_parser("compare")
    table.add_argument("results", type=Path, nargs="+")
    args = parser.parse_args()
    if args.command == "compare":
        print(compare(args.results))
        return 0
    result = asyncio.run(measure(args))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
