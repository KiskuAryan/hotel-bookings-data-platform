# Runbook

How to operate the hotel bookings pipeline: what "healthy" looks like, what to do when
something fails, and the routine tasks (backfills, re-loads, key rotation, shutdown).
For the setup from scratch, see [infra/README.md](infra/README.md). For past problems
and their root causes, see [INCIDENTS.md](INCIDENTS.md).

## At a glance

| | |
|---|---|
| Schedule | [Daily pipeline](.github/workflows/daily.yml), 01:00 UTC (08:00 Bangkok) |
| One run does | load the next arrival day → `dbt build --target prod` → `dbt source freshness`; then job `report`: Gemini summary → Sheets export |
| Normal duration | about 2 minutes |
| Who gets alerted | GitHub emails the repo owner when a scheduled run fails |
| Run log | `RAW.OPS.PIPELINE_RUNS` (one row per load attempt: running → success / failed) |
| Health queries | [ops/monitoring.sql](ops/monitoring.sql) |
| Failing test rows | `ANALYTICS.TEST_FAILURES.*` |
| Quarantined rows | `ANALYTICS.AUDIT.QUARANTINE_BOOKINGS` (with `quarantine_reason`) |

| Identity | Role | Can do |
|---|---|---|
| `LOADER_SVC` | `LOADER` | write `RAW` only |
| `DBT_SVC` | `TRANSFORMER` | read `RAW`, build `ANALYTICS` |
| AWS role `github-actions-landing-writer` | (OIDC, `main` only) | upload to `bookings/`, `fx_rates/` |
| `REPORTER_SVC` | `REPORTER` | read `ANALYTICS.MARTS` only (report job) |
| Google SA `sheets-writer` | (Workload Identity, `main` only) | edit the dashboard Sheet shared with it |
| dashboards / analysts | `REPORTER` | read `ANALYTICS.MARTS` only |

## Daily check (1 minute)

1. The latest [Daily pipeline run](../../actions/workflows/daily.yml) is green.
2. In Snowsight, run query **1** of `ops/monitoring.sql`: the newest `bookings` row is
   `success`, for the expected day, with a row count in the usual range (query **6**).
3. Query **3** (failed days never re-run) and query **5** (reconciliation) return no rows.

## When the daily run fails

Open the failed run, find the first red step, then use the matching section below.
All loads are idempotent: re-running a day replaces it and never duplicates it, so
**re-running is always safe**.

### Step "AWS credentials (OIDC)" failed

`Not authorized to perform sts:AssumeRoleWithWebIdentity`

- Was the run on `main`? The role only trusts `main` (runs from other branches are
  refused on purpose).
- Has the token subject changed (repo renamed, transferred, OIDC settings changed)? Compare
  `gh api repos/OWNER/NAME/actions/oidc/customization/sub` with the role's trust policy:
  `aws iam get-role --role-name github-actions-landing-writer`. Re-render with
  `infra/render.py --github-sub-prefix ...` and apply with `aws iam update-assume-role-policy`.
  (This happened once: INCIDENTS.md, "First scheduled-pipeline run could not get AWS credentials".)

### Step "Load next day(s) into RAW" failed

The log line and `PIPELINE_RUNS.error_message` say why. Nothing partial is left in `RAW`:
the delete + copy run in one transaction, which is rolled back on any error.

