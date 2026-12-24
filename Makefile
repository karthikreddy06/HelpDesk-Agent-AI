PYTHON ?= python3
VENV := .venv

.PHONY: install test test-mcp lint init-db ingest api sample-qa compose-config compose-up compose-down compose-logs

install:
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -e '.[phase1,phase2,test]'

test:
	PYTHONPATH=backend $(VENV)/bin/python -m pytest backend/tests -q

test-mcp:
	PYTHONPATH=backend $(VENV)/bin/python -m pytest backend/tests/test_mcp_server.py -q

lint:
	$(VENV)/bin/ruff check backend

init-db:
	@if [ ! -f .env ]; then echo "Copy .env.example to .env and fill it first." >&2; exit 1; fi
	set -a; . ./.env; set +a; PYTHONPATH=backend $(VENV)/bin/python -m scripts.init_db

ingest:
	PYTHONPATH=backend $(VENV)/bin/python -m scripts.ingest_policies

api:
	PYTHONPATH=backend $(VENV)/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# Real 12-question MR5 run: real PostgreSQL, real MCP stdio, real Qdrant, real
# Ollama inference. Requires a running Ollama with the model pulled.
MODEL ?= qwen2.5:0.5b
sample-qa:
	PYTHONPATH=backend $(VENV)/bin/python -m scripts.sample_qa --model $(MODEL) --out docs/SAMPLE_QA_PHASE3.md

compose-config:
	docker compose --env-file .env config

compose-up:
	docker compose --env-file .env up --build -d

compose-down:
	docker compose --env-file .env down

compose-logs:
	docker compose --env-file .env logs -f
