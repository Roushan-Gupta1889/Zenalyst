# What I'd change in openapi.yaml

The service implements the spec as given; these are changes I'd propose, not ones I made.

1. **Define `left_rows` / `right_rows` in the join check.** It isn't said whether they count every row or only rows
   with a non-empty join value. I count every row (the empty ones still exist in the table); `match_rate` already
   uses only non-empty values.
2. **Give `Job` real progress.** The brief says `GET /jobs/{id}` "shows progress", but the schema only has the
   status and final counts. A `rows_processed` field (or `progress` 0–1) would let a dashboard show a bar for long builds.
3. **Make builds idempotent.** Two identical `POST /builds` start two jobs. An `Idempotency-Key` header, or returning
   the running job for the same version, would stop accidental double builds.
4. **Make the `approve` body optional.** Approving without changes still needs `{}`; an absent body could mean
   "approve as is".
5. **Say what happens above `limit` maximum.** I return 422 for `limit > 1000`; clamping to 1000 is the other common
   choice, and the spec should pick one.
6. **Publish the problem `type` codes.** Clients branch on them (`not_built`, `checks_failed`, `already_approved`,
   `tenant_mismatch`, …); listing them in the spec makes them part of the contract.
7. **State the range of `integer`.** The casting rules allow any number of digits. I store integers as `numeric` so
   none overflow; if dashboards need `bigint`, the spec should say values outside it fail to convert.
8. **Add `required` to `sample_rows` items** (`source_file`, `source_row`), like every other object in the spec.
