PYTHON ?= .venv/bin/python

.PHONY: api web demo-api prototype build-web e2e types bootstrap db-up db-wait up migrate health run test test-unit test-integration check golden-check golden-manifest golden-manifest-update ingest ingest-sp500 watch-ingestion watch-once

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
	$(PYTHON) -m uvicorn api.main:app --port 8530

api:
	$(PYTHON) -m uvicorn api.main:app --reload --port 8530

demo-api:
	APP_MODE=demo $(PYTHON) -m uvicorn api.main:app --port 8530

# The original full-scope design remains reviewable beside the implemented app.
prototype:
	$(PYTHON) -m http.server 8590 --bind 127.0.0.1 --directory docs/prototype

web:
	cd web && npm run dev

build-web:
	cd web && npm ci && npm run build

# Playwright against the demo API serving the built app; needs `npm run e2e:install` once.
e2e:
	cd web && npm run build && PYTHON=$(PYTHON) npm run e2e

types:
	$(PYTHON) -m api.openapi > web/openapi.json && cd web && npm run types

test: test-unit test-integration

test-unit:
	$(PYTHON) -m pytest tests --ignore=tests/integration -q

test-integration:
	$(PYTHON) -m pytest tests/integration -q

golden-check:
	$(PYTHON) scripts/check_golden_ids.py

# Fails if any eval dataset differs from eval/golden_manifest.json (sha256 + rows).
golden-manifest:
	$(PYTHON) scripts/update_golden_manifest.py --check

# Deliberate rewrite after reviewing a dataset change; commit data and manifest together.
golden-manifest-update:
	$(PYTHON) scripts/update_golden_manifest.py

check: golden-check golden-manifest test
	$(PYTHON) -m compileall -q api fa eval tests scripts
	$(PYTHON) -m pip check

ingest:
	@test -n "$(TICKER)" || (echo "Usage: make ingest TICKER=AAPL [SINCE=YYYY-MM-DD] [LIMIT=4]"; exit 2)
	$(PYTHON) scripts/ingest_ticker.py --ticker "$(TICKER)" $(if $(SINCE),--since "$(SINCE)",) $(if $(LIMIT),--limit "$(LIMIT)",)

ingest-sp500:
	$(PYTHON) scripts/ingest_sp500.py $(if $(SINCE),--since "$(SINCE)",) $(if $(COMPANY_LIMIT),--company-limit "$(COMPANY_LIMIT)",) $(if $(LIMIT),--filing-limit "$(LIMIT)",) $(if $(DRY_RUN),--dry-run,)

watch-ingestion:
	$(PYTHON) scripts/watch_ingestion_progress.py

watch-once:
	@echo "Operator-only: the watcher must be enabled explicitly for this command."
	WATCHER_ENABLED=1 $(PYTHON) -m fa.watcher --once
