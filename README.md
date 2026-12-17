# SchoolSync: schema registry and clean-table service

School groups send data in their own shapes, and an AI model suggests what each column means. This service is the
safety layer: it **checks each AI suggestion against the real rows**, **saves approved table designs as numbered,
unchangeable versions**, **builds typed clean tables** that account for every raw row, and **checks whether two tables
can be joined without double-counting**. The API is fixed by [`openapi.yaml`](openapi.yaml).

Stack: Python 3.11+, FastAPI, PostgreSQL 16, psycopg 3, Alembic. No Docker, no other services.

## Run it

You need Python 3.11+ (with `venv`; on Debian/Ubuntu `sudo apt install python3-venv`), PostgreSQL 16, and two empty
databases: one for the service and one the tests may wipe.

```bash
cp .env.example .env          # then edit DATABASE_URL / TEST_DATABASE_URL if yours differ
make setup                    # .venv + dependencies
make migrate                  # create every table (works on an empty database)
make seed                     # load the term 1 raw rows (~371,000)
make run                      # API on http://localhost:8000
```

Settings come from environment variables. `.env` (never committed) only fills in what the environment doesn't set,
so `DATABASE_URL=... make test` always uses the URL you pass.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | (required) | The service's database (also used by `make seed` and the public tests) |
| `TEST_DATABASE_URL` | (required for `make test`) | A database the DB tests wipe and migrate from empty. Must differ from `DATABASE_URL` |
| `BASE_URL` | `http://localhost:8000` | Where the public tests find the service |
| `TENANTS_FILE` | `seed/tenants.json` | API key → school group |
| `LOG_LEVEL` | `INFO` | |
| `BUILD_WORKERS` | `2` | Builds that can run at once |

### Try it

Every request sends a school group's key (from `seed/tenants.json`) in `X-Api-Key`.

```bash
KEY="X-Api-Key: gv_live_7f3a9c51e2"; API=http://localhost:8000/v1/tenants/green_valley

# Check a suggestion: Marks is typed integer but 0.8% of values are "AB", and Roll_No alone repeats.
curl -s -X POST $API/suggestions -H "$KEY" -H "Content-Type: application/json" \
     -d @suggestions/term_1/green_valley_exam_marks.json          # -> needs_review, with the numbers

# A person approves it with fixes: "AB" means empty; the ID is roll number + subject + exam.
curl -s -X POST $API/suggestions/<suggestion_id>/approve -H "$KEY" -H "Content-Type: application/json" \
     -d '{"columns": [{"source_name": "Marks", "empty_values": ["AB"]},
                      {"source_name": "Subject", "part_of_id": true},
                      {"source_name": "Exam", "part_of_id": true}]}'   # -> approved, version 1

curl -s -X POST $API/datasets/exam_marks/builds -H "$KEY" -H "Content-Type: application/json" -d '{"version": 1}'
curl -s $API/jobs/<job_id> -H "$KEY"                                  # status and row counts
curl -s "$API/datasets/exam_marks/rows?version=1&limit=3" -H "$KEY"   # typed clean rows
```

### Switch versions without downtime (the bonus)

Each dataset has one stable place readers use when they don't ask for a version: the **active** version.

```bash
curl -s -X POST $API/datasets/exam_marks/versions/1/activate -H "$KEY"   # builds v1 if needed, then switches
make seed-term2   # term 2 marks include 78.5; then approve the term 2 suggestion (type_widened) as version 2
curl -s -X POST $API/datasets/exam_marks/versions/2/activate -H "$KEY"   # builds v2 aside, checks it, switches
curl -s "$API/datasets/exam_marks/rows?limit=3" -H "$KEY"                # now version 2
curl -s -X POST $API/datasets/exam_marks/versions/2/rollback -H "$KEY"   # back to version 1, in one step
```

Activation is refused (409) if any row the active version loads would be lost, or if the total of any integer or
decimal column both versions share would change. Readers keep seeing the active version until the switch, which
happens in one transaction; no read ever mixes versions.

## Test it

```bash
make test          # all of the below
make test-unit     # the rules as plain functions; no database
make test-db       # repositories, builds and the API against TEST_DATABASE_URL
make test-public   # tests/public against BASE_URL; starts the service for you if nothing is listening
```

The public tests read `DATABASE_URL`, which must be migrated and seeded. To run the term 2 cycle:
`make seed-term2`, then `make test-public` again (term 1 tests skip once term 2 is loaded). To go back to term 1,
recreate the database and run `make migrate seed`.

## How it's built

```
app/
  domain/      the rules as plain functions: casting, checks, change types, decisions, row conversion, joins, activation
  db/          plain SQL (psycopg 3); one module per table group
  services/    use cases: suggestions, reading, builds, joins, activation; each owns its transactions
  api/         HTTP only: tenancy.py (the one place a request's school group is decided), routes.py, deps.py
  worker.py    in-process build worker; job state lives in PostgreSQL
  main.py      app factory, request-ID middleware, JSON logs
migrations/    Alembic, plain SQL (0001 schema, 0002 active versions)
scripts/       with_env.py (.env under the environment, for make), public_tests.py
tests/         unit/ (no database), db/ (real PostgreSQL), public/ (given, unchanged)
docs/          ADR.md (design decisions), REQUIREMENTS.md (each rule in the brief → code → tests), OPENAPI_NOTES.md
```

A request flows: the tenancy middleware (`api/tenancy.py`) resolves the school group from `X-Api-Key` before
anything else (401 if missing or unknown, 404 if it's another group's path, even for a malformed request) → a
handler in `api/routes.py` → a function in `services/` → rules from `domain/` and SQL from `db/`. Errors are `application/problem+json`; every log line is JSON with `request_id` and `tenant`, and every
response carries `X-Request-ID`.

Design choices and what was decided against are in [`docs/ADR.md`](docs/ADR.md).
