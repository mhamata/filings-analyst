"""Write, or with --check verify, the evaluation dataset manifest.

    python scripts/update_golden_manifest.py           # rewrite eval/golden_manifest.json
    python scripts/update_golden_manifest.py --check   # exit 1 and name each drifted file

Offline and standard-library only.  See eval/golden_manifest.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from eval.golden_manifest import (  # noqa: E402  (path set above)
    MANIFEST_RELATIVE_PATH,
    drift_message,
    find_drift,
    write_manifest,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pin evaluation dataset hashes and row counts.")
    parser.add_argument("--check", action="store_true",
                        help="do not write; exit non-zero if any tracked dataset drifted")
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT,
                        help="repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.check:
        drift = find_drift(root)
        if drift:
            print(drift_message(drift), file=sys.stderr)
            return 1
        print(f"{MANIFEST_RELATIVE_PATH} matches every tracked dataset")
        return 0

    manifest = write_manifest(root)
    for name, entry in manifest["files"].items():
        print(f"{entry['rows']:>5} rows  {entry['sha256'][:12]}  {name}")
    print(f"Wrote {MANIFEST_RELATIVE_PATH} ({len(manifest['files'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
