-- Pipeline health, checked from dbt: any day whose load failed and was never re-run
-- successfully means that day is missing from the marts. Warn, don't block the build.
{{ config(severity='warn') }}

select
    partition_key,
    count(*)        as failed_attempts,
    max(started_at) as last_failed_at
from {{ source('ops', 'pipeline_runs') }} as runs
where
    pipeline = 'bookings' and status = 'failed'
    and not exists (
        select 1 from {{ source('ops', 'pipeline_runs') }} as ok
        where
            ok.pipeline = 'bookings' and ok.status = 'success'
            and ok.partition_key = runs.partition_key
    )
group by partition_key
