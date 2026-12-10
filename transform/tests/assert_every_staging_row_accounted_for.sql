-- Nothing is silently dropped: every valid staging row is in fct_bookings and every
-- invalid one is in quarantine_bookings. Returns a row (= fails) if the counts differ.
with counts as (
    select
        (select count(*) from {{ ref('stg_bookings__hotel_bookings') }}) as staging_rows,
        (select count(*) from {{ ref('fct_bookings') }})                 as fact_rows,
        (select count(*) from {{ ref('quarantine_bookings') }})          as quarantined_rows
)

select
    *,
    staging_rows - fact_rows - quarantined_rows as unaccounted_rows
from counts
where staging_rows != fact_rows + quarantined_rows
