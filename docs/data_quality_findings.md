# Data Quality Findings and Handling Decisions

Based on `docs/data_profile.md` (raw bookings) and the landed FX response.
Each finding says **where** it is handled (dbt staging, intermediate, or a test) and **how**.
The raw layer is never modified: all fixes happen in dbt, where they are visible and tested.

## Bookings

| # | Finding | Rows | Decision | Where |
|---|---|---:|---|---|
| 1 | No booking ID column | all | Build a surrogate key by hashing all source columns (`dbt_utils.generate_surrogate_key`) | staging |
| 2 | Exact duplicate rows | 31,994 (26.8%) | **Keep them, but flag them.** Without an ID, two identical rows may be two real bookings (e.g. a group booking 2 identical rooms) or a duplicated extract. Add `duplicate_count`; marts expose both raw and deduplicated counts | intermediate |
| 3 | Arrival date split into year / month name / day | all | Combine into one `arrival_date` DATE | staging |
| 4 | `"NULL"` stored as a string in `agent`, `company`, `country` | 16,340 / 112,593 / 488 | Convert to real NULL. `company` is 94% NULL, so treat it as "booked via company: yes/no" | staging |
| 5 | `children` is `NA` | 4 | Convert to NULL, then treat as 0 when counting guests | staging |
| 6 | Negative ADR (-6.38) | 1 | Send to quarantine, reason `negative_adr` | staging + test |
| 7 | ADR of 5,400 (next highest is far lower) | 1 | Send to quarantine, reason `adr_outlier` (threshold > 1,000) | staging + test |
| 8 | Bookings with 0 guests | 180 | Send to quarantine, reason `zero_guests` | staging + test |
| 9 | Not canceled, 0 nights and ADR = 0 | 680 | Keep. Looks like day-use or complimentary stays; flag as `is_zero_value_stay` and exclude from ADR averages | staging |
| 10 | `Undefined` in `meal`, `market_segment`, `distribution_channel` | 1,169 / 2 / 5 | `meal`: map `Undefined` to `SC` (no meal) per the dataset paper. Others: map to `Unknown` | staging |
| 11 | Assigned room differs from reserved room | 14,917 | Not an error (upgrades / overbooking). Expose `is_room_changed` as a useful metric | staging |
| 12 | `is_canceled` vs `reservation_status` | 0 mismatches | Holds today; add a test so it fails if a future extract breaks it | test |

### Found after modelling (Phase 3)

| # | Finding | Decision |
|---|---|---|
| 13 | `Non Refund` deposits show a **99.4%** cancellation rate (No Deposit: 27.6%, Refundable: 16%). Non-refundable bookings should cancel *less*, not more. | Known oddity of this dataset. Possible explanations (unverified): an inverted label, or group allotments released in bulk. Kept as-is (no evidence to justify changing source labels) and called out in docs so no one reads it as a real behaviour. |
| 14 | 113 Saturdays, 113 Sundays, 4 Fridays and 4 Mondays have no published FX rate | Expected: weekends plus bank holidays (e.g. Good Friday, Easter Monday). Carried forward. |

| 15 | 26 checked-out stays have a status date equal to the arrival date, not arrival + nights (differences of 1 to 14 days) | Looks like early departures or a status recorded at check-in. Rule enforced instead: status date falls between arrival and planned check-out (0 exceptions). |

### Tests implemented (Phase 4)

Every finding above maps to a dbt test (`transform/models/*/_*.yml`, `transform/tests/`).
Run with `dbt build`: an error-level failure skips every downstream model.

| Finding | Test | Severity |
|---|---|---|
| 1, 2 | `unique` + `not_null` on `booking_line_id` (staging, intermediate, fct) | error |
| 3 | `not_null` + range on `arrival_date` | error |
| 4, 5 | `not_null` on `adr_eur`, `total_guests` (TRY_TO_NUMBER failures would show as NULL) | error |
| 6, 7, 8 | `quarantine_reason` accepted values; fct re-checks `0 <= adr <= 1000` and `total_guests > 0` | error |
| 10 | `accepted_values` on hotel, meal, market segment, channel, deposit, customer type, status | error |
| 12 | `is_canceled` matches `reservation_status` | error |
| 15 | check-out within stay; cancellation not after arrival | error |
| - | every staging row is in fct or quarantine (`assert_every_staging_row_accounted_for`) | error |
| - | daily aggregate reconciles to fct (`assert_daily_revenue_reconciles_to_fct`) | error |
| - | relationships fct -> dim_hotel, dim_date; unique grain on aggregates | error |
| FX 1 | one rate per day, no NULLs; THB 30-50 / USD 0.8-1.6 sanity bands | error / warn |
| FX 3 | source freshness on bookings (warn 26h, error 50h) | `dbt source freshness` |
| - | failed loads never re-run; gaps in loaded days (from `RAW.OPS.PIPELINE_RUNS`) | warn |

Failing rows of every test are stored in `ANALYTICS.TEST_FAILURES` (prod) / `DEV_TEST_FAILURES`.

**Proof it works:** a fake raw row with hotel `Airport Hotel` and meal `XX` failed both
`accepted_values` tests, `dbt build` skipped all 37 downstream nodes (fct, aggregates,
dimensions, quarantine), and the bad row was stored in `DEV_TEST_FAILURES`. Row removed
afterwards; build back to 78/78 passing.

## FX rates (Frankfurter API)

| # | Finding | Decision | Where |
|---|---|---|---|
| 1 | Rates only on business days: 559 of 793 days have a rate | Build a full calendar and carry the last known rate forward to weekends and holidays (standard practice) | intermediate |
| 2 | Response is nested JSON (date -> currency -> rate) | Load as VARIANT in Snowflake, flatten with `LATERAL FLATTEN` | staging |
| 3 | API can be down | Script retries 3 times, then fails loudly; freshness test catches a missing day | ingestion + test |
