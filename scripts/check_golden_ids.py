"""Validate that every checked-in golden example has a globally unique ID."""
from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    seen: dict[str, str] = {}
    errors: list[str] = []
    files = sorted(Path("eval").glob("golden_*.jsonl"))
    if not files:
        raise SystemExit("No eval/golden_*.jsonl files found")

    for path in files:
        for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not raw_line.strip():
                continue
            try:
                row = json.loads(raw_line)
            except json.JSONDecodeError as error:
                errors.append(f"{path}:{line_number}: invalid JSON: {error.msg}")
                continue
            example_id = row.get("id")
            location = f"{path}:{line_number}"
            if not isinstance(example_id, str) or not example_id.strip():
                errors.append(f"{location}: missing non-empty string id")
            elif example_id in seen:
                errors.append(f"{location}: duplicate id {example_id!r}; first seen at {seen[example_id]}")
            else:
                seen[example_id] = location

    if errors:
        raise SystemExit("Golden ID validation failed:\n" + "\n".join(errors))
    print(f"Validated {len(seen)} unique golden IDs across {len(files)} files")


if __name__ == "__main__":
    main()
