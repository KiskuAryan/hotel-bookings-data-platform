{#
  One row per calendar day with EUR->THB and EUR->USD rates.
  The API only publishes on business days (559 of 793 days), so weekends and holidays
  carry the last published rate forward, the standard convention for daily reporting.
  is_rate_carried_forward marks those days.
#}

with calendar as (

    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="cast('" ~ var('calendar_start') ~ "' as date)",
        end_date="cast('" ~ var('calendar_end') ~ "' as date)"
    ) }}

),

published as (

    select
        rate_date,
        max(iff(quote_currency = 'THB', exchange_rate, null)) as eur_to_thb,
        max(iff(quote_currency = 'USD', exchange_rate, null)) as eur_to_usd
    from {{ ref('stg_fx__eur_rates') }}
    where base_currency = 'EUR'
    group by rate_date

),

filled as (

    select
        calendar.date_day::date                     as rate_date,
        published.rate_date is null                 as is_rate_carried_forward,
        last_value(published.eur_to_thb) ignore nulls over (
            order by calendar.date_day rows between unbounded preceding and current row
        )                                           as eur_to_thb,
        last_value(published.eur_to_usd) ignore nulls over (
            order by calendar.date_day rows between unbounded preceding and current row
        )                                           as eur_to_usd
    from calendar
    left join published on calendar.date_day = published.rate_date

)

select *
from filled
where eur_to_thb is not null                                                 -- no rate published yet
  and rate_date <= (select max(rate_date) from {{ ref('stg_fx__eur_rates') }})  -- don't invent future rates
