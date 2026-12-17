# What the brief asks for, and where it is

Every rule from the assignment brief (the PDF), the code that implements it and the tests that prove it.
Status: **done**, **partial** or **not started**. Unit tests (`tests/unit`) need no database; DB tests (`tests/db`)
run against `TEST_DATABASE_URL`; public tests (`tests/public`) run against the running service.

## 04 · Endpoints (openapi.yaml)

| Endpoint | Code | Tests | Status |
|---|---|---|---|
| `POST /suggestions` | `services/suggestions.py::submit` | `tests/db/test_suggestions_and_versions.py`, public | done |
| `GET /suggestions/{id}` | `services/suggestions.py::get` | `test_approval_with_fixes_saves_version_one` | done |
| `POST /suggestions/{id}/approve` | `services/suggestions.py::approve` | `test_approval_*`, public `test_approve_*` | done |
| `GET /datasets/{d}/versions`, `/versions/{n}` | `services/reading.py::list_versions`, `get_version` | `test_change_types_and_changes_that_need_a_person` | done |
| `POST /datasets/{d}/builds`, `GET /jobs/{id}` | `services/builds.py`, `app/worker.py` | `tests/db/test_builds_and_joins.py`, public | done |
| `GET /datasets/{d}/rows` | `services/reading.py::rows` | `test_clean_rows_are_typed`, `test_rows_page_with_an_opaque_cursor` | done |
| `GET /datasets/{d}/rejected` | `services/reading.py::rejected` | `test_every_row_is_counted_and_every_bad_value_listed` | done |
| `POST /joins/check` | `services/joins.py`, `db/clean_tables.py::join_stats` | `test_*join*` | done |
| `POST .../activate`, `.../rollback` (bonus) | `services/activation.py` | `tests/db/test_activation.py`, `test_activation_concurrency.py` | done |

## 04 · The rules

| # | Rule | Code | Tests | Status |
|---|---|---|---|---|
| 1 | Cast failures ≤ 0.1% pass; every failure recorded | `domain/checks.py::check_type_cast` | unit `test_date_format_that_fits_most_rows…`, `…more_than_one_in_a_thousand_fails`, `test_a_type_too_many_values…` | done |
| 2 | Leading-zero IDs as numbers never auto-approved | `domain/checks.py::check_leading_zeros` | unit `test_id_with_leading_zeros…`; public `test_gv_students_leading_zeros…` | done |
| 3 | Date format under the 0.1% rule; flag day/month ambiguity | `domain/casting.py::parse_date`, `domain/checks.py::check_date_ambiguous` | unit `test_parse_date`, `test_ambiguous_dates_*`; public `test_sunrise_exam_marks_ambiguous…` | done |
| 4 | "Can't be empty" has no empty values | `domain/checks.py::check_not_empty` | unit `test_not_empty_counts_missing_blank_and_empty_values` | done |
| 5 | ID columns unique together and never empty | `domain/checks.py::check_id_not_empty`, `check_id_unique` | unit `test_an_id_that_repeats…`, `test_empty_ids_…` | done |
| 6 | Always report the numbers and rows | `domain/checks.py::CheckResult` (`checked`, `failed`, `failure_rate`, `sample_rows`) | unit `test_sample_rows_are_the_ten_lowest`, `test_result_shape_matches_the_api` | done |
| 7 | Versions 1, 2, 3…, never changed | `services/suggestions.py::_next_version`, `db/versions.py::lock_dataset`, trigger in `migrations/versions/0001_initial_schema.py` | DB `test_versions_can_never_be_changed` | done |
| 8 | Same design twice: no new version | `domain/versioning.py::classify_change` (None = identical) | unit `test_identical_design_is_no_change…`; DB `test_same_design_twice…`; public | done |
| 9 | Each version says what changed | `domain/versioning.py::classify_change` (a rename must be identical apart from its name, else `other`) | unit `tests/unit/test_versioning.py` (incl. `test_rename_that_also_changes_a_constraint_is_other`); DB `test_rename_that_loosens_a_constraint_needs_a_person`; public `test_version_change_types` | done |
| 10 | Removing a required column or changing the ID needs a person | `domain/versioning.py::needs_person` | unit `test_removing_a_column_that_cant_be_empty…`, `test_changing_the_id…`; public term 2 | done |
| 11 | received = loaded + rejected | `domain/rows.py::convert_row`, `db/clean_tables.py::finish_build`, check in `services/builds.py::_build` | DB `test_every_row_is_counted…`; public `test_gv_attendance_build_counts_every_row` | done |
| 12 | Building twice doesn't duplicate | one table per build + `db/builds.py::publish` (per-version lock, so concurrent builds can't leak a table) | DB `test_building_twice_replaces…`, `test_concurrent_publishes_supersede_instead_of_leaking`; public `test_build_twice_does_not_duplicate` | done |
| 13 | Versions' clean tables side by side | `clean.b_<job id>` per build, `published_builds` per version | DB `test_versions_are_readable_side_by_side` | done |
| 14 | Green Valley attendance (250,000 rows) under 60 s | COPY + set-based SQL (`services/builds.py`, `db/clean_tables.py`) | public `test_gv_attendance_build_counts_every_row` (measured **≈ 4–5 s** on a laptop) | done |
| 15 | Joins decided from the data, not names | `db/clean_tables.py::join_stats` | DB `test_join_errors` (joins `subject` to `student_id` by data) | done |
| 16 | A join that double-counts is never safe | `domain/joins.py::assess_join` | unit `test_double_counting_is_never_safe`; public `test_gv_marks_to_students_would_double_count` | done |
| 17 | Another group's data is 404, never 403 | `api/tenancy.py::authorize`, run as middleware before routing and validation | unit `test_tenancy.py`; DB `tests/db/test_isolation_and_safety.py` (incl. `test_key_and_tenant_are_checked_before_the_request_is_validated`); public `test_other_school_groups_data_is_404` | done |
| 18 | Errors are `application/problem+json`, actionable | `app/errors.py` | DB `test_invalid_suggestions_are_422_problems`, `test_unknown_routes_are_problems_too` | done |

