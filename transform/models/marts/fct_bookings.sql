{#
  Fact table: one row per valid booking line (quarantined rows excluded).

  Incremental: each run only processes rows loaded since the last run (_loaded_at), and
  MERGEs on booking_line_id. A day that the pipeline re-loads gets new _loaded_at values,
  so its rows are picked up and updated in place instead of duplicated.

  Revenue: room revenue = ADR x nights for stays that happened (not canceled / no-show),
  attributed to the arrival date. Converted with that day's EUR rate.
#}

{{
    config(
        materialized='incremental',
        unique_key='booking_line_id',
        incremental_strategy='merge',
        on_schema_change='fail'
    )
}}

with bookings as (

    select * from {{ ref('int_bookings_enriched') }}
    where
        quarantine_reason is null

        {% if is_incremental() %}
            and _loaded_at > (select max(existing._loaded_at) from {{ this }} as existing)
        {% endif %}

)

select
    -- keys
    booking_line_id,
    booking_content_hash,
    {{ dbt_utils.generate_surrogate_key(['hotel_name']) }} as hotel_key,

    -- dates
    arrival_date,
    dateadd('day', -lead_time_days, arrival_date)          as booking_date,
    lead_time_days,
    reservation_status_date,

    -- stay and guests
    weekend_nights,
    week_nights,
    total_nights,
    adults,
    children,
    babies,
    total_guests,

    -- attributes
    hotel_name,
    meal_plan,
    country_code,
    market_segment,
    distribution_channel,
    customer_type,
    deposit_type,
    reserved_room_type,
    assigned_room_type,
    agent_id,
    company_id,

    -- outcome
    is_canceled,
    reservation_status,

    -- money
    adr_eur,
    iff(is_canceled, 0, adr_eur * total_nights)            as room_revenue_eur,
    round(room_revenue_eur * eur_to_thb, 2)                as room_revenue_thb,
    round(room_revenue_eur * eur_to_usd, 2)                as room_revenue_usd,
    eur_to_thb,
    eur_to_usd,
    is_fx_rate_carried_forward,

    -- flags
    is_repeated_guest,
    is_company_booking,
    is_room_changed,
    is_zero_value_stay,
    duplicate_count,
    duplicate_rank,
    duplicate_rank = 1                                     as is_first_of_duplicates,
    previous_cancellations,
    previous_bookings_not_canceled,
    booking_changes,
    days_in_waiting_list,
    required_car_parking_spaces,
    total_special_requests,

    -- lineage
    _source_file,
    _source_file_row_number,
    _loaded_at

from bookings
