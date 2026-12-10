select distinct
    {{ dbt_utils.generate_surrogate_key(['hotel_name']) }}     as hotel_key,
    hotel_name,
    split_part(hotel_name, ' ', 1)                             as hotel_type,  -- 'City' | 'Resort'
    'Portugal'                                                 as country      -- per the dataset paper
from {{ ref('stg_bookings__hotel_bookings') }}
