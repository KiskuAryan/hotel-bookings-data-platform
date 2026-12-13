{#
  Dashboard table: commercial mix by arrival date, hotel, market segment, distribution
  channel and customer type. Answers "where does revenue come from, and which channels
  cancel most". Additive measures only (see rpt_daily_hotel_kpis).
#}

select
    arrival_date,
    date_trunc('month', arrival_date)::date  as month_start,
    hotel_name,
    market_segment,
    distribution_channel,
    customer_type,
    count(*)                                 as bookings,
    count_if(is_canceled)                    as bookings_canceled,
    count_if(reservation_status = 'No-Show') as no_shows,
    sum(iff(is_canceled, 0, total_nights))   as room_nights_sold,
    sum(room_revenue_thb)                    as room_revenue_thb,
    sum(room_revenue_usd)                    as room_revenue_usd,
    sum(lead_time_days)                      as lead_time_days_sum
from {{ ref('fct_bookings') }}
group by
    arrival_date,
    month_start,
    hotel_name,
    market_segment,
    distribution_channel,
    customer_type
