# 5-minute demo

A walkthrough for showing the project live (or as a screen recording) to an interviewer.
Each step says what to open and what to point out. Record it before the Snowflake trial
ends (around 2027-01-09).

## 1. The problem and the shape (30 s): README

Open the [README](../README.md) and show the architecture diagram.

> "Two hotels' booking data arrives as one file per day, plus daily exchange rates. The goal
> is revenue reporting in THB and USD that can be trusted: loads that can be re-run safely,
> tests that stop bad data, and a record of every run."

## 2. A daily run (60 s): GitHub Actions

Open **Actions → Daily pipeline → latest run**. Walk down the steps:
AWS credentials through OIDC (no stored keys) → load one arrival day → `dbt build` → freshness.

Point out in the load log: `bookings 2017-07-03: 174 rows loaded`, and that the job runs as
`LOADER_SVC`, which can only write to `RAW`.

## 3. The run log and idempotency (60 s): Snowsight

```sql
-- every load attempt, newest first
select partition_key, status, rows_loaded, started_at, error_message
from raw.ops.pipeline_runs order by started_at desc limit 5;
```

```sql
-- the two failures triggered on purpose: schema contract and row-count check
select partition_key, error_message from raw.ops.pipeline_runs where status = 'failed';
```

> "Each load is one transaction: delete that file's rows, `COPY INTO`, check the row count,
> commit. Re-running a day replaces it; a failure leaves nothing half-loaded."

## 4. The models and tests (60 s): dbt docs site

Open the dbt docs site and click the **lineage graph** (raw → staging → intermediate →
marts). Open `fct_bookings` to show the column descriptions and tests.

> "68 tests run before the marts are rebuilt. If one fails, everything downstream is skipped,
> so dashboards keep the last good data. Failing rows are stored in `TEST_FAILURES`."

## 5. The answer (45 s): as the dashboard role

```sql
use secondary roles none;
use role reporter;
use warehouse reporting_wh;

-- monthly room revenue and ADR in THB, 2017
select d.year, d.month_name_short, h.hotel_name,
       sum(a.room_revenue_thb)                                         as revenue_thb,
       round(sum(a.room_revenue_thb) / nullif(sum(a.room_nights_sold), 0)) as adr_thb
from analytics.marts.agg_daily_hotel_performance as a
join analytics.marts.dim_date  as d on d.date_day = a.arrival_date
join analytics.marts.dim_hotel as h on h.hotel_key = a.hotel_key
where d.year = 2017
group by d.year, d.month, d.month_name_short, h.hotel_name
order by d.month, h.hotel_name;
```

```sql
-- the finding that surprised me: non-refundable bookings are almost all canceled
select deposit_type, sum(bookings) as bookings,
       round(sum(canceled) / sum(bookings), 3) as cancellation_rate
from analytics.marts.agg_monthly_cancellations
group by deposit_type order by cancellation_rate desc;
```

Non Refund comes out at a 99.4% cancellation rate (finding 13 in
[data quality findings](data_quality_findings.md)): a data issue to raise with the source
owner before trusting cancellation reports.

Then show least privilege: `select * from analytics.staging.stg_fx__eur_rates;` is refused,
because REPORTER can read only the marts.

## 6. What went wrong (45 s): INCIDENTS.md

Pick one or two from [INCIDENTS.md](../INCIDENTS.md). Good ones to tell:
- **A file with an extra column loaded without error.** Snowflake ignores the column-count
  check for `COPY` with a `SELECT`, so the pipeline now checks the header against a
  32-column contract first.
- **REPORTER could read every schema.** Found by listing everything the role could see,
  not just testing two expected cases.

## Likely questions

- **Why not Airflow?** One daily job with three steps; GitHub Actions gives scheduling,
  logs, secrets and alerts without running a server. Airflow would be the next step with
  several pipelines that depend on each other.
- **Why replay a static CSV?** There's no public live hotel feed. Replaying by arrival date
  makes it behave like a daily extract, so incremental loads, gaps and re-loads are real.
- **How do you know the numbers are right?** Row counts are checked on every load; every
  staging row ends up in the fact table or in quarantine (tested); daily revenue reconciles
  to the fact table (tested).
- **What would you add next?** Snowpipe instead of a scheduled `COPY`, Terraform for the
  S3/IAM pieces, and a small dashboard on the marts.