| Error | Meaning | Action |
|---|---|---|
| `Schema mismatch in bookings_<day>.csv: added=[...] missing=[...]` | the source file's columns changed | Talk to the source owner. If the change is intended, update `EXPECTED_BOOKING_COLUMNS`, the RAW table and the staging model together, in one PR. Never load around it. |
| `Row count mismatch: file has N rows, COPY loaded M` | COPY didn't load every line | Look at the file in S3 (`bookings/arrival_date=<day>/`) for broken quoting or line endings. Fix the cause, then re-load the day. |
| `JWT token is invalid` / authentication failed | Snowflake key problem | See [Rotate a service user's key](#rotate-a-service-users-key). Check that the GitHub secret holds the whole PEM, header and footer included. |
| `Insufficient privileges` | a grant is missing | Compare with `infra/snowflake/01_*.sql` and `05_service_users.sql`. Don't fix it by giving the service user a bigger role. |
| warehouse suspended / quota | the resource monitor stopped the warehouse | Check `PROJECT_MONTHLY_MONITOR` (40 credits/month). Find what used the credits before raising the quota. |

Then re-run the day: re-run the workflow (`--next` picks the same day again, because it
only counts successful days), or locally:

```bash
.venv/bin/python ingestion/pipeline.py bookings --date 2017-07-04
```

### Step "dbt build (prod)" failed

A failing test with severity `error` stops every model downstream of it, so **the marts
keep serving the last good data**; nothing wrong reaches `REPORTER`.

1. Find the failing node in the log (`FAIL 3 not_null_stg_bookings...`).
2. Look at the failing rows: `select * from ANALYTICS.TEST_FAILURES.<test name>`.
3. Trace a row to its source line with `_source_file` + `_source_file_row_number`.
4. Decide:
   - **bad source data:** fix it upstream, re-load the day, re-run;
   - **new legitimate value** (e.g. a new meal plan): update the `accepted_values` test and
     the docs in a PR;
   - **model bug:** fix it in a PR; CI builds and tests it in throwaway schemas first.
5. Re-run the build: re-run the workflow, or `dbt build --target prod` from `transform/`.

`WARN` results (gaps in loaded days, unresolved failed loads) don't stop the build, but
investigate them on the same day.

### Step "Source freshness" failed

The newest row in `RAW.BOOKINGS.HOTEL_BOOKINGS` is older than 50 hours (warning at 26h):
the loader hasn't succeeded for about two runs. Usually a symptom: find the earlier failed
run and fix that. Expected after the source data ends; see [Shutdown](#shutdown).

### Job "report" failed or the summary says "Template summary"

The data is already loaded and tested when this job runs; nothing here can damage it, and
re-running the job (or `workflow_dispatch`) is always safe.

- **Summary is a template note** (the step is green): the reason is in brackets at its end.
  `GEMINI_API_KEY not set` → add the secret. `Gemini request rejected` → key invalid or
  quota hit, or `GEMINI_MODEL` names a model that no longer exists (check the
  [models page](https://ai.google.dev/gemini-api/docs/models)). `numbers not in the fact
  sheet` → Gemini wrote a figure it wasn't given, twice; the check did its job. If it
  keeps happening, read the rejected numbers in the log and tighten `SYSTEM_PROMPT`.
- **"Daily summary" step failed**: it couldn't read Snowflake. Check the
  `SNOWFLAKE_REPORTER_PRIVATE_KEY` secret and that REPORTER still has SELECT on the marts
  (dbt grants it on every prod build).
- **"Google credentials" failed**: check `GCP_WORKLOAD_IDENTITY_PROVIDER` /
  `GCP_SERVICE_ACCOUNT` and that the run was on `main` (the provider only accepts `main`).
- **"Export" failed with 403 / PERMISSION_DENIED**: the Sheet is no longer shared with the
  service account as Editor, or the Sheets API is disabled in the GCP project.
- **Dashboard shows old data** but the job is green: Looker Studio caches; File → Report
  settings → data freshness, or "Refresh data" in the report menu.

## Routine tasks

### Re-load one day

```bash
.venv/bin/python ingestion/pipeline.py bookings --date 2016-03-14
```

Then `dbt build --target prod`. `fct_bookings` is incremental and merges on
`booking_line_id`, so the re-loaded rows update in place.

### Backfill a range

```bash
.venv/bin/python ingestion/pipeline.py bookings --start 2017-07-04 --end 2017-07-31 --continue-on-error
```

The exit code is non-zero if any day failed; query **3** lists them. In GitHub, the same
thing is the *Run workflow* button on Daily pipeline with `days` = N (loads the next N days).

### Rebuild the marts from scratch

Use this after a change to the incremental logic of `fct_bookings`:

```bash
dbt build --target prod --full-refresh --select fct_bookings+
```

### Rotate a service user's key

```bash
rm ~/.snowflake/keys/dbt_svc.p8 ~/.snowflake/keys/dbt_svc.pub
```

```bash
bash infra/create_service_user_keys.sh DBT_SVC
```

```bash
gh secret set SNOWFLAKE_DBT_PRIVATE_KEY < ~/.snowflake/keys/dbt_svc.p8
```

The script sets the new public key in Snowflake and checks its fingerprint. The old key stops
working immediately, so update the secret right away. For `LOADER_SVC`, use
`loader_svc` and `SNOWFLAKE_LOADER_PRIVATE_KEY`.

### Change a model safely

Open a PR. CI runs pytest, sqlfluff and the full `dbt build` + tests in `CI_PR_<n>_*` schemas,
then drops them. Merge only when CI is green; the next daily run builds prod.

## Shutdown

The replayed source ends on 2017-08-31. After that day is loaded, `--next` logs
"Nothing to do" and succeeds, but source freshness fails two days later. That's expected.
The Snowflake trial also ends around 2027-01-09. In either case, disable the schedule so it
doesn't send failure emails:

```bash
gh workflow disable daily.yml
```
