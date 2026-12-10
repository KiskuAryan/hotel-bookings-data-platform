{#
  Daily KPIs per hotel, by arrival date.
  - bookings_all counts every row; bookings_distinct counts each duplicate group once
    (see int_bookings_enriched for why both exist).
  - ADR = room revenue / room nights sold, i.e. revenue-weighted, excluding canceled
    bookings and zero-night stays.
#}

select
    arrival_date,
    hotel_key,
    hotel_name,

    count(*)                                                      as bookings_all,
    count_if(is_first_of_duplicates)                              as bookings_distinct,
    count_if(is_canceled)                                         as bookings_canceled,
    round(bookings_canceled / nullif(bookings_all, 0), 4)         as cancellation_rate,

    sum(iff(is_canceled, 0, total_nights))                        as room_nights_sold,
    sum(iff(is_canceled, 0, total_guests))                        as guests_arrived,

    sum(room_revenue_eur)                                         as room_revenue_eur,
    sum(room_revenue_thb)                                         as room_revenue_thb,
    sum(room_revenue_usd)                                         as room_revenue_usd,
    -- sums written out: "room_revenue_eur" here would mean the fct column, not the alias above
    round(sum(room_revenue_eur) / nullif(room_nights_sold, 0), 2) as adr_eur,
    round(sum(room_revenue_thb) / nullif(room_nights_sold, 0), 2) as adr_thb,

    boolor_agg(is_fx_rate_carried_forward)                        as used_carried_forward_fx_rate

from {{ ref('fct_bookings') }}
group by arrival_date, hotel_key, hotel_name
