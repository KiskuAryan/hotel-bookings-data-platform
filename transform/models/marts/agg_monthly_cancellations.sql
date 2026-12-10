{# Cancellation rates by month, hotel, market segment and deposit type. #}

select
    date_trunc('month', arrival_date)::date                     as arrival_month,
    hotel_name,
    market_segment,
    deposit_type,
    count(*)                                                    as bookings,
    count_if(is_canceled)                                       as canceled,
    count_if(reservation_status = 'No-Show')                    as no_shows,
    round(canceled / nullif(bookings, 0), 4)                    as cancellation_rate,
    round(avg(lead_time_days), 1)                               as avg_lead_time_days
from {{ ref('fct_bookings') }}
group by 1, 2, 3, 4
