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
../.venv/bin/dbt run --target prod                            # prod: STAGING, MARTS, ...
```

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
- **Marts are granted to `REPORTER`** (read-only) via the `grants` config.
- **No secrets in `profiles.yml`.** It only reads environment variables.
