{% docs __overview__ %}
# Hotel Bookings Data Platform

Daily hotel booking data (two hotels in Portugal, 2015–2017) and EUR exchange rates,
loaded from S3 into Snowflake and modelled with dbt, so revenue can be reported in
EUR, THB and USD.

**Start here:** open the lineage graph (bottom-right button) to see how raw data flows into
the marts. Every column in the marts and the audit table has a description, and the tests show what is
guaranteed about it.

| Layer | What it does |
|---|---|
| `staging` | one view per source table: types cast, names cleaned, nothing filtered |
| `intermediate` | duplicate flags, an FX rate for every calendar day (carried forward on weekends and holidays), joined to each booking |
| `marts` | `fct_bookings` (one row per booking line, incremental), `dim_hotel`, `dim_date`, daily and monthly aggregates, readable by `REPORTER` |
| `audit` | `quarantine_bookings`: rows held back from the marts, each with a `quarantine_reason` |

**Guarantees:** every staging row ends up in `fct_bookings` or `quarantine_bookings`
(tested); daily revenue in the aggregates reconciles to the fact table (tested); the
marts are rebuilt only when the tests upstream of them pass.

Source code, runbook and incident log:
[github.com/KiskuAryan/hotel-bookings-data-platform](https://github.com/KiskuAryan/hotel-bookings-data-platform)
{% enddocs %}
