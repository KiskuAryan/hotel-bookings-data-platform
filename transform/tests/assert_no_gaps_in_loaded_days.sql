-- Every arrival date between the first and last loaded day should have been loaded.
-- A gap means a day was skipped (e.g. a backfill with --continue-on-error). Warn.
{{ config(severity='warn') }}

with loaded as (
    select distinct try_to_date(partition_key) as day
    from {{ source('ops', 'pipeline_runs') }}
    where pipeline = 'bookings' and status = 'success'
),

expected as (
    select date_day as day
    from {{ ref('dim_date') }}
    where date_day between (select min(l.day) from loaded as l) and (select max(l.day) from loaded as l)
)

select expected.day as missing_day
from expected
left join loaded on expected.day = loaded.day
where loaded.day is null
