"""Apply the checked-in immutable migration ledger."""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fa.db import apply_schema


def main() -> None:
    applied = apply_schema()
    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("Database schema is current")


if __name__ == "__main__":
    main()
