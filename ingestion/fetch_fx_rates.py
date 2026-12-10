"""Fetch daily EUR exchange rates from the Frankfurter API and land the raw response.

The booking prices (ADR) in the dataset are in EUR. We pull EUR->THB and EUR->USD
rates so the marts can report revenue in Thai Baht and US Dollars.

Design choices:
- The API response is saved exactly as returned (raw JSON). Parsing/flattening happens
  later in Snowflake/dbt, so if our parsing logic has a bug we can re-run it without
  calling the API again.
- The output path is deterministic for a given date range, so re-running the same
  range overwrites the same file instead of creating duplicates (idempotent).
- The API publishes rates on business days only (no weekends/holidays). That gap is
  handled downstream in dbt, not here.

Usage:
    python ingestion/fetch_fx_rates.py --start 2015-07-01 --end 2017-08-31
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

API_BASE_URL = "https://api.frankfurter.dev/v1"
BASE_CURRENCY = "EUR"
QUOTE_CURRENCIES = ["THB", "USD"]
LANDING_DIR = Path(__file__).resolve().parent.parent / "landing" / "fx_rates"

MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 2


def fetch_rates(start: date, end: date) -> dict:
    """Call the Frankfurter time-series endpoint, retrying on transient errors."""
    url = (
        f"{API_BASE_URL}/{start.isoformat()}..{end.isoformat()}"
        f"?base={BASE_CURRENCY}&symbols={','.join(QUOTE_CURRENCIES)}"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "hotel-bookings-pipeline/0.1"})

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            # 4xx means our request is wrong: retrying will not help
            if 400 <= err.code < 500:
                raise
            print(f"Attempt {attempt}/{MAX_RETRIES} failed: HTTP {err.code}", file=sys.stderr)
        except urllib.error.URLError as err:
            print(f"Attempt {attempt}/{MAX_RETRIES} failed: {err.reason}", file=sys.stderr)

        if attempt < MAX_RETRIES:
            time.sleep(RETRY_BACKOFF_SECONDS * attempt)

    raise RuntimeError(f"FX API unreachable after {MAX_RETRIES} attempts: {url}")


def validate_response(payload: dict, start: date, end: date) -> None:
    """Basic sanity checks so a bad response fails loudly instead of landing silently."""
    if payload.get("base") != BASE_CURRENCY:
        raise ValueError(f"Unexpected base currency: {payload.get('base')}")
    rates = payload.get("rates")
    if not rates:
        raise ValueError("Response contains no rates")
    for day, day_rates in rates.items():
        missing = set(QUOTE_CURRENCIES) - set(day_rates)
        if missing:
            raise ValueError(f"{day} is missing currencies: {sorted(missing)}")
        if any(value <= 0 for value in day_rates.values()):
            raise ValueError(f"{day} has a non-positive rate: {day_rates}")
    # The API can snap the start to the nearest business day, so only check the range loosely
    first_day, last_day = min(rates), max(rates)
    if first_day > end.isoformat() or last_day < start.isoformat():
        raise ValueError(f"Returned range {first_day}..{last_day} is outside {start}..{end}")


def land_response(payload: dict, start: date, end: date) -> Path:
    """Write the raw response plus load metadata to the landing folder."""
    LANDING_DIR.mkdir(parents=True, exist_ok=True)
    out_path = LANDING_DIR / f"eur_rates_{start.isoformat()}_{end.isoformat()}.json"
    record = {
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": API_BASE_URL,
        "response": payload,
    }
    out_path.write_text(json.dumps(record, indent=2))
    return out_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    return args


def main() -> None:
    args = parse_args()
    payload = fetch_rates(args.start, args.end)
    validate_response(payload, args.start, args.end)
    out_path = land_response(payload, args.start, args.end)
    print(f"Landed {len(payload['rates'])} days of rates -> {out_path}")


if __name__ == "__main__":
    main()
