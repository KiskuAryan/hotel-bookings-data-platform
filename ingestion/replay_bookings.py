"""Replay the static hotel bookings CSV as a daily feed.

The source dataset is a single historical file, but a real pipeline receives data every
day. This script cuts the file into one "daily extract" per arrival date and lands it in
a date-partitioned folder, the same layout it will have in S3:

    landing/bookings/arrival_date=2015-07-01/bookings_2015-07-01.csv

Design choices:
- Rows are copied byte-for-byte as they appear in the source (same columns, same
  "NULL" strings, same duplicates). The raw layer must reflect the source exactly;
  cleaning happens in dbt staging, where it is visible and tested.
- Each date always produces the same file path, so replaying a date twice overwrites
  it instead of duplicating it (idempotent).
- `--next` keeps a small state file with the last replayed date, so a scheduled job can
  simply call `--next` once per run, like a real daily extract.

Usage:
    python ingestion/replay_bookings.py --date 2015-07-01
    python ingestion/replay_bookings.py --next
    python ingestion/replay_bookings.py --start 2015-07-01 --end 2015-07-31   # backfill
"""

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = PROJECT_ROOT / "data" / "raw" / "hotel_bookings.csv"
LANDING_DIR = PROJECT_ROOT / "landing" / "bookings"
STATE_FILE = PROJECT_ROOT / ".state" / "last_replayed_date.txt"

REQUIRED_COLUMNS = {"arrival_date_year", "arrival_date_month", "arrival_date_day_of_month"}


def arrival_date_of(row: dict) -> date:
    """The source splits the date into year / month name ("July") / day columns."""
    month_number = datetime.strptime(row["arrival_date_month"], "%B").month
    return date(int(row["arrival_date_year"]), month_number, int(row["arrival_date_day_of_month"]))


def read_source(source: Path) -> tuple[list[str], dict[date, list[dict]]]:
    """Read the CSV once and group rows by arrival date."""
    if not source.exists():
        sys.exit(f"Source file not found: {source}\nSee README.md for how to get the dataset.")

    rows_by_date: dict[date, list[dict]] = defaultdict(list)
    with source.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"Source file is missing columns: {sorted(missing)}")
        for row in reader:
            rows_by_date[arrival_date_of(row)].append(row)
    return list(reader.fieldnames), rows_by_date


def land_day(day: date, header: list[str], rows: list[dict]) -> Path:
    """Write one day's extract. Days with no arrivals still get a header-only file,
    so downstream can tell 'no bookings that day' apart from 'extract never ran'."""
    out_dir = LANDING_DIR / f"arrival_date={day.isoformat()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"bookings_{day.isoformat()}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


def read_state() -> date | None:
    if STATE_FILE.exists():
        return date.fromisoformat(STATE_FILE.read_text().strip())
    return None


def write_state(day: date) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(day.isoformat())


def resolve_dates(args: argparse.Namespace, available: list[date]) -> list[date]:
    first, last = available[0], available[-1]
    if args.date:
        return [args.date]
    if args.start:
        end = args.end or args.start
        return [args.start + timedelta(days=i) for i in range((end - args.start).days + 1)]
    # --next
    previous = read_state()
    next_day = first if previous is None else previous + timedelta(days=1)
    if next_day > last:
        print(f"Replay finished: all dates up to {last} have been landed.")
        return []
    return [next_day]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--date", type=date.fromisoformat, help="Land a single arrival date")
    mode.add_argument("--start", type=date.fromisoformat, help="Backfill start date (use with --end)")
    mode.add_argument("--next", action="store_true", help="Land the day after the last replayed date")
    parser.add_argument("--end", type=date.fromisoformat, help="Backfill end date (inclusive)")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Path to the source CSV")
    args = parser.parse_args()
    if args.end and not args.start:
        parser.error("--end requires --start")
    if args.start and args.end and args.start > args.end:
        parser.error("--start must be on or before --end")
    return args


def main() -> None:
    args = parse_args()
    header, rows_by_date = read_source(args.source)
    available = sorted(rows_by_date)
    days = resolve_dates(args, available)

    for day in days:
        if not available[0] <= day <= available[-1]:
            print(f"Warning: {day} is outside the dataset range {available[0]}..{available[-1]}", file=sys.stderr)
        rows = rows_by_date.get(day, [])
        out_path = land_day(day, header, rows)
        print(f"{day}: {len(rows):>4} rows -> {out_path.relative_to(PROJECT_ROOT)}")

    if args.next and days:
        write_state(days[-1])


if __name__ == "__main__":
    main()
