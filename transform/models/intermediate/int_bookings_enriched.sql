{#
  Bookings with duplicate flags and FX rates for the arrival date.

  Duplicates: the source has no booking ID, and 27% of rows are exact copies of another
  row. Two identical rows may be two real bookings (e.g. a group booking identical rooms)
  or a duplicated extract, and nothing in the data can tell them apart. So nothing is
  deleted: duplicate_count / duplicate_rank let each report choose. Marts expose both
  "all rows" and "distinct" counts.

  Exact duplicates always share an arrival date (it is part of the row), so they always
  sit in the same daily file. That keeps the window correct when fct_bookings processes
  one day's file at a time incrementally.
#}

with bookings as (

    select * from {{ ref('stg_bookings__hotel_bookings') }}

),

fx as (

    select * from {{ ref('int_fx_rates_daily') }}

)

select
    bookings.*,
    count(*) over (partition by bookings.booking_content_hash)          as duplicate_count,
    row_number() over (
        partition by bookings.booking_content_hash
        order by bookings._source_file, bookings._source_file_row_number
    )                                                                    as duplicate_rank,
    fx.eur_to_thb,
    fx.eur_to_usd,
    fx.is_rate_carried_forward                                           as is_fx_rate_carried_forward
from bookings
left join fx on fx.rate_date = bookings.arrival_date
