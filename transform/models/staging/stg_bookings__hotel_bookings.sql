{#
  Staging for raw bookings: one row per source line, renamed, cast and lightly cleaned.
  Implements the decisions in docs/data_quality_findings.md. No rows are removed here:
  bad rows are flagged with quarantine_reason and split out downstream.
#}

with source as (

    select * from {{ source('bookings', 'hotel_bookings') }}

),

cleaned as (

    select
        -- keys
        {{ dbt_utils.generate_surrogate_key(['_source_file', '_source_file_row_number']) }}
                                                            as booking_line_id,     -- unique per source line
        {{ dbt_utils.generate_surrogate_key([
            'hotel', 'is_canceled', 'lead_time', 'arrival_date_year', 'arrival_date_month',
            'arrival_date_week_number', 'arrival_date_day_of_month', 'stays_in_weekend_nights',
            'stays_in_week_nights', 'adults', 'children', 'babies', 'meal', 'country',
            'market_segment', 'distribution_channel', 'is_repeated_guest', 'previous_cancellations',
            'previous_bookings_not_canceled', 'reserved_room_type', 'assigned_room_type',
            'booking_changes', 'deposit_type', 'agent', 'company', 'days_in_waiting_list',
            'customer_type', 'adr', 'required_car_parking_spaces', 'total_of_special_requests',
            'reservation_status', 'reservation_status_date'
        ]) }}                                               as booking_content_hash, -- same for exact duplicates

        -- hotel and dates
        hotel                                               as hotel_name,
        date_from_parts(
            try_to_number(arrival_date_year),
            month(try_to_date(arrival_date_month, 'MMMM')),
            try_to_number(arrival_date_day_of_month)
        )                                                   as arrival_date,
        try_to_number(arrival_date_week_number)             as arrival_week_number,
        try_to_number(lead_time)                            as lead_time_days,

        -- stay
        try_to_number(stays_in_weekend_nights)              as weekend_nights,
        try_to_number(stays_in_week_nights)                 as week_nights,
        weekend_nights + week_nights                        as total_nights,

        -- guests ("NA" in children becomes NULL via try_to_number)
        try_to_number(adults)                               as adults,
        try_to_number(children)                             as children,
        try_to_number(babies)                               as babies,
        -- not "adults + children + babies": those names are also the raw VARCHAR columns,
        -- and Snowflake resolves a source column before a same-named alias
        try_to_number(adults) + coalesce(try_to_number(children), 0) + try_to_number(babies)
                                                            as total_guests,

        -- booking attributes
        case meal when 'Undefined' then 'SC' else meal end  as meal_plan,  -- dataset docs: Undefined = SC (no meal)
        nullif(country, 'NULL')                             as country_code,
        case market_segment when 'Undefined' then 'Unknown' else market_segment end
                                                            as market_segment,
        case distribution_channel when 'Undefined' then 'Unknown' else distribution_channel end
                                                            as distribution_channel,
        customer_type,
        deposit_type,
        try_to_number(is_repeated_guest) = 1                as is_repeated_guest,
        try_to_number(previous_cancellations)               as previous_cancellations,
        try_to_number(previous_bookings_not_canceled)       as previous_bookings_not_canceled,
        try_to_number(booking_changes)                      as booking_changes,
        try_to_number(days_in_waiting_list)                 as days_in_waiting_list,
        try_to_number(required_car_parking_spaces)          as required_car_parking_spaces,
        try_to_number(total_of_special_requests)            as total_special_requests,
        try_to_number(nullif(agent, 'NULL'))                as agent_id,
        try_to_number(nullif(company, 'NULL'))              as company_id,
        company_id is not null                              as is_company_booking,

        -- rooms
        reserved_room_type,
        assigned_room_type,
        reserved_room_type != assigned_room_type            as is_room_changed,

        -- price (EUR, at most 2 decimals in the source)
        try_to_decimal(adr, 10, 2)                          as adr_eur,

        -- outcome
        try_to_number(is_canceled) = 1                      as is_canceled,
        reservation_status,
        try_to_date(reservation_status_date)                as reservation_status_date,

        -- lineage
        _source_file,
        _source_file_row_number,
        _loaded_at

    from source

)

select
    *,
    case
        when adr_eur < 0                                  then 'negative_adr'
        when adr_eur > {{ var('adr_outlier_threshold') }} then 'adr_outlier'
        when total_guests = 0                             then 'zero_guests'
    end                                                     as quarantine_reason,
    not is_canceled and total_nights = 0 and adr_eur = 0    as is_zero_value_stay
from cleaned
