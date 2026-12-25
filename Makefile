# Run without Docker: `make setup` once, then `make api` and `make web` in two terminals.
PY ?= python3
VENV ?= .venv

.PHONY: setup api web test docker

setup:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -r api/requirements-dev.txt -e engine
	cd web && npm ci

api:
	cd api && ../$(VENV)/bin/uvicorn app.main:app --port 8000

web:
	cd web && npm run dev

test:
	cd api && ../$(VENV)/bin/pytest -q
	cd engine && ../$(VENV)/bin/pytest -q
	cd web && npm run typecheck

docker:
	docker compose up --build
