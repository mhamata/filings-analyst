"""Refresh openapi-get-routes.json from web/openapi.json (run from the repo root).

    .venv/bin/python -m api.openapi > web/openapi.json
    python3 rust/fa-desktop-proxy/tests/fixtures/refresh_openapi_routes.py

Then classify any new route in rust/fa-desktop-proxy/src/routes.rs.
"""
import json
from pathlib import Path

document = json.loads(Path("web/openapi.json").read_text())
routes = []
for path, operations in sorted(document["paths"].items()):
    get = operations.get("get")
    if not get:
        continue
    params = sorted(f"{p['in']}:{p['name']}" for p in get.get("parameters", []))
    routes.append({"path": path, "params": params, "security": bool(get.get("security"))})
target = Path("rust/fa-desktop-proxy/tests/fixtures/openapi-get-routes.json")
target.write_text(json.dumps(routes, indent=1) + "\n")
print(f"{len(routes)} GET routes -> {target}")
