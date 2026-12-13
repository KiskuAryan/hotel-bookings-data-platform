{#
  Dashboard table: bookings and revenue by arrival month, hotel and guest country
  (ISO 3166-1 alpha-3 code as in the source). Additive measures only.
#}

select
    date_trunc('month', arrival_date)::date as month_start,
    hotel_name,
    coalesce(country_code, 'UNKNOWN')       as country_code,
    count(*)                                as bookings,
    count_if(is_canceled)                   as bookings_canceled,
    sum(iff(is_canceled, 0, total_nights))  as room_nights_sold,
    sum(room_revenue_thb)                   as room_revenue_thb,
    sum(room_revenue_usd)                   as room_revenue_usd
from {{ ref('fct_bookings') }}
group by month_start, hotel_name, country_code
