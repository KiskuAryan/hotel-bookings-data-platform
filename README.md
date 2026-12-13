# Hotel Bookings Data Platform

A small, production-style data pipeline on **Snowflake + dbt + AWS S3**, using real hotel
booking data and daily exchange rates to report revenue in THB and USD. Each morning,
**Gemini writes the commercial summary** (every number checked against the warehouse) and a
**Looker Studio dashboard** refreshes from the tested marts, so no one builds the daily report by hand.

> Status: **complete** (Phases 0–6, see [PLAN.md](PLAN.md)). Runs every day on GitHub Actions.
>
> **[▶ Watch the 6-minute demo](https://github.com/KiskuAryan/hotel-bookings-data-platform/releases/download/v1.0/hotel-bookings-demo.mp4)**
> · [dbt docs site](https://kiskuaryan.github.io/hotel-bookings-data-platform/) (lineage, columns, tests)
> · [RUNBOOK.md](RUNBOOK.md) (operating it) · [INCIDENTS.md](INCIDENTS.md) (what broke and why)
> · [data quality findings](docs/data_quality_findings.md)

## Architecture

```mermaid
flowchart LR
    subgraph sources[Sources]
        CSV[hotel_bookings.csv<br/>119k bookings, 2015–2017]
        API[Frankfurter API<br/>EUR→THB/USD rates]
    end

    subgraph gha[GitHub Actions · daily 01:00 UTC]
        PIPE[pipeline.py<br/>replay 1 arrival day<br/>header contract check]
    end

    subgraph aws[AWS S3 · ap-southeast-2]
        LAND[(landing bucket<br/>bookings/arrival_date=D/<br/>fx_rates/)]
    end

    subgraph sf[Snowflake]
        RAW[(RAW<br/>BOOKINGS · FX · OPS.PIPELINE_RUNS)]
        STG[staging views]
        INT[intermediate<br/>dedup flags · FX carry-forward]
        MARTS[(MARTS<br/>fct_bookings · dim_hotel · dim_date<br/>agg_daily · agg_monthly · rpt_* dashboard tables)]
        QUAR[(AUDIT<br/>quarantine_bookings)]
        TF[(TEST_FAILURES)]
    end

    CSV --> PIPE
    API --> PIPE
    PIPE -- "OIDC role, upload only" --> LAND
    LAND -- "COPY INTO (idempotent, 1 txn)<br/>as LOADER_SVC" --> RAW
    RAW --> STG --> INT --> MARTS
    STG --> QUAR
    MARTS -. 78 dbt tests .-> TF

    subgraph report[GitHub Actions · report job, after dbt]
        SUM[daily_summary.py<br/>facts in SQL → Gemini draft<br/>→ number check]
        EXP[export_to_sheets.py]
    end

    MARTS -- "REPORTER_SVC, read-only" --> SUM
    MARTS -- "REPORTER_SVC, read-only" --> EXP
    SUM <-- "aggregates only" --> GEM[Gemini API]
    SUM --> EXP
    SUM -. optional .-> CHAT[Google Chat / Slack]
    EXP -- "OIDC → Workload Identity" --> SHEET[(Google Sheet)]
    SHEET --> LS[Looker Studio dashboard]
```

**One daily run:** take the next arrival day → check the file header against the 32-column
contract → upload to S3 → in one transaction delete that file's old rows, `COPY INTO`, check
the row count, commit → log the run in `PIPELINE_RUNS` → `dbt build` (models and tests in
dependency order; a failing test stops the models downstream of it) → source freshness →
Gemini daily summary → dashboard data refreshed in Google Sheets.

## By the numbers

| | |
|---|---|
| Bookings loaded | 109,656 raw rows across 734 arrival days (Jul 2015 → Jul 2017, +1 day each run) |
| In the fact table | 109,479; the other **177 are quarantined with a reason**, none dropped silently |
| dbt | 13 models, **78 tests** (incl. 5 custom SQL tests), failing rows stored for debugging |
| Pipeline runs logged | 746, including 2 failures triggered on purpose (an extra column, a broken file), neither left partial data |
| Incidents written up | 8 real problems, each with root cause and prevention ([INCIDENTS.md](INCIDENTS.md)) |
| CI | every PR: pytest, sqlfluff, full `dbt build` in throwaway schemas |

## Automation (GitHub Actions)

| Workflow | When | What |
|---|---|---|
| [CI](.github/workflows/ci.yml) | every pull request | unit tests, sqlfluff lint, `dbt build` + 78 tests in throwaway `CI_PR_<n>` schemas (dropped afterwards) |
| [Daily pipeline](.github/workflows/daily.yml) | 01:00 UTC daily, or manually | load the next day into RAW, `dbt build` prod, source freshness; then the `report` job: Gemini summary, Sheets export for the dashboard |
| [dbt docs](.github/workflows/docs.yml) | dbt changes merged to `main` | build the docs site (lineage, columns, tests) from prod, publish to GitHub Pages |

Credentials are least-privilege and mostly short-lived:
- **AWS:** GitHub OIDC → role `github-actions-landing-writer`, which can only upload to the
  landing prefixes and only be assumed from this repo's `main` branch. No AWS keys in GitHub.
- **Snowflake:** service users `LOADER_SVC` (role `LOADER`), `DBT_SVC` (role `TRANSFORMER`) and
  `REPORTER_SVC` (role `REPORTER`, read-only on the marts), key-pair only, each holding exactly
  one role. Keys are GitHub secrets.
- **Google:** GitHub OIDC → Workload Identity Federation → a service account whose only access
  is the one Sheet shared with it. No Google key file in GitHub.

## AI daily summary and dashboard

**Gemini daily summary** ([reporting/daily_summary.py](reporting/daily_summary.py)) replaces
the manual morning note:

1. **Facts in SQL, not in the model.** The latest arrival day, the same weekday last week and
   the 28-day average, per hotel and in total, plus the market segments whose revenue moved
   most. All totals, rates and % changes are computed in code.
2. **Gemini drafts** a headline, 2–3 drivers and one thing to watch, as structured JSON.
3. **Every number is checked.** Each number in the draft must appear in the fact sheet
   (rounding allowed). A draft with an invented or miscalculated figure goes back once with
   the bad numbers listed; if it fails again, a plain template note is published instead.
4. **Delivered** to the run's summary page, an optional Google Chat / Slack webhook, and the
   dashboard. Gemini being down or wrong never fails the job or publishes a wrong number.

Only aggregates are sent to Gemini, never booking rows. Example (template fallback, real data):

> **Daily commercial summary: arrivals on Wed 05 Jul 2017**
> Room revenue THB 1,110,674 (-32.0% vs last Wednesday) from 138 arrivals, 49.3% cancelled.
> - City Hotel: THB 596,294 (-46.4%), ADR THB 4,848, cancellation rate 54.1%.
> - Resort Hotel: THB 514,380 (-1.3%), ADR THB 5,144, cancellation rate 37.5%.
>
> **Watch:** Biggest segment move: Groups, THB -167,467 vs last week.

**Looker Studio dashboard** ([docs/dashboard.md](docs/dashboard.md)): three pages (commercial
overview with the AI note, channels and segments, cancellations and source markets) on a
Google Sheet that [reporting/export_to_sheets.py](reporting/export_to_sheets.py) refreshes
daily from the dbt `rpt_*` tables. The tables hold only counts and sums, so every rate is
`SUM(x) / SUM(y)` in the dashboard and stays correct at any level of aggregation, and a dbt
test checks that each dashboard table adds up to `fct_bookings`.

Setup (Snowflake user, Gemini key, Google Workload Identity, the Sheet): [infra/gcp/README.md](infra/gcp/README.md).

## Repository layout

```
ingestion/
  pipeline.py            # the loader: S3 upload, idempotent COPY INTO, run log
  replay_bookings.py     # cuts the static CSV into one daily extract per arrival date
  fetch_fx_rates.py      # pulls EUR->THB/USD rates from the Frankfurter API (raw JSON)
reporting/
  daily_summary.py       # Gemini daily summary: facts in SQL, draft, number check, deliver
  export_to_sheets.py    # dashboard tables -> Google Sheet (Looker Studio's data source)
exploration/
  profile_bookings.py    # profiles the raw CSV -> docs/data_profile.md
docs/
  data_profile.md            # generated profile of the raw data
  data_quality_findings.md   # every issue found, and how/where it is handled
  dashboard.md               # Looker Studio dashboard: data sources, calculated fields, pages
transform/               # dbt project: staging, intermediate, marts (+ rpt_* dashboard tables), audit
infra/                   # Snowflake SQL, AWS IAM policies, setup guide; gcp/ for Gemini + Sheets
ops/monitoring.sql       # pipeline health checks: failures, gaps, reconciliation, volume
.github/workflows/       # CI on pull requests, daily pipeline, dbt docs site
tests_python/            # unit tests for ingestion and reporting (pytest, no cloud access needed)
INCIDENTS.md             # real problems hit while building, and their fixes
RUNBOOK.md               # how to operate it: daily checks, failures, backfills, key rotation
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
  so the job is stateless and runs anywhere (it runs on GitHub Actions).
- **Least privilege.** Separate single-role service users for loading (`LOADER`, only `RAW`)
  and transforming (`TRANSFORMER`); dashboards get read-only `REPORTER` on the marts.
- **Replay by arrival date.** The source has no ingestion timestamp, so each arrival date
  is treated as one daily extract (like a daily check-in feed).
- **The model writes, code calculates.** Gemini only turns a fact sheet into prose; every
  figure is computed in SQL/Python and every number in its draft is checked before it is
  published. If the check fails, a template note goes out instead of a wrong number.
- **Dashboards get sums, not ratios.** The `rpt_*` tables are additive so rates can be
  recomputed correctly at any grain, and they are tested to reconcile with the fact table.
