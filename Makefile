# SchoolSync. On a machine with only Python 3.11+ and PostgreSQL 16:
#   make setup migrate seed run   starts the service, and   make test   runs every test.
# Settings come from the environment. A .env file fills in only what the environment doesn't set,
# so `DATABASE_URL=... make test` always wins (see scripts/with_env.py).

PYTHON ?= python3
VENV   := .venv
BIN    := $(VENV)/bin
RUN    := $(BIN)/python scripts/with_env.py

.PHONY: setup migrate seed seed-term2 run test test-unit test-db test-public

setup:       ## create a virtual environment and install dependencies
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --upgrade pip
	$(BIN)/pip install --quiet -r requirements-dev.txt

migrate:     ## create every table the service needs (works on an empty database)
	$(RUN) $(BIN)/alembic upgrade head

seed:        ## load the term 1 raw rows
	$(RUN) $(BIN)/python seed/load_seed.py

seed-term2:  ## load the term 2 raw rows
	$(RUN) $(BIN)/python seed/load_seed.py --term 2

run:         ## start the API on http://localhost:8000
	$(RUN) $(BIN)/uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log

test: test-unit test-db test-public  ## run every test

test-unit:   ## rules as plain functions, no database
	$(BIN)/pytest tests/unit -q

test-db:     ## repositories, builds and the API against a real PostgreSQL (TEST_DATABASE_URL)
	$(RUN) $(BIN)/pytest tests/db -q

test-public: ## the public tests, against the service on BASE_URL (started for you if not running)
	$(RUN) $(BIN)/python scripts/public_tests.py
