{#
  Dashboard table: one row per arrival date and hotel, with calendar attributes attached
  so the dashboard needs no joins.

  Only additive measures (counts and sums). Ratios such as cancellation rate, ADR or
  average lead time are left to the dashboard as SUM(x) / SUM(y), so they stay correct at
  any level of aggregation (an average of daily averages would not).
#}

with bookings as (

    select * from {{ ref('fct_bookings') }}

),

dates as (

    select * from {{ ref('dim_date') }}

),

daily as (

    select
        arrival_date,
        hotel_name,
        count(*)                                 as bookings,
        count_if(is_first_of_duplicates)         as bookings_distinct,
        count_if(is_canceled)                    as bookings_canceled,
        count_if(reservation_status = 'No-Show') as no_shows,
        sum(iff(is_canceled, 0, total_nights))   as room_nights_sold,
        sum(iff(is_canceled, 0, total_guests))   as guests_arrived,
        sum(room_revenue_eur)                    as room_revenue_eur,
        sum(room_revenue_thb)                    as room_revenue_thb,
        sum(room_revenue_usd)                    as room_revenue_usd,
        sum(lead_time_days)                      as lead_time_days_sum
    from bookings
    group by arrival_date, hotel_name

)

select
    daily.arrival_date,
    dates.year,
    dates.month_start,
    date_trunc('week', daily.arrival_date)::date as week_start,
    dates.day_name_short,
    dates.is_weekend,
    daily.hotel_name,
    split_part(daily.hotel_name, ' ', 1)         as hotel_type,
    daily.bookings,
    daily.bookings_distinct,
    daily.bookings_canceled,
    daily.no_shows,
    daily.room_nights_sold,
    daily.guests_arrived,
    daily.room_revenue_eur,
    daily.room_revenue_thb,
    daily.room_revenue_usd,
    daily.lead_time_days_sum
from daily
inner join dates on daily.arrival_date = dates.date_day
