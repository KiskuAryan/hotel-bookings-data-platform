# Hotel Bookings Data Platform

A small, production-style data pipeline on **Snowflake + dbt + AWS S3**, using real hotel
booking data and daily exchange rates to report revenue in THB and USD.

> Status: **Phase 5 complete** (CI on every pull request, scheduled daily pipeline on GitHub Actions). See [PLAN.md](PLAN.md).

## How data flows today

```
hotel_bookings.csv ──► replay (1 arrival day) ──► header check ──► S3 bookings/arrival_date=D/
Frankfurter API ─────► validate response ───────────────────────► S3 fx_rates/
                                                                       │
                       BEGIN; DELETE rows from this file; COPY INTO; row-count check; COMMIT
                                                                       ▼
                       Snowflake RAW.BOOKINGS.HOTEL_BOOKINGS / RAW.FX.EUR_RATES
                       every run logged in RAW.OPS.PIPELINE_RUNS (running → success | failed)
```

## Automation (GitHub Actions)

| Workflow | When | What |
|---|---|---|
| [CI](.github/workflows/ci.yml) | every pull request | unit tests, sqlfluff lint, `dbt build` + 68 tests in throwaway `CI_PR_<n>` schemas (dropped afterwards) |
| [Daily pipeline](.github/workflows/daily.yml) | 01:00 UTC daily, or manually | load the next day into RAW, `dbt build` prod, source freshness |

Credentials are least-privilege and mostly short-lived:
- **AWS:** GitHub OIDC → role `github-actions-landing-writer`, which can only upload to the
  landing prefixes and only be assumed from this repo's `main` branch. No AWS keys in GitHub.
- **Snowflake:** service users `LOADER_SVC` (role `LOADER`) and `DBT_SVC` (role `TRANSFORMER`),
  key-pair only, each holding exactly one role. Keys are GitHub secrets.

## Repository layout

```
ingestion/
  pipeline.py            # the loader: S3 upload, idempotent COPY INTO, run log
  replay_bookings.py     # cuts the static CSV into one daily extract per arrival date
  fetch_fx_rates.py      # pulls EUR->THB/USD rates from the Frankfurter API (raw JSON)
exploration/
  profile_bookings.py    # profiles the raw CSV -> docs/data_profile.md
docs/
  data_profile.md            # generated profile of the raw data
  data_quality_findings.md   # every issue found, and how/where it is handled
transform/               # dbt project: staging, intermediate, marts, audit (see transform/README.md)
infra/                   # Snowflake SQL, AWS IAM policies, setup guide (Phase 1)
ops/monitoring.sql       # pipeline health checks: failures, gaps, reconciliation, volume
.github/workflows/       # CI on pull requests, daily scheduled pipeline
tests_python/            # unit tests for the ingestion code (pytest)
INCIDENTS.md             # real problems hit while building, and their fixes
```

## Getting started

Requires Python 3.10+, a Snowflake account and an S3 bucket set up per [infra/README.md](infra/README.md).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cp .env.example .env      # then fill in your bucket and Snowflake connection name
```

Get the dataset (Hotel Booking Demand, Antonio, Almeida & Nunes, 2019):

```bash
curl -fsSL -o data/raw/hotel_bookings.csv https://raw.githubusercontent.com/rfordatascience/tidytuesday/master/data/2020/2020-02-11/hotels.csv
```

### Run the pipeline

```bash
.venv/bin/python ingestion/pipeline.py fx --start 2015-07-01 --end 2017-08-31
```

```bash
.venv/bin/python ingestion/pipeline.py bookings --next          # day after the last successful load
```

```bash
.venv/bin/python ingestion/pipeline.py bookings --date 2015-07-01   # (re)load one day
```

```bash
.venv/bin/python ingestion/pipeline.py bookings --start 2015-07-01 --end 2015-07-31 --continue-on-error
```

The exit code is non-zero if any day failed, so a scheduler can alert on it.

### Explore without Snowflake

```bash
python3 exploration/profile_bookings.py                              # data profile
python3 ingestion/replay_bookings.py --start 2015-07-01 --end 2015-07-07   # local daily files only
```

## Key design decisions

- **Raw stays raw.** Source data is loaded unchanged (all columns as text, plus file name,
  row number and load time). Cleaning happens in dbt, where it is visible and tested.
- **Idempotent loads.** Each run deletes the rows previously loaded from the same file and
  re-copies it in one transaction. Re-running a day replaces it, never duplicates it, and a
  failed run leaves the table as it was.
- **Reconciliation.** Rows loaded must equal rows in the file, or the run is rolled back.
- **Schema contract.** The file header must match the expected 32 columns before loading
  (Snowflake doesn't enforce this for COPY with a SELECT; see INCIDENTS.md).
- **State in the warehouse.** `--next` reads the last successful day from `PIPELINE_RUNS`,
  so the job is stateless and can run anywhere (CI in Phase 5).
- **Least privilege.** The loader runs as role `LOADER`, which can only touch `RAW`.
- **Replay by arrival date.** The source has no ingestion timestamp, so each arrival date
  is treated as one daily extract (like a daily check-in feed).
