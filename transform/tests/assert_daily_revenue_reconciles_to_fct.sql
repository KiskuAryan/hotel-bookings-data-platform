-- The daily aggregate must add up to the fact table it is built from, per hotel and day.
with fct as (
    select
        arrival_date,
        hotel_key,
        count(*)              as bookings,
        sum(room_revenue_eur) as revenue_eur
    from {{ ref('fct_bookings') }}
    group by 1, 2
),

agg as (
    select
        arrival_date,
        hotel_key,
        bookings_all     as bookings,
        room_revenue_eur as revenue_eur
    from {{ ref('agg_daily_hotel_performance') }}
)

select
    coalesce(fct.arrival_date, agg.arrival_date) as arrival_date,
    coalesce(fct.hotel_key, agg.hotel_key)       as hotel_key,
    fct.bookings                                 as fct_bookings,
    agg.bookings                                 as agg_bookings,
    fct.revenue_eur                              as fct_revenue,
    agg.revenue_eur                              as agg_revenue
from fct
full outer join agg on fct.arrival_date = agg.arrival_date and fct.hotel_key = agg.hotel_key
where
    fct.bookings is distinct from agg.bookings
    or abs(coalesce(fct.revenue_eur, 0) - coalesce(agg.revenue_eur, 0)) > 0.01
