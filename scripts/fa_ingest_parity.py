#!/usr/bin/env python3
"""Full-cache parity, timing and differential fuzzing: Python ingest vs rust/fa-ingest.

Python results come from the real functions through scripts/capture_ingest_golden.py
(its read-only cache reader, offline client, capturing cursor and canonical form),
so the comparison measures the same digests the goldens use. The Rust side is
rust/fa-ingest-cli, which writes the same JSON lines.

    python scripts/fa_ingest_parity.py facts       --urls LIST --out PY.jsonl
    python scripts/fa_ingest_parity.py submissions --urls LIST --out PY.jsonl
    python scripts/fa_ingest_parity.py press       --urls LIST --out PY.jsonl
    python scripts/fa_ingest_parity.py compare     --python PY.jsonl --rust RS.jsonl
    python scripts/fa_ingest_parity.py fuzz --kind datetime|exhibit|facts|float --n N --seed S --out CASES.jsonl
    python scripts/fa_ingest_parity.py list-urls   --out-dir DIR    # cache URLs by kind (reads .meta.json sidecars)
    python scripts/fa_ingest_parity.py facts-db    --urls LIST --rows-dir DIR --out DRIFT.json  # Rust rows vs facts table (read-only)

LIST files hold one cache URL per line. Timings (stderr, one JSON line) cover
only the stage call with the bytes already in memory, on one core.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import random
import re
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import capture_ingest_golden as cig  # noqa: E402  (the golden canonical form and offline client)
from fa import ingest  # noqa: E402
from fa.edgar_client import parse_acceptance_datetime  # noqa: E402


def cik_of(url: str) -> int:
    return int(re.search(r"CIK(\d{10})", url).group(1))


def read_urls(path: str) -> list[str]:
    return [line.strip() for line in Path(path).read_text().splitlines() if line.strip()]


def report(stage: str, unit: str, files: int, size: int, count: int, errors: int, seconds: float) -> None:
    print(json.dumps({"stage": stage, "files": files, "bytes": size, unit: count, "errors": errors,
                      "stage_seconds": round(seconds, 6), f"{unit}_per_second": round(count / max(seconds, 1e-12), 1),
                      "mb_per_second": round(size / 1e6 / max(seconds, 1e-12), 1),
                      "python": sys.version.split()[0]}), file=sys.stderr)


# ------------------------------------------------------------ full-cache runs --

def run_facts(args) -> None:
    cache = Path(args.cache)
    files = size = count = errors = 0
    seconds = 0.0
    with open(args.out, "w", encoding="utf-8") as out:
        for url in read_urls(args.urls):
            cik = cik_of(url)
            body = cig.read_cache(cache, url)
            client = cig.OfflineEdgarClient({url: body}.__getitem__)
            files += 1
            size += len(body)
            line = {"url": url, "cik": cik}
            started = time.perf_counter()
            try:
                rows = cig.flatten_companyfacts(client, cik)
            except Exception as error:  # noqa: BLE001 - record the class, as the Rust side does
                seconds += time.perf_counter() - started
                errors += 1
                line["error"] = type(error).__name__
            else:
                seconds += time.perf_counter() - started
                count += len(rows)
                line["result"] = cig.facts_result(body, rows, full=False, per_concept=False)
            out.write(cig.dumps(line) + "\n")
    report("facts_flatten", "rows", files, size, count, errors, seconds)


def run_submissions(args) -> None:
    cache = Path(args.cache)
    files = size = count = errors = 0
    seconds = 0.0
    with open(args.out, "w", encoding="utf-8") as out:
        for url in read_urls(args.urls):
            cik = cik_of(url)
            line = {"url": url, "cik": cik}
            files += 1
            try:
                base = cig.read_cache(cache, url)
                bodies = {url: base}
                for page in cig.submissions_page_urls(base):
                    bodies[page] = cig.read_cache(cache, page)
            except Exception as error:  # noqa: BLE001
                errors += 1
                line["error"] = type(error).__name__
                out.write(cig.dumps(line) + "\n")
                continue
            size += sum(len(body) for body in bodies.values())
            client = cig.OfflineEdgarClient(bodies.__getitem__)
            started = time.perf_counter()
            try:
                filings = list(client.iter_filings(cik, ingest.INGEST_FORMS, since=None))
            except Exception as error:  # noqa: BLE001
                seconds += time.perf_counter() - started
                errors += 1
                line["error"] = type(error).__name__
                out.write(cig.dumps(line) + "\n")
                continue
            seconds += time.perf_counter() - started
            count += len(filings)
            filings, registered = cig.run_submissions(client, cik, None)
            line["result"] = {"since": None, "count": len(filings), "sha256": cig.digest(filings),
                              "registered": len(registered), "registered_sha256": cig.digest(registered)}
            out.write(cig.dumps(line) + "\n")
    report("submissions_filings", "filings", files, size, count, errors, seconds)


def run_press(args) -> None:
    cache = Path(args.cache)
    files = size = errors = 0
    seconds = 0.0
    with open(args.out, "w", encoding="utf-8") as out:
        for url in read_urls(args.urls):
            body = cig.read_cache(cache, url)
            cik, accession = cig.index_identity(url)
            client = cig.OfflineEdgarClient({url: body}.__getitem__)
            files += 1
            size += len(body)
            line = {"url": url}
            started = time.perf_counter()
            try:
                pick = client.find_press_release(cik, accession)
            except Exception as error:  # noqa: BLE001
                seconds += time.perf_counter() - started
                errors += 1
                line["error"] = type(error).__name__
            else:
                seconds += time.perf_counter() - started
                line["pick"] = pick
            out.write(cig.dumps(line) + "\n")
    report("press_release_pick", "indexes", files, size, files, errors, seconds)


def compare(args) -> int:
    def load(path):
        return {entry["url"]: entry for entry in map(json.loads, Path(path).read_text(encoding="utf-8").splitlines())}

    python, rust = load(args.python), load(args.rust)
    equal, both_error, mismatches = 0, 0, []
    for url, expected in python.items():
        actual = rust.get(url)
        if actual is None:
            mismatches.append({"url": url, "why": "missing in rust output"})
        elif "error" in expected or "error" in actual:
            if "error" in expected and "error" in actual:
                both_error += 1
            else:
                mismatches.append({"url": url, "python": expected, "rust": actual})
        elif expected == actual:
            equal += 1
        else:
            mismatches.append({"url": url, "python": expected, "rust": actual})
    extra = sorted(set(rust) - set(python))
    summary = {"python_lines": len(python), "rust_lines": len(rust), "equal": equal, "both_error": both_error,
               "mismatches": len(mismatches), "rust_only": len(extra)}
    print(json.dumps(summary))
    for mismatch in mismatches[:50]:
        print("MISMATCH", json.dumps(mismatch)[:2000])
    return 0 if not mismatches and not extra else 1


def facts_db(args) -> int:
    """Rust's written fact rows (fa-ingest-cli rows) against the local facts table, per issuer.

    Uses the capture script's facts_drift (full unique key, Decimal val, fy, fp,
    frame, form, filed) over a read-only connection. The rows file is deleted
    after each issuer, so disk use stays at one issuer.
    """
    import subprocess

    conn = cig.corpus_connection(None)
    tickers = dict(conn.execute("select cik, ticker from companies").fetchall())
    summary = {"issuers": 0, "keys_equal": 0, "rust_rows": 0, "stored_rows": 0, "val_differs": 0,
               "other_field_differs": {}, "issuers_with_differences": []}
    work = Path(args.rows_dir)
    work.mkdir(parents=True, exist_ok=True)
    for url in read_urls(args.urls):
        cik = cik_of(url)
        rows_path = work / f"rows-{cik}.jsonl"
        subprocess.run([args.cli, "rows", "--cache", args.cache, "--url", url, "--out", str(rows_path)], check=True)
        rows = [tuple(json.loads(line)) for line in rows_path.read_text(encoding="utf-8").splitlines()]
        rows_path.unlink()
        drift = cig.facts_drift(conn, {"ticker": tickers.get(cik), "cik": cik}, rows)
        summary["issuers"] += 1
        summary["rust_rows"] += drift["python_written"]
        summary["stored_rows"] += drift["stored"]
        summary["keys_equal"] += bool(drift["keys_equal"])
        summary["val_differs"] += drift["val_differs"]
        for name, count in drift["other_field_differs"].items():
            summary["other_field_differs"][name] = summary["other_field_differs"].get(name, 0) + count
        if not drift["keys_equal"] or drift["val_differs"] or drift["other_field_differs"]:
            summary["issuers_with_differences"].append(drift)
    Path(args.out).write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(json.dumps({key: value for key, value in summary.items() if key != "issuers_with_differences"}))
    print("issuers with differences:", len(summary["issuers_with_differences"]))
    return 0


def list_urls(args) -> None:
    """Classify every cached URL by its sidecar (read only)."""
    cache = Path(args.cache)
    kinds: dict[str, list[str]] = {"companyfacts": [], "submissions_base": [], "submissions_page": [], "index": []}
    for sidecar in cache.glob("*.meta.json"):
        url = json.loads(sidecar.read_text(encoding="utf-8")).get("url", "")
        if "/api/xbrl/companyfacts/" in url:
            kinds["companyfacts"].append(url)
        elif re.search(r"/submissions/CIK\d{10}\.json$", url):
            kinds["submissions_base"].append(url)
        elif "/submissions/" in url:
            kinds["submissions_page"].append(url)
        elif url.endswith("/index.json"):
            kinds["index"].append(url)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for kind, urls in kinds.items():
        (out_dir / f"urls-{kind}.txt").write_text("\n".join(sorted(urls)) + "\n")
        print(kind, len(urls))


# ---------------------------------------------------------- differential fuzz --

SPACES = [" ", "\t", "\n", "　", "\x1c", "\x85", "\xa0", " ", "\x0b"]


def clean_datetime(rng: random.Random) -> str:
    """A well-formed ISO string (SEC spelling and its variants), so valid values are well represented."""
    text = f"{rng.randint(1, 9999):04d}-{rng.randint(1, 12):02d}-{rng.randint(1, 31):02d}"
    text += rng.choice(["T", " "]) + f"{rng.randint(0, 24):02d}:{rng.randint(0, 59):02d}"
    if rng.random() < 0.8:
        text += f":{rng.randint(0, 59):02d}"
        if rng.random() < 0.5:
            text += "." + "".join(rng.choice("0123456789") for _ in range(rng.choice([3, 3, 6, 1, 9])))
    roll = rng.random()
    if roll < 0.5:
        text += "Z"
    elif roll < 0.9:
        text += rng.choice("+-") + f"{rng.randint(0, 23):02d}:{rng.choice([0, 30, 45, rng.randint(0, 59)]):02d}"
    return text


def fuzz_datetime(rng: random.Random) -> str:
    if rng.random() < 0.5:
        return clean_datetime(rng)

    def two(low=0, high=99):
        return f"{rng.randint(low, high):02d}"

    year = rng.choice(["0000", "0001", "1999", "2024", "2025", "9999", f"{rng.randint(0, 9999):04d}", "202", "20245"])
    shape = rng.random()
    if shape < 0.6:
        sep = rng.choice(["-", "-", "-", ""])
        date = f"{year}{sep}{rng.choice(['00', '01', '02', '12', '13', two(0, 19)])}{sep}" \
               f"{rng.choice(['00', '01', '28', '29', '30', '31', '32', two(0, 39)])}"
    else:
        sep = rng.choice(["-", ""])
        date = f"{year}{sep}W{rng.choice(['00', '01', '52', '53', '54', two()])}"
        if rng.random() < 0.7:
            date += f"{sep if rng.random() < 0.8 else rng.choice(['', '-'])}{rng.randint(0, 9)}"
    text = date
    if rng.random() < 0.85:
        text += rng.choice(["T", "T", " ", "t", "x", "é", "\x00", "_", "1", "-"])
        hour = rng.choice(["00", "12", "23", "24", "25", two()])
        parts = [hour]
        colon = rng.random() < 0.7
        for _ in range(rng.randint(0, 2)):
            parts.append(rng.choice(["00", "30", "59", "60", "61", two()]))
        joiner = ":" if colon else ""
        time_text = joiner.join(parts)
        if rng.random() < 0.4:
            time_text += rng.choice([".", ",", ":", ".."]) + "".join(rng.choice("0123456789") for _ in range(rng.randint(0, 9)))
        text += time_text
        tz = rng.random()
        if tz < 0.25:
            text += "Z"
        elif tz < 0.65:
            text += rng.choice(["+", "-"]) + rng.choice(["00", "05", "23", "24", two()])
            if rng.random() < 0.8:
                text += rng.choice([":", ""]) + rng.choice(["00", "30", "59", "60", two()])
            if rng.random() < 0.3:
                text += rng.choice([":", ""]) + rng.choice(["00", "15", two()])
                if rng.random() < 0.5:
                    text += "." + "".join(rng.choice("0123456789") for _ in range(rng.randint(0, 8)))
        elif tz < 0.7:
            text += rng.choice(["ZZ", "Z+00:00", "+", "-", "z", "+00:00Z", "Z\x00"])
    for _ in range(rng.choice([0, 0, 0, 1, 2])):
        position = rng.randint(0, len(text))
        action = rng.random()
        piece = rng.choice(["0", "9", ":", "-", "+", "Z", "T", ".", ",", "W", "١", "\x00", " ", "é"])
        if action < 0.4 and text:
            text = text[:position] + text[position + 1:]
        elif action < 0.7:
            text = text[:position] + piece + text[position:]
        elif text:
            text = text[:position] + piece + text[position + 1:]
    if rng.random() < 0.2:
        text = rng.choice(SPACES) + text + rng.choice(SPACES + [""])
    return text


NAME_PARTS = ["ex", "EX", "Ex", "exhibit", "EXHIBIT", "exh", "exhıbit", "EXHİBIT", "e", "x", "99", "99.1",
              "991", "99-1", "99_1", "99.10", "9", "1", "-", "_", ".", " ", "q1fy24pr", "Q4FY2025PR", "q3fy٢٤pr",
              "q5fy24pr", "q2fy2pr", "pr", "fy", "\n", "ſ", "K", "d", "8k", "press", "a"]
NAME_ENDS = [".htm", ".html", ".HTM", ".Html", ".pdf", ".txt", "", ".htm\n", "\n", ".htm ", "İ.htm"]
META_PARTS = ["EX-99.1", "EX-99", "ex 99.1", "Exhibit 99.1", "EXHIBIT 99", "exhibit-99.10", "EX99.1a", "_EX-99.1",
              "aEX-99.1", "EX-99.1é", "EX-99.1_", "EX-99.", "EX-99²", "EX‿99", "EXHıBIT 99.1",
              "earnings release", "Earnings　Release", "press\x1crelease", "press  release", "pressrelease",
              "Press Release.", "earnings release2", "éearnings release", "earnings​release", "text/html",
              "TEXT/HTML", "text.gif", "8-K", "Q3", "", " "]


def fuzz_value(rng: random.Random, text_source) -> object:
    roll = rng.random()
    if roll < 0.75:
        return text_source()
    return rng.choice([None, 0, 1, 2.5, -0.0, True, False, [], {}, [text_source()], {"k": text_source()},
                       ["it's", "\"q\"", "\x85", "​", "é"], {"'": 1, "a\nb": [None, 1.5]}, 10**20, ""])


def fuzz_exhibit(rng: random.Random) -> str:
    def name():
        return "".join(rng.choice(NAME_PARTS) for _ in range(rng.randint(0, 5))) + rng.choice(NAME_ENDS)

    def meta():
        return rng.choice([" ", "", "-", "\t"]).join(rng.choice(META_PARTS) for _ in range(rng.randint(1, 3)))

    items = []
    for _ in range(rng.randint(0, 5)):
        if rng.random() < 0.03:
            items.append(rng.choice([1, "x", None, []]))
            continue
        item = {}
        if rng.random() < 0.95:
            item["name"] = fuzz_value(rng, name)
        for key in rng.sample(["type", "description", "documentType", "document_type", "exhibit_type",
                               "exhibitType", "title", "size", "last-modified"], rng.randint(0, 3)):
            item[key] = fuzz_value(rng, meta)
        items.append(item)
    container = rng.random()
    if container < 0.02:
        payload = {"directory": {"name": "x"}}
    elif container < 0.04:
        payload = {"directory": {"item": rng.choice([{}, "", {"a": 1}, "ab", 5, None])}}
    else:
        payload = {"directory": {"item": items, "name": "synthetic"}}
    return json.dumps(payload, ensure_ascii=rng.random() < 0.3)


def float_literal(rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.35:
        while True:
            value = struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0]
            if math.isfinite(value):
                return repr(value)
    if roll < 0.5:
        value = rng.choice([rng.uniform(-1e6, 1e6), rng.uniform(0, 1), 10.0 ** rng.randint(-330, 308),
                            2.0 ** rng.randint(-1074, 1023), rng.randint(0, 10**17) / 10 ** rng.randint(0, 20)])
        return rng.choice([repr(value), f"{value:.17g}", f"{value:.20e}", f"{value:.6E}", f"{value:.3f}"])
    if roll < 0.85:
        mantissa = "".join(rng.choice("0123456789") for _ in range(rng.randint(1, 40))).lstrip("0") or "0"
        text = ("-" if rng.random() < 0.3 else "") + mantissa
        if rng.random() < 0.7:
            text += "." + "".join(rng.choice("0123456789") for _ in range(rng.randint(1, 25)))
        if rng.random() < 0.6:
            text += rng.choice("eE") + rng.choice(["", "+", "-"]) + str(rng.randint(0, 400))
        return text
    return rng.choice(["0", "-0", "0.0", "-0.0", "1e400", "-1e400", "1E-400", "NaN", "Infinity", "-Infinity",
                       "1" * rng.randint(18, 30), "9" * 4300, "9" * 4301, "1e16", "1e15", "0.0001", "0.00001",
                       "123456789012345678", "4.9e-324", "2.4703282292062328e-324", "1.7976931348623158e308"])


def json_text(value, rng: random.Random) -> str:
    """JSON text from nested ('obj', pairs) / ('arr', items) / ('raw', text) / python scalars, keeping duplicate keys."""
    space = rng.choice(["", "", " ", "\n "])
    if isinstance(value, tuple) and value[0] == "obj":
        return "{" + ("," + space).join(json.dumps(key) + ":" + space + json_text(item, rng) for key, item in value[1]) + "}"
    if isinstance(value, tuple) and value[0] == "arr":
        return "[" + ("," + space).join(json_text(item, rng) for item in value[1]) + "]"
    if isinstance(value, tuple) and value[0] == "raw":
        return value[1]
    return json.dumps(value, ensure_ascii=rng.random() < 0.5)


def fuzz_facts(rng: random.Random) -> str:
    def scalar():
        return rng.choice([("raw", float_literal(rng)), ("raw", str(rng.randint(-10**25, 10**25))), None, "x", True,
                           False, 0, 1, 1.0, ("raw", "1.0"), "", ("arr", []), ("obj", []), ("obj", [("a", 1)])])

    def fact():
        pairs = []
        if rng.random() < 0.9:
            pairs.append(("val", ("raw", float_literal(rng)) if rng.random() < 0.6 else scalar()))
        if rng.random() < 0.9:
            pairs.append(("end", rng.choice(["2026-03-31", "2025-12-31", "", None, 0, 1, False, "x", ("arr", [])])))
        for key in ("start", "accn", "fy", "fp", "frame", "form", "filed"):
            if rng.random() < 0.6:
                pairs.append((key, rng.choice(["2026-01-01", "0000000001-26-000001", None, 1, 1.0, True, ("raw", "1.0"),
                                               2026, "Q1", "CY2026Q1", "é\n\"", ("raw", '"\\u00e9"')])))
        if rng.random() < 0.15 and pairs:
            pairs.append(rng.choice(pairs))  # duplicate key: last value wins, first position kept
        rng.shuffle(pairs)
        return ("obj", pairs) if rng.random() < 0.97 else rng.choice([1, "x", None, ("arr", [])])

    def unit_facts():
        roll = rng.random()
        if roll < 0.93:
            return ("arr", [fact() for _ in range(rng.randint(0, 6))])
        return rng.choice([("obj", []), "", ("obj", [("a", 1)]), "ab", 5, None])

    def concept_body():
        units = [(rng.choice(["USD", "shares", "USD/shares", "pure", "é"]), unit_facts()) for _ in range(rng.randint(0, 3))]
        pairs = [("label", "L"), ("units", ("obj", units))]
        if rng.random() < 0.03:
            pairs = [("label", "L")]
        if rng.random() < 0.03:
            pairs = [("units", rng.choice([("arr", []), None, "x"]))]
        return ("obj", pairs) if rng.random() < 0.98 else ("arr", [])

    taxonomies = []
    for _ in range(rng.randint(0, 3)):
        concepts = [(rng.choice(["Revenues", "Assets", "EPS", "Rév"]), concept_body()) for _ in range(rng.randint(0, 4))]
        taxonomies.append((rng.choice(["us-gaap", "dei", "srt", "ifrs-full"]), ("obj", concepts)))
    payload = ("obj", [("cik", 1), ("entityName", "Fuzz"), ("facts", ("obj", taxonomies))])
    roll = rng.random()
    if roll < 0.02:
        payload = ("arr", [])
    elif roll < 0.04:
        payload = ("obj", [("facts", rng.choice([None, ("arr", []), "x"]))])
    return json_text(payload, rng)


def expect_of(call) -> dict:
    try:
        value = call()
    except Exception as error:  # noqa: BLE001
        return {"error": type(error).__name__}
    return {"value": value}


def fuzz_case(kind: str, rng: random.Random) -> dict:
    if kind == "datetime":
        text = fuzz_datetime(rng)

        def call():
            value = parse_acceptance_datetime(text)
            return value.isoformat() if value is not None else None
        return {"input": text, "expect": expect_of(call)}
    if kind == "exhibit":
        text = fuzz_exhibit(rng)
        url = cig.index_url(1, "0000000001-26-000001")
        client = cig.OfflineEdgarClient({url: text.encode("utf-8")}.__getitem__)
        return {"input": text, "expect": expect_of(lambda: client.find_press_release(1, "0000000001-26-000001"))}
    if kind == "float":
        text = float_literal(rng)
        return {"input": text, "expect": expect_of(lambda: repr(json.loads(text)))}
    if kind == "facts":
        text = fuzz_facts(rng)
        data = text.encode("utf-8")

        def call():
            json.loads(data)
            client = cig.OfflineEdgarClient({cig.companyfacts_url(1): data}.__getitem__)
            rows = cig.flatten_companyfacts(client, 1)
            result = cig.facts_result(data, rows, full=True, per_concept=True)
            cig.dumps(result)  # the canonical form must exist (allow_nan=False)
            return result
        return {"input": text, "expect": expect_of(call)}
    raise SystemExit(f"unknown kind {kind}")


def run_fuzz(args) -> None:
    rng = random.Random(args.seed)
    with open(args.out, "w", encoding="utf-8") as out:
        for _ in range(args.n):
            case = fuzz_case(args.kind, rng)
            out.write(json.dumps(case, ensure_ascii=False, allow_nan=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["facts", "submissions", "press", "compare", "fuzz", "list-urls", "facts-db"])
    parser.add_argument("--cli", default=str(ROOT / "rust" / "target-ingest" / "release" / "fa-ingest-cli"))
    parser.add_argument("--rows-dir")
    parser.add_argument("--cache", default=str(cig.default_cache_dir()))
    parser.add_argument("--urls")
    parser.add_argument("--out")
    parser.add_argument("--out-dir")
    parser.add_argument("--python")
    parser.add_argument("--rust")
    parser.add_argument("--kind")
    parser.add_argument("--n", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if args.command == "facts":
        run_facts(args)
    elif args.command == "submissions":
        run_submissions(args)
    elif args.command == "press":
        run_press(args)
    elif args.command == "compare":
        return compare(args)
    elif args.command == "fuzz":
        run_fuzz(args)
    elif args.command == "list-urls":
        list_urls(args)
    elif args.command == "facts-db":
        return facts_db(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
