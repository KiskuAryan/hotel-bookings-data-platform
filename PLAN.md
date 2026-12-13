# Project Plan: Hotel Bookings Data Platform

A small, production-style data pipeline: raw hotel booking data and daily FX rates land in
S3, get loaded into Snowflake, are transformed with dbt through raw -> staging -> marts
layers, are checked by automated data-quality tests, and run on a schedule with CI,
backed by a runbook for when things break.

## Data sources

1. **Hotel Booking Demand dataset** (~119k bookings, 2 hotels in Portugal, 2015-2017).
   Real quality issues: exact duplicates and no booking ID, negative / extreme ADR,
   0-guest bookings, `"NULL"` strings, arrival date split across 3 columns.
2. **Frankfurter API** (free, no key): daily EUR exchange rates, used to report revenue
   in THB and USD.

The dataset is static, so `ingestion/replay_bookings.py` replays it one arrival day at a
time to simulate a daily feed and demonstrate incremental loading.

## Architecture

```
Kaggle CSV ──► replay script ──┐
                               ├──► S3 (raw/, partitioned by date)
Frankfurter API ──► FX script ─┘          │
                                          ▼ storage integration + COPY INTO
                            Snowflake RAW schema
                                          │ dbt
            ┌─────────────────────────────┼──────────────────────┐
        STAGING (clean, cast,        INTERMEDIATE            MARTS
        rename, flag bad rows)       (dedupe, join FX)       fct_bookings (incremental)
                                                             dim_hotel, dim_date
                                                             agg_daily_revenue_thb
                                                             agg_cancellation_rates
                                          │
            GitHub Actions: CI on each PR + scheduled daily run
```

Stack: Python, AWS S3 + IAM (free tier), Snowflake (trial), dbt Core, GitHub Actions, sqlfluff.

## Phases

- [x] **Phase 0 - Prep (before Snowflake trial):** profile the CSV and list every quality
      issue; repo structure; replay + FX scripts working locally.
- [x] **Phase 1 - Cloud & Snowflake setup:** S3 bucket, IAM role, storage integration,
      external stage, RAW tables, file formats; roles `LOADER` / `TRANSFORMER` /
      `REPORTER`; XS warehouse with 60s auto-suspend. All as SQL in `infra/snowflake/`.
- [x] **Phase 2 - Ingestion:** replay -> S3 -> `COPY INTO`; `pipeline_runs` audit table;
      idempotent loads (re-running a day never duplicates).
- [x] **Phase 3 - dbt transformations:** staging (cast, rename, build `arrival_date`,
      fix `"NULL"`), intermediate (surrogate-key dedupe, FX join with weekend fill),
      marts (incremental `fct_bookings`).
- [x] **Phase 4 - Data quality:** generic tests, custom tests (ADR >= 0, guests > 0, ...),
      source freshness, quarantine table with a reason column.
- [x] **Phase 5 - Automation & CI:** GitHub Actions - sqlfluff + `dbt build` on PRs;
      scheduled daily replay + build.
- [x] **Phase 6 - Documentation:** README + diagram, dbt docs on GitHub Pages,
      `RUNBOOK.md`, `INCIDENTS.md`.
- [x] **Phase 7 - AI reporting:** Gemini daily commercial summary with a number check and
      template fallback; dashboard tables (`rpt_*`) exported daily to Google Sheets for a
      Looker Studio dashboard; read-only `REPORTER_SVC`; Google access via Workload Identity.
- [ ] *Stretch:* Snowpipe, Terraform for S3/IAM/GCP.

## Deliberately not included

Airflow, Kafka, Spark, Kubernetes, big Terraform setups. Small scope, done properly.

## Working rules

- Understand every file before moving to the next phase.
- Commit as you go.
- Log real problems in `INCIDENTS.md` as they happen.
