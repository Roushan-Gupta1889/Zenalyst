# What I'd change in openapi.yaml

The service implements the spec as given; these are changes I'd propose, not ones I made.

1. **Define `left_rows` / `right_rows` in the join check.** It isn't said whether they count every row or only rows
   with a non-empty join value. I count every row (the empty ones still exist in the table); `match_rate` already
   uses only non-empty values.
2. **Give `Job` real progress.** The brief says `GET /jobs/{id}` "shows progress", but the schema only has the
   status and final counts. A `rows_processed` field (or `progress` 0–1) would let a dashboard show a bar for long builds.
3. **Make builds idempotent.** Two identical `POST /builds` start two jobs. An `Idempotency-Key` header, or returning
   the running job for the same version, would stop accidental double builds.
4. **Make the `approve` body optional.** The spec marks it required, but approving without changes is common; the
   service already treats a missing body as "approve as it is", and the spec should say so.
5. **Say what happens above `limit` maximum.** I return 422 for `limit > 1000`; clamping to 1000 is the other common
   choice, and the spec should pick one.
6. **Publish the problem `type` codes.** Clients branch on them (`not_built`, `checks_failed`, `already_approved`,
   `tenant_mismatch`, …); listing them in the spec makes them part of the contract.
7. **State the range of `integer`.** The casting rules allow any number of digits. I store integers as `numeric` so
   none overflow; if dashboards need `bigint`, the spec should say values outside it fail to convert.
8. **Add `required` to `sample_rows` items** (`source_file`, `source_row`), like every other object in the spec.
9. **Return the activation checks.** A refused activation is a 409 with the reasons in `detail`; a structured
   `checks` field (rows lost, each total before and after) would let a UI show exactly what would change.
10. **Define "the one active before it" for rollback.** I treat activations as a stack: rolling back twice goes back
    two activations. The spec could also mean only one step of undo.
11. **Say what "active" means before the first activation.** I treat the version readers see by default (the
    highest built) as active at that moment, so rolling back the first activation returns to it.
12. **Name the sort order.** "Ordered by source_file" depends on the database locale (`test.csv` vs `Test.csv` vs
    `test2.csv`); I use byte order so results are the same everywhere.
13. **Let a cursor pin its version.** A cursor from the default (active) read pages through whatever is active at
    each request; carrying the version in the cursor would keep a multi-page read on one version across a switch.
