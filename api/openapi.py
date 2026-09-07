"""Print the OpenAPI schema; ``make types`` turns it into web/src/api/types.ts."""
from __future__ import annotations

import json

from api.main import app

if __name__ == "__main__":
    print(json.dumps(app.openapi(), indent=2))
