{#
  Rows held back from the marts, with the reason. Nothing is silently dropped: every
  source line ends up in either fct_bookings or here, and a test (Phase 4) checks that
  the two add up to the staging row count.
#}

select
    booking_line_id,
    quarantine_reason,
    hotel_name,
    arrival_date,
    adr_eur,
    adults,
    children,
    babies,
    total_guests,
    total_nights,
    reservation_status,
    _source_file,
    _source_file_row_number,
    _loaded_at
from {{ ref('stg_bookings__hotel_bookings') }}
where quarantine_reason is not null
