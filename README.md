# Hotel Bookings Data Platform

A small, production-style data pipeline on **Snowflake + dbt + AWS S3**, using real hotel
booking data and daily exchange rates to report revenue in THB and USD.

> Status: **Phase 1 complete** (Snowflake + AWS set up, S3 → Snowflake read verified). See [PLAN.md](PLAN.md) and [infra/README.md](infra/README.md).

## Repository layout

```
ingestion/
  replay_bookings.py     # replays the static CSV as one daily extract per arrival date
  fetch_fx_rates.py      # pulls EUR->THB/USD rates from the Frankfurter API (raw JSON)
exploration/
  profile_bookings.py    # profiles the raw CSV -> docs/data_profile.md
docs/
  data_profile.md            # generated profile of the raw data
  data_quality_findings.md   # every issue found, and how/where it is handled
infra/                   # Phase 1: Snowflake SQL, AWS IAM policies, setup guide
INCIDENTS.md             # real problems hit while building, and their fixes
```

## Getting started

Requires Python 3.10+. Phase 0 uses only the standard library.

1. Get the dataset (Hotel Booking Demand, Antonio, Almeida & Nunes, 2019):

   ```bash
   curl -fsSL -o data/raw/hotel_bookings.csv https://raw.githubusercontent.com/rfordatascience/tidytuesday/master/data/2020/2020-02-11/hotels.csv
   ```

2. Profile it:

   ```bash
   python3 exploration/profile_bookings.py
   ```

3. Land FX rates for the dataset's date range:

   ```bash
   python3 ingestion/fetch_fx_rates.py --start 2015-07-01 --end 2017-08-31
   ```

4. Replay bookings as a daily feed:

   ```bash
   python3 ingestion/replay_bookings.py --next                               # next day
   python3 ingestion/replay_bookings.py --start 2015-07-01 --end 2015-07-31  # backfill
   ```

Output goes to `landing/`, laid out exactly as it will be in S3:

```
landing/bookings/arrival_date=YYYY-MM-DD/bookings_YYYY-MM-DD.csv
landing/fx_rates/eur_rates_<start>_<end>.json
```

## Key design decisions

- **Raw stays raw.** Ingestion copies source data unchanged; all cleaning happens in dbt,
  where it is visible and tested.
- **Idempotent landing.** The same date always maps to the same file path, so re-running
  never creates duplicates.
- **Empty days still produce a file** (header only), so "no bookings" can be told apart
  from "the extract didn't run".
- **Replay by arrival date.** The source has no ingestion timestamp, so each arrival date
  is treated as one daily extract (like a daily check-in feed).
