# ADR 001: Storing versions and clean tables, building and switching them

**Status:** accepted. **Context:** versions must never change; clean tables must never appear half-built and must
coexist across versions; 250,000 rows must build in under 60 s; readers must switch versions without errors or mixed
answers; names from school files must never reach SQL. One PostgreSQL, no other services.

## Decisions

1. **One set of casting rules, in Python, shared by checks and builds** (`domain/casting.py`), so "passed the check"
   and "loaded" can't disagree. The rules are plain, unit-tested functions.
2. **Builds stream, convert, `COPY`, then finish in set-based SQL.** Raw rows stream through a server-side cursor,
   are converted in Python and `COPY`-ed into a temp table; `row_number()` marks repeated IDs and `INSERT … SELECT`
   fills the clean table. 250,000 rows ≈ 4–5 s.
3. **One table per build, `clean.b_<job id>`, one column per `meaning`.** Identifiers come only from our IDs and the
   fixed `meaning` list; source names are bound parameters. Integers are `numeric`, so no valid value overflows.
4. **Publishing is a pointer switch inside the build's transaction** (`published_builds`, under a per-version lock):
   readers see the old complete build or the new one. Rebuilds move the pointer; versions keep their own. Replaced
   tables are dropped after a grace period, never while an active view reads them.
5. **Versions are insert-only**: per-dataset lock, compare with the latest, insert, one transaction; a trigger blocks
   changes. A design excludes `confidence`; a rename must be identical apart from its name.
6. **Tenancy is decided once, in middleware,** before routing and validation: 401/404 come before any 422.
7. **Active versions read through one stable view per dataset**, `clean.a_<hash of tenant/dataset>` (a hash, so no
   client text and no 63-byte truncation). The view's columns never change (the row is one `jsonb`), so
   `CREATE OR REPLACE VIEW` switches it inside the activation transaction; one page is one statement, one version.
   Activation builds aside first, then checks under a per-dataset lock: no row the active build loads may be lost,
   no shared numeric total may change (rows matched by `source_file, source_row`, since re-sent files get new IDs).
   History is a stack, so rollback returns to the previously active version.
8. **Builds run on an in-process thread pool with job state in PostgreSQL**; jobs a crash left running are failed at
   startup.

## Decided against

- **Casting in SQL:** faster at huge sizes, but a second copy of the rules to keep identical to the checks.
- **One table per dataset with a `version` column:** rebuilds would rewrite live rows; no cheap atomic switch.
- **Swapping tables with `ALTER TABLE … RENAME`:** needs exclusive locks on the live table and breaks open readers.
- **An external queue:** ruled out by the brief, and unnecessary for one instance.

## At 50 school groups and 10× bigger files

Worker processes claiming jobs with `SELECT … FOR UPDATE SKIP LOCKED` and leases; checks computed in SQL or chunks
instead of whole columns in memory; `raw_records` partitioned by tenant; a schema per tenant with row-level security
as a second guard; builds of versions nobody reads dropped, so table count tracks live versions.