## 05 · Engineering standards

| Area | How | Status |
|---|---|---|
| Structure | `app/api` (HTTP) → `app/services` (use cases, transactions) → `app/db` (SQL) ; rules in `app/domain` are plain functions | done |
| Database | Alembic migration in plain SQL, works on an empty DB (DB tests migrate from empty each run). Saving a version is one transaction under a per-dataset lock. Builds fill a new table inside one transaction and switch `published_builds` in the same transaction | done |
| Names from client data | Source names only as bound parameters; identifiers only from job IDs and the fixed `meaning` list, via `sql.Identifier`; NUL refused. Tests: DB `test_hostile_column_names_do_no_harm`, `test_hostile_dataset_names_in_paths_find_nothing`, `test_nul_characters_…` | done |
| Speed | COPY into staging, then `INSERT … SELECT`; primary key on `seq` for paging | done |
| Robustness | `tests/db/test_robustness.py`: every tenant route 401/404 (routes read from the app's OpenAPI); failed builds never published, no leaked table; sanitised 500s; pagination boundaries and tampered cursors; join boundaries (exact 95%, unmatched duplicates, self-join); concurrent saves, approvals, builds and activations through a real server; migrating twice is a no-op; a missing database fails fast with a clear message | done |
| Same results on any machine | Row order (`source_file`, `source_row`) and rejected-value order sort by byte order (`COLLATE "C"`), not the database locale. DB `test_rows_are_in_source_file_byte_order_on_any_locale` (also run against an `en-US` database) | done |
| Keeping groups apart | One middleware (`api/tenancy.py`) for every `/v1/tenants/{tenant}` path; every query filters by tenant | done |
| Tests | `make test` = unit + DB + public | done |
| Errors and logs | problem+json everywhere; JSON logs with `request_id` and `tenant` (`app/logging_setup.py`); `X-Request-ID` echoed; no stack traces in responses | done |
| Setup | `make setup migrate seed run`; settings from the environment, `.env` only fills gaps (`scripts/with_env.py`, unit `test_env_file.py`); no Docker | done |
| Documentation | `README.md`, `docs/ADR.md` (one page), `docs/OPENAPI_NOTES.md`; PR description on the pull request | done |

## 06 · Bonus: switch versions without downtime

| # | Requirement | Code | Tests | Status |
|---|---|---|---|---|
| 1 | One stable read place per dataset; `activate` builds the version if needed while readers stay on the old one | `migrations/versions/0002_active_versions.py`, `domain/activation.py::view_name`, `services/activation.py::activate`, `services/builds.py::build_now` | DB `test_activate_builds_when_needed_and_readers_follow_the_active_version` | done |
| 2 | The switch is atomic; no reader sees a mix or a half-built table | `db/clean_tables.py::point_view` (`CREATE OR REPLACE VIEW` in the activation transaction), `read_view` (one statement per page) | DB `test_reads_never_fail_or_mix_versions_during_activate_and_rollback` (4 readers, real server) | done |
| 3 | Refused if rows would be lost or totals would change | `db/clean_tables.py::lost_rows`, `totals`; `domain/activation.py::refusal_reasons` | unit `test_activation_rules.py`; DB `test_activation_is_refused_when_rows_would_be_lost`, `…when_a_total_would_change`, `test_widening_integers_to_decimals_keeps_totals_and_activates` | done |
| 4 | `rollback` switches back just as safely | `services/activation.py::rollback` (activation history as a stack) | DB `test_rollback`, concurrency test | done |
| – | Before the first activation, readers see the highest built version; activating pins it first, so building the new version can't move readers and rollback can return to it | `services/activation.py::_pin_what_readers_see` | DB `test_first_activation_keeps_what_readers_saw_so_rollback_returns_to_it`, `test_a_refused_first_activation_leaves_readers_where_they_were` | done |
| – | Reads default to the active version | `services/reading.py::rows`, `resolve_version` (also used by joins) | DB `test_activate_builds_when_needed…`, `test_joins_default_to_the_active_version` | done |
| – | Rebuilding the active version keeps readers on it | `services/builds.py::_follow_if_active`; cleanup skips tables a view reads | DB `test_rebuilding_the_active_version_keeps_readers_on_it` | done |
