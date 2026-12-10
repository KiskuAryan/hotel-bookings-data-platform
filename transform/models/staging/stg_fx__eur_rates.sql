{#
  Flattens the raw API responses into one row per (date, currency).
  The response nests rates as {"2015-07-01": {"THB": 37.5, "USD": 1.11}, ...}, so two
  LATERAL FLATTENs: one over dates, one over currencies. If the same date appears in more
  than one loaded file, the most recently loaded value wins.
#}

with source as (

    select * from {{ source('fx', 'eur_rates') }}

),

flattened as (

    select
        dates.key::date                           as rate_date,
        source.raw_payload:response:base::varchar as base_currency,
        currencies.key::varchar                   as quote_currency,
        currencies.value::number(18, 6)           as exchange_rate,
        source._source_file,
        source._loaded_at
    from source,
        lateral flatten(input => source.raw_payload:response:rates) as dates,
        lateral flatten(input => dates.value) as currencies

)

select * from flattened
qualify row_number() over (
    partition by rate_date, base_currency, quote_currency
    order by _loaded_at desc
) = 1
