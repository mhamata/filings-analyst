"""Local entry point for the re-embed operator command; see fa/reembed.py."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fa.reembed import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
