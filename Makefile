PYTHON ?= .venv/bin/python
STREAMLIT ?= .venv/bin/streamlit

.PHONY: api web demo-api build-web e2e types bootstrap db-up db-wait up migrate health run test test-unit test-integration check golden-check ingest watch-once

api:
	$(PYTHON) -m uvicorn api.main:app --reload --port 8530

demo-api:
	APP_MODE=demo $(PYTHON) -m uvicorn api.main:app --port 8530

web:
	cd web && npm run dev

build-web:
	cd web && npm ci && npm run build

# Playwright against the demo API serving the built app; needs `npm run e2e:install` once.
e2e:
	cd web && npm run build && PYTHON=$(PYTHON) npm run e2e

types:
	$(PYTHON) -m api.openapi > web/openapi.json && cd web && npm run types

bootstrap:
	./scripts/bootstrap.sh

db-up:
	docker compose up -d db

db-wait:
	$(PYTHON) scripts/wait_for_db.py

up: db-up db-wait migrate

migrate:
	$(PYTHON) scripts/migrate.py

health:
	$(PYTHON) -m fa.operations health --json

run:
	$(STREAMLIT) run app.py --server.port 8517

test: test-unit test-integration

test-unit:
	$(PYTHON) -m pytest tests --ignore=tests/integration -q

test-integration:
	$(PYTHON) -m pytest tests/integration -q

golden-check:
	$(PYTHON) scripts/check_golden_ids.py

check: golden-check test
	$(PYTHON) -m compileall -q app.py api fa ui eval tests scripts
	$(PYTHON) -m pip check

ingest:
	@test -n "$(TICKER)" || (echo "Usage: make ingest TICKER=AAPL [SINCE=2024-01-01] [LIMIT=4]"; exit 2)
	$(PYTHON) scripts/ingest_ticker.py --ticker "$(TICKER)" --since "$(or $(SINCE),2024-01-01)" $(if $(LIMIT),--limit "$(LIMIT)",)

watch-once:
	@echo "Operator-only: the watcher must be enabled explicitly for this command."
	WATCHER_ENABLED=1 $(PYTHON) -m fa.watcher --once
