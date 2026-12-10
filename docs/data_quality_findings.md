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

### Tests planned from these findings (Phase 4)

- `unique` + `not_null` on the surrogate key (after dedupe)
- `not_null` on `arrival_date`, `hotel`, `adr`
- `accepted_values` on `hotel`, `meal`, `market_segment`, `deposit_type`, `customer_type`, `reservation_status`
- Custom: `adr >= 0` and `adr <= 1000` on non-quarantined rows
- Custom: `adults + children + babies > 0` on non-quarantined rows
- Custom: `is_canceled = 1` exactly when `reservation_status in ('Canceled', 'No-Show')`
- Volume check: each daily extract has more than 0 rows (the real minimum is 19)

## FX rates (Frankfurter API)

| # | Finding | Decision | Where |
|---|---|---|---|
| 1 | Rates only on business days: 559 of 793 days have a rate | Build a full calendar and carry the last known rate forward to weekends and holidays (standard practice) | intermediate |
| 2 | Response is nested JSON (date -> currency -> rate) | Load as VARIANT in Snowflake, flatten with `LATERAL FLATTEN` | staging |
| 3 | API can be down | Script retries 3 times, then fails loudly; freshness test catches a missing day | ingestion + test |
