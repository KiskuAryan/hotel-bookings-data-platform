# dbt project: `hotel_bookings`

Transforms the raw tables in `RAW` into tested, documented models in `ANALYTICS`.
Runs as role `TRANSFORMER` on warehouse `TRANSFORMING_WH`.

## Layers

| Layer | Schema (prod / dev) | Materialization | Models |
|---|---|---|---|
| Staging | `STAGING` / `DEV_STAGING` | view | `stg_bookings__hotel_bookings`, `stg_fx__eur_rates` |
| Intermediate | `INTERMEDIATE` / `DEV_INTERMEDIATE` | view | `int_bookings_enriched`, `int_fx_rates_daily` |
| Marts | `MARTS` / `DEV_MARTS` | table (fct incremental) | `fct_bookings`, `dim_hotel`, `dim_date`, `agg_daily_hotel_performance`, `agg_monthly_cancellations` |
| Audit | `AUDIT` / `DEV_AUDIT` | table | `quarantine_bookings` |

```
RAW.BOOKINGS.HOTEL_BOOKINGS ─► stg_bookings ─┬─► int_bookings_enriched ─► fct_bookings ─► agg_*
RAW.FX.EUR_RATES ─► stg_fx ─► int_fx_rates_daily ─┘                          dim_hotel, dim_date
                                 stg_bookings ─► quarantine_bookings (rows held back + reason)
```

## Running it

From the repo root, load the connection settings, then run dbt from this folder:

```bash
set -a; source .env; set +a; cd transform
```

```bash
../.venv/bin/dbt deps && ../.venv/bin/dbt run                 # dev: DEV_* schemas
```

```bash
../.venv/bin/dbt build --target prod      # prod: models + 78 tests, in dependency order
```

```bash
../.venv/bin/dbt source freshness         # has the pipeline loaded anything recently?
```

## When a test fails

1. Read the test name in the output: it says which model, column and rule.
2. Look at the failing rows: `select * from ANALYTICS.TEST_FAILURES.<test table>`
   (dev: `DEV_TEST_FAILURES`). Long test names are shortened with a hash; find the table
   with `show tables in schema ANALYTICS.TEST_FAILURES` (non-empty ones failed).
3. Trace a row back to the source line with `_source_file` and `_source_file_row_number`.
4. Decide: bad source data (fix upstream, then re-load the day with
   `pipeline.py bookings --date ...`), a new legitimate value (update the test and docs),
   or a model bug (fix the model). Then `dbt build` again.

Downstream models are skipped while an error-level test fails, so the marts keep serving
the last good data in the meantime.

## Key decisions

- **Nothing is silently dropped.** Every staging row ends up in `fct_bookings` or in
  `quarantine_bookings` with a reason (`negative_adr`, `adr_outlier`, `zero_guests`).
- **Duplicates are flagged, not deleted.** With no booking ID, identical rows can't be
  proven to be errors. `duplicate_count` / `is_first_of_duplicates` let each report choose;
  aggregates expose `bookings_all` and `bookings_distinct`.
- **FX on non-business days** carries the last published rate forward
  (`is_rate_carried_forward`), and never extends past the last published date.
- **Incremental fact.** `fct_bookings` processes only rows loaded since its last run and
  MERGEs on `booking_line_id` (file + row number), so a re-loaded day updates in place.
  Exact duplicates always share an arrival date, so they're always in the same batch and
  the duplicate window stays correct.
- **Dev never touches prod.** `generate_schema_name` prefixes every non-prod schema.
- **Only the marts are readable by `REPORTER`:** SELECT via the `grants` config, schema USAGE via an `on-run-end` hook (prod). Nothing else in ANALYTICS is granted to it.
- **No secrets in `profiles.yml`.** It only reads environment variables.
