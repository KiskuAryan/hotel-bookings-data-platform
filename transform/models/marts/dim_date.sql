with calendar as (

    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="cast('" ~ var('calendar_start') ~ "' as date)",
        end_date="cast('" ~ var('calendar_end') ~ "' as date)"
    ) }}

)

select
    date_day::date                          as date_day,
    year(date_day)                          as year,
    quarter(date_day)                       as quarter,
    month(date_day)                         as month,
    monthname(date_day)                     as month_name_short,
    date_trunc('month', date_day)::date     as month_start,
    weekofyear(date_day)                    as week_of_year,
    dayofweekiso(date_day)                  as day_of_week_iso,   -- 1 = Monday
    dayname(date_day)                       as day_name_short,
    dayofweekiso(date_day) in (6, 7)        as is_weekend
from calendar
