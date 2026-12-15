# ADR 001: Storing versions and clean tables, and building them

**Status:** accepted. **Context:** versions must never change; clean tables must never appear half-built and must
coexist across versions; 250,000 rows must build in under 60 s; names from school files must never reach SQL.
One PostgreSQL, no other services.

## Decisions

1. **One set of casting rules, in Python, shared by checks and builds** (`domain/casting.py`), so "passed the check"
   and "loaded" can't disagree. The rules are plain, unit-tested functions.
2. **Builds stream, convert, `COPY`, then finish in set-based SQL.** A server-side cursor streams raw rows; each is
   converted in Python and `COPY`-ed into a temp staging table. Then SQL over the whole set: `row_number()` marks
   repeated IDs, `INSERT … SELECT` fills the clean table, rejections expand into `rejected_values`. 250,000 rows ≈ 4–5 s.
3. **One table per build, `clean.b_<job id>`, one column per `meaning`.** Table names come from IDs we generate, column
   names from the fixed `meaning` list; source names are only bound parameters (`row_data ->> %s`). Integers are
   `numeric`, so no valid value overflows.
4. **Publishing is a pointer switch inside the build's transaction.** The table, its rejected values and the
   `published_builds` row commit together, so readers see the old complete build or the new one. A rebuild moves the
   pointer (no duplicates); each version has its own pointer (versions coexist). Replaced tables are dropped after a
   grace period so in-flight readers can finish.
5. **Versions are insert-only:** a per-dataset advisory lock, compare with the latest, insert, all in one transaction.
   A trigger rejects `UPDATE`/`DELETE`. A design excludes `confidence` and is compared by `source_name`.
6. **Tenancy is decided once,** in a router-level dependency (`api/deps.py`); repository functions take the tenant
   and filter by it. Another group's path is 404.
7. **Builds run on an in-process thread pool with job state in PostgreSQL.** Jobs a crash left running are marked
   failed at startup.

## Decided against

- **Casting in SQL:** faster at huge sizes, but a second copy of the rules to keep identical to the checks.
- **One clean table per dataset with a `version` column:** rebuilds would rewrite live rows and every query would need
  a version filter; per-build tables make the atomic switch trivial.
- **Tables named after tenant/dataset:** turns client text into identifiers.
- **An external queue:** ruled out by the brief, and unnecessary for one instance.

## At 50 school groups and 10× bigger files

- Separate worker processes claiming jobs with `SELECT … FOR UPDATE SKIP LOCKED`, with leases instead of
  "fail on startup", so API and workers scale independently.
- Checks compute counts in SQL or stream in chunks instead of loading a dataset's columns into memory.
- Partition `raw_records` by tenant; give each tenant its own schema, with row-level security as a second guard.
- Drop builds of versions nobody reads, so table count tracks live versions, not history.
