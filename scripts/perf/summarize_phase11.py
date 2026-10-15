"""Summarize phase 11 profiling runs and apply the decision rule.

Reads the collector's JSONL results and the runner's runs.csv, writes compact
CSV/JSON summaries, and prints Markdown tables for docs/desktop/PHASE-11-PROFILE.md.

    python scripts/perf/summarize_phase11.py --results raw-results.jsonl \
        --runs runs.csv --out docs/desktop/logs/phase11
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

ENGINES = ("webview", "chromium", "webkit")


def pct(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100)."""
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def stats(values: list[float]) -> dict:
    return {
        "n": len(values),
        "p50": round(pct(values, 50), 1),
        "p95": round(pct(values, 95), 1),
        "max": round(max(values), 1) if values else float("nan"),
    }


def group_key(label: str) -> str:
    """'scroll:Company:KPI' -> 'scroll Company/KPI'; 'ticker:Company:MSFT' -> 'ticker Company'."""
    parts = label.split(":")
    kind = parts[0]
    if kind in {"ticker"}:
        return f"{kind} {parts[1]}"
    if kind.startswith("cmd"):
        return "command AAPL FA Q"
    return f"{kind} {'/'.join(parts[1:])}".strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    records = [json.loads(line) for line in args.results.read_text().splitlines() if line.strip()]
    # Only valid runs (frames kept rendering, page stayed visible); the last valid
    # attempt per engine and round.
    latest = {}
    for r in records:
        if r.get("valid"):
            latest[(r["engine"], r["round"])] = r
    records = list(latest.values())

    inter = defaultdict(list)          # (engine) -> latencies
    inter_by = defaultdict(list)       # (group, engine) -> latencies
    settle_by = defaultdict(list)
    frames_all = defaultdict(list)     # (engine, kind scroll|resize) -> deltas
    frames_by = defaultdict(list)      # (group, engine) -> deltas
    dom_by = defaultdict(list)         # (window, engine) -> node counts
    longtasks = defaultdict(list)
    inter_rows, frame_rows = [], []
    for r in records:
        e = r["engine"]
        for i in r["interactions"]:
            inter[e].append(i["latency"])
            inter_by[(group_key(i["label"]), e)].append(i["latency"])
            settle_by[(group_key(i["label"]), e)].append(i["settle"])
            inter_rows.append([r["round"], e, i["label"], i["latency"], i["settle"], i["nodes"]])
        for f in r["frames"]:
            kind = f["label"].split(":")[0]
            bucket = "resize" if kind == "resize" else "scroll" if kind.startswith("scroll") else "idle"
            frames_all[(e, bucket)].extend(f["deltas"])
            frames_by[(group_key(f["label"]), e)].extend(f["deltas"])
            s = stats(f["deltas"])
            frame_rows.append([r["round"], e, f["label"], s["n"], s["p50"], s["p95"], s["max"],
                               sum(d > 16.7 * 1.5 for d in f["deltas"]), sum(d > 33.4 for d in f["deltas"])])
        for d in r["dom"]:
            for w in d["windows"]:
                dom_by[(f"{d['page']}/{w['fn']}", e)].append(w["nodes"])
            dom_by[(f"{d['page']}/(page total)", e)].append(d["total"])
        longtasks[e].extend(t["dur"] for t in r["longtasks"])

    with (args.out / "interactions.csv").open("w", newline="") as h:
        w = csv.writer(h)
        w.writerow(["round", "engine", "label", "latency_ms", "settle_ms", "dom_nodes"])
        w.writerows(inter_rows)
    with (args.out / "frame-series.csv").open("w", newline="") as h:
        w = csv.writer(h)
        w.writerow(["round", "engine", "label", "frames", "p50_ms", "p95_ms", "max_ms", "over_25ms", "over_33ms"])
        w.writerows(frame_rows)

    runs = [row for row in csv.DictReader(args.runs.open()) if row["result"] == "ok"]
    mem = defaultdict(lambda: {"content_peak_kb": [], "content_footprint_kb": [], "total_peak_kb": [], "load1": []})
    for row in runs:
        m = mem[row["engine"]]
        for key, col in (("content_peak_kb", "content_rss_peak_kb"), ("content_footprint_kb", "content_footprint_kb"),
                         ("total_peak_kb", "total_rss_peak_kb")):
            if row[col]:
                m[key].append(int(row[col]))
        m["load1"].append(float(row["load1_before"]))

    summary = {
        "runs": {e: sum(r["engine"] == e for r in records) for e in ENGINES},
        "interaction": {e: stats(inter[e]) for e in ENGINES},
        "frames": {f"{e}/{b}": stats(frames_all[(e, b)]) for e in ENGINES for b in ("scroll", "resize", "idle")},
        "memory_mb": {e: {k.replace("_kb", "_mb_median"): round(statistics.median(v) / 1024, 1) if v else None
                          for k, v in mem[e].items() if k != "load1"}
                      | {k.replace("_kb", "_mb_max"): round(max(v) / 1024, 1) if v else None
                         for k, v in mem[e].items() if k != "load1"}
                      for e in ENGINES},
        "load1": {e: [min(mem[e]["load1"] or [0]), max(mem[e]["load1"] or [0])] for e in ENGINES},
        "longtasks": {e: stats(longtasks[e]) if longtasks[e] else None for e in ENGINES},
    }

    # Decision rule (docs/desktop/PHASE-11-PROFILE.md section 1), webview vs Chromium.
    wv, cr = summary["interaction"]["webview"]["p95"], summary["interaction"]["chromium"]["p95"]
    a = wv > 100 and wv > 1.5 * cr
    b_hits = []
    for bucket in ("scroll", "resize"):
        w95 = summary["frames"][f"webview/{bucket}"]["p95"]
        c95 = summary["frames"][f"chromium/{bucket}"]["p95"]
        if w95 > 33 and c95 <= 16.7:
            b_hits.append(bucket)
    groups = {g for (g, _e) in frames_by}
    for g in sorted(groups):
        w = frames_by.get((g, "webview"))
        c = frames_by.get((g, "chromium"))
        if w and c and pct(w, 95) > 33 and pct(c, 95) <= 16.7:
            b_hits.append(g)
    wm = summary["memory_mb"]["webview"]["content_peak_mb_max"]
    cm = summary["memory_mb"]["chromium"]["content_peak_mb_max"]
    c = bool(wm and cm and wm > 2 * cm and wm > 1024)
    summary["decision"] = {
        "a_interaction": {"webview_p95": wv, "chromium_p95": cr, "holds": a},
        "b_frames": {"hits": b_hits, "holds": bool(b_hits)},
        "c_memory": {"webview_content_peak_mb_max": wm, "chromium_renderer_peak_mb_max": cm, "holds": c},
        "webview_is_bottleneck": a or bool(b_hits) or c,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    def table(title: str, data: dict, value: str = "latency") -> None:
        print(f"\n#### {title}\n")
        print("| Step | " + " | ".join(f"{e} p50 / p95 / max (n)" for e in ENGINES) + " |")
        print("|---|" + "---|" * len(ENGINES))
        for g in sorted({g for (g, _e) in data}):
            cells = []
            for e in ENGINES:
                v = data.get((g, e))
                cells.append(f"{pct(v, 50):.0f} / {pct(v, 95):.0f} / {max(v):.0f} ({len(v)})" if v else "-")
            print(f"| {g} | " + " | ".join(cells) + " |")

    table("Interaction latency (ms), input to second frame", inter_by)
    table("Settle time (ms), input to data shown (includes network)", settle_by)
    table("Frame time (ms) while scrolling or resizing", frames_by)
    print("\n#### DOM nodes per window (median over samples)\n")
    print("| Page/window | " + " | ".join(ENGINES) + " |")
    print("|---|" + "---|" * len(ENGINES))
    for g in sorted({g for (g, _e) in dom_by}):
        print(f"| {g} | " + " | ".join(str(int(statistics.median(dom_by[(g, e)]))) if dom_by.get((g, e)) else "-" for e in ENGINES) + " |")
    print("\n" + json.dumps({k: summary[k] for k in ("runs", "interaction", "frames", "memory_mb", "load1", "longtasks", "decision")}, indent=1))


if __name__ == "__main__":
    main()
