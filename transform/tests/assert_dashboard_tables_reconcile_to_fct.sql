-- Every dashboard table must add up to the fact table it is built from: same bookings,
-- cancellations and THB revenue in total. Returns one row per table that does not.
with fct as (
    select
        count(*)              as bookings,
        count_if(is_canceled) as bookings_canceled,
        sum(room_revenue_thb) as revenue_thb
    from {{ ref('fct_bookings') }}
),

dashboard_tables as (
    select
        'rpt_daily_hotel_kpis' as table_name,
        sum(bookings)          as bookings,
        sum(bookings_canceled) as bookings_canceled,
        sum(room_revenue_thb)  as revenue_thb
    from {{ ref('rpt_daily_hotel_kpis') }}

    union all

    select
        'rpt_daily_segment_mix' as table_name,
        sum(bookings)           as bookings,
        sum(bookings_canceled)  as bookings_canceled,
        sum(room_revenue_thb)   as revenue_thb
    from {{ ref('rpt_daily_segment_mix') }}

    union all

    select
        'rpt_monthly_source_markets' as table_name,
        sum(bookings)                as bookings,
        sum(bookings_canceled)       as bookings_canceled,
        sum(room_revenue_thb)        as revenue_thb
    from {{ ref('rpt_monthly_source_markets') }}
)

select
    dashboard_tables.table_name,
    dashboard_tables.bookings          as table_bookings,
    fct.bookings                       as fct_bookings,
    dashboard_tables.bookings_canceled as table_canceled,
    fct.bookings_canceled              as fct_canceled,
    dashboard_tables.revenue_thb       as table_revenue_thb,
    fct.revenue_thb                    as fct_revenue_thb
from dashboard_tables
cross join fct
where
    dashboard_tables.bookings != fct.bookings
    or dashboard_tables.bookings_canceled != fct.bookings_canceled
    or abs(dashboard_tables.revenue_thb - fct.revenue_thb) > 1
