"""Ingestion pipeline: land source data in S3 and load it into Snowflake RAW.

Two pipelines:
    bookings  one arrival day per run: replay -> S3 -> COPY INTO RAW.BOOKINGS.HOTEL_BOOKINGS
    fx        a date range per run:    API    -> S3 -> COPY INTO RAW.FX.EUR_RATES

Every run writes a row to RAW.OPS.PIPELINE_RUNS (running -> success | failed), so the
warehouse itself records what was loaded, when, how many rows, and why a run failed.

Design choices:
- Idempotent loads. Each run deletes the rows previously loaded from the same file and
  re-copies it, inside one transaction. Re-running a day replaces it; it never
  duplicates it, and a failed run leaves the table exactly as it was.
- Row-count reconciliation. The number of rows loaded must equal the number of rows
  written to the file, or the transaction is rolled back and the run marked failed.
- State lives in the warehouse. `--next` asks PIPELINE_RUNS for the last successful
  day, so the job needs no local state and can run on any machine (e.g. CI).

Usage:
    python ingestion/pipeline.py bookings --next
    python ingestion/pipeline.py bookings --date 2015-07-01
    python ingestion/pipeline.py bookings --start 2015-07-01 --end 2015-07-31
    python ingestion/pipeline.py fx --start 2015-07-01 --end 2017-08-31
"""

import argparse
import csv
import logging
import os
import sys
import uuid
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import boto3
import snowflake.connector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_fx_rates  # noqa: E402
import replay_bookings  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIRST_ARRIVAL_DATE = date(2015, 7, 1)

# The data contract for a bookings file: exact column names, in this order. Must match
# RAW.BOOKINGS.HOTEL_BOOKINGS (infra/snowflake/02_raw_tables.sql).
EXPECTED_BOOKING_COLUMNS = [
    "hotel", "is_canceled", "lead_time", "arrival_date_year", "arrival_date_month",
    "arrival_date_week_number", "arrival_date_day_of_month", "stays_in_weekend_nights",
    "stays_in_week_nights", "adults", "children", "babies", "meal", "country",
    "market_segment", "distribution_channel", "is_repeated_guest", "previous_cancellations",
    "previous_bookings_not_canceled", "reserved_room_type", "assigned_room_type",
    "booking_changes", "deposit_type", "agent", "company", "days_in_waiting_list",
    "customer_type", "adr", "required_car_parking_spaces", "total_of_special_requests",
    "reservation_status", "reservation_status_date",
]
BOOKING_COLUMNS = len(EXPECTED_BOOKING_COLUMNS)

log = logging.getLogger("pipeline")


# -----------------------------------------------------------------------------
# Configuration and connections
# -----------------------------------------------------------------------------
def load_dotenv(path: Path = PROJECT_ROOT / ".env") -> None:
    """Minimal .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Missing setting {name}. Set it in .env (see .env.example) or the environment.")
    return value


def connect_snowflake() -> snowflake.connector.SnowflakeConnection:
    """Always runs as LOADER on LOADING_WH: the pipeline can only touch RAW.
    Secondary roles are switched off, otherwise a user's DEFAULT_SECONDARY_ROLES = ALL
    would silently add the privileges of every other role it holds (see INCIDENTS.md)."""
    con = _connect()
    con.cursor().execute("USE SECONDARY ROLES NONE")
    return con


def _connect() -> snowflake.connector.SnowflakeConnection:
    common = dict(
        role="LOADER",
        warehouse="LOADING_WH",
        session_parameters={"QUERY_TAG": "ingestion_pipeline"},
        enable_server_session_keep_alive_auto_detection=False,
    )
    if os.environ.get("SNOWFLAKE_ACCOUNT"):  # CI: service user with key-pair auth
        return snowflake.connector.connect(
            account=require_env("SNOWFLAKE_ACCOUNT"),
            user=require_env("SNOWFLAKE_USER"),
            authenticator="SNOWFLAKE_JWT",
            private_key_file=require_env("SNOWFLAKE_PRIVATE_KEY_PATH"),
            **common,
        )
    return snowflake.connector.connect(  # local: named connection in ~/.snowflake/config.toml
        connection_name=os.environ.get("SNOWFLAKE_CONNECTION_NAME", "hotel_admin"), **common
    )


# -----------------------------------------------------------------------------
# Run log
# -----------------------------------------------------------------------------
@contextmanager
def logged_run(cur, pipeline: str, partition_key: str):
    """Record a run in RAW.OPS.PIPELINE_RUNS. The body fills in `stats`.
    The log rows are written outside the load transaction, so a failure is recorded
    even though the load itself is rolled back."""
    run_id = str(uuid.uuid4())
    stats = {"files_loaded": 0, "rows_loaded": 0}
    cur.execute(
        "INSERT INTO RAW.OPS.PIPELINE_RUNS (run_id, pipeline, partition_key, started_at, status) "
        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP(), 'running')",
        (run_id, pipeline, partition_key),
    )
    try:
        yield stats
    except Exception as exc:
        cur.execute(
            "UPDATE RAW.OPS.PIPELINE_RUNS SET status = 'failed', finished_at = CURRENT_TIMESTAMP(), "
            "error_message = %s WHERE run_id = %s",
            (f"{type(exc).__name__}: {exc}"[:2000], run_id),
        )
        log.error("%s %s FAILED (run %s): %s", pipeline, partition_key, run_id[:8], exc)
        raise
    cur.execute(
        "UPDATE RAW.OPS.PIPELINE_RUNS SET status = 'success', finished_at = CURRENT_TIMESTAMP(), "
        "files_loaded = %s, rows_loaded = %s WHERE run_id = %s",
        (stats["files_loaded"], stats["rows_loaded"], run_id),
    )


@contextmanager
def transaction(cur):
    cur.execute("BEGIN")
    try:
        yield
    except Exception:
        cur.execute("ROLLBACK")
        raise
    cur.execute("COMMIT")


def rows_loaded_from(cur) -> int:
    """Sum rows_loaded over the result of a COPY INTO (one row per file)."""
    columns = [c[0].lower() for c in cur.description]
    if "rows_loaded" not in columns:  # "Copy executed with 0 files processed."
        return 0
    idx = columns.index("rows_loaded")
    return sum(row[idx] or 0 for row in cur.fetchall())


# -----------------------------------------------------------------------------
# Bookings
# -----------------------------------------------------------------------------
def check_bookings_header(path: Path) -> None:
    """Fail before loading if the file's columns differ from the contract.

    Needed because COPY INTO with a SELECT ($1..$32) ignores ERROR_ON_COLUMN_COUNT_MISMATCH:
    an added column would be silently dropped, and an inserted one would shift every
    value after it into the wrong column. (Found by testing; see INCIDENTS.md.)
    """
    with path.open(newline="", encoding="utf-8") as f:
        header = next(csv.reader(f), [])
    if header != EXPECTED_BOOKING_COLUMNS:
        added = [c for c in header if c not in EXPECTED_BOOKING_COLUMNS]
        missing = [c for c in EXPECTED_BOOKING_COLUMNS if c not in header]
        detail = f"added={added} missing={missing}" if added or missing else "same columns, different order"
        raise ValueError(f"Schema mismatch in {path.name}: {detail}")


def load_bookings_day(day: date, header, rows, s3, bucket: str, cur) -> None:
    file_name = f"bookings_{day.isoformat()}.csv"
    s3_key = f"bookings/arrival_date={day.isoformat()}/{file_name}"
    source_columns = ", ".join(f"${i}" for i in range(1, BOOKING_COLUMNS + 1))

    with logged_run(cur, "bookings", day.isoformat()) as stats:
        local_path = replay_bookings.land_day(day, header, rows)
        check_bookings_header(local_path)
        s3.upload_file(str(local_path), bucket, s3_key)

        with transaction(cur):
            cur.execute("DELETE FROM RAW.BOOKINGS.HOTEL_BOOKINGS WHERE _source_file = %s", (s3_key,))
            replaced = cur.rowcount
            cur.execute(f"""
                COPY INTO RAW.BOOKINGS.HOTEL_BOOKINGS
                FROM (
                    SELECT {source_columns},
                           METADATA$FILENAME, METADATA$FILE_ROW_NUMBER,
                           METADATA$FILE_LAST_MODIFIED, CURRENT_TIMESTAMP()
                    FROM @RAW.BOOKINGS.S3_BOOKINGS_STAGE/arrival_date={day.isoformat()}/
                )
                FILES = ('{file_name}')
                FORCE = TRUE                -- we already removed the old copy ourselves
                ON_ERROR = ABORT_STATEMENT  -- one bad line fails the whole file
            """)
            loaded = rows_loaded_from(cur)
            if loaded != len(rows):
                raise ValueError(f"Row count mismatch: file has {len(rows)} rows, COPY loaded {loaded}")

        stats.update(files_loaded=1, rows_loaded=loaded)
        note = f" (replaced {replaced} existing rows)" if replaced else ""
        log.info("bookings %s: %d rows loaded%s", day, loaded, note)


def next_bookings_day(cur) -> date:
    cur.execute(
        "SELECT MAX(TRY_TO_DATE(partition_key)) FROM RAW.OPS.PIPELINE_RUNS "
        "WHERE pipeline = 'bookings' AND status = 'success'"
    )
    last = cur.fetchone()[0]
    return FIRST_ARRIVAL_DATE if last is None else last + timedelta(days=1)


def run_bookings(args, s3, bucket: str, cur) -> int:
    header, rows_by_date = replay_bookings.read_source(replay_bookings.DEFAULT_SOURCE)
    last_available = max(rows_by_date)

    if args.next:
        days = [next_bookings_day(cur)]
        if days[0] > last_available:
            log.info("Nothing to do: every day up to %s is loaded", last_available)
            return 0
    elif args.date:
        days = [args.date]
    else:
        end = args.end or args.start
        days = [args.start + timedelta(days=i) for i in range((end - args.start).days + 1)]

    failures = 0
    for day in days:
        try:
            load_bookings_day(day, header, rows_by_date.get(day, []), s3, bucket, cur)
        except Exception:
            failures += 1
            if not args.continue_on_error:
                break
    return failures


# -----------------------------------------------------------------------------
# FX rates
# -----------------------------------------------------------------------------
def run_fx(args, s3, bucket: str, cur) -> int:
    file_name = f"eur_rates_{args.start.isoformat()}_{args.end.isoformat()}.json"
    s3_key = f"fx_rates/{file_name}"
    try:
        with logged_run(cur, "fx_rates", f"{args.start}..{args.end}") as stats:
            payload = fetch_fx_rates.fetch_rates(args.start, args.end)
            fetch_fx_rates.validate_response(payload, args.start, args.end)
            local_path = fetch_fx_rates.land_response(payload, args.start, args.end)
            s3.upload_file(str(local_path), bucket, s3_key)

            with transaction(cur):
                cur.execute("DELETE FROM RAW.FX.EUR_RATES WHERE _source_file = %s", (s3_key,))
                cur.execute(f"""
                    COPY INTO RAW.FX.EUR_RATES (raw_payload, _source_file, _source_file_last_modified, _loaded_at)
                    FROM (
                        SELECT $1, METADATA$FILENAME, METADATA$FILE_LAST_MODIFIED, CURRENT_TIMESTAMP()
                        FROM @RAW.FX.S3_FX_STAGE
                    )
                    FILES = ('{file_name}')
                    FORCE = TRUE
                    ON_ERROR = ABORT_STATEMENT
                """)
                if rows_loaded_from(cur) != 1:
                    raise ValueError("Expected exactly 1 JSON document to load")

            stats.update(files_loaded=1, rows_loaded=1)
            log.info("fx_rates %s..%s: %d days of rates loaded", args.start, args.end, len(payload["rates"]))
    except Exception:
        return 1
    return 0


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="pipeline", required=True)

    b = sub.add_parser("bookings", help="Load daily bookings extracts")
    mode = b.add_mutually_exclusive_group(required=True)
    mode.add_argument("--next", action="store_true", help="Day after the last successful load")
    mode.add_argument("--date", type=date.fromisoformat, help="A single arrival date")
    mode.add_argument("--start", type=date.fromisoformat, help="Backfill start (with --end)")
    b.add_argument("--end", type=date.fromisoformat, help="Backfill end, inclusive")
    b.add_argument("--continue-on-error", action="store_true", help="Keep going after a failed day")

    f = sub.add_parser("fx", help="Load EUR exchange rates for a date range")
    f.add_argument("--start", type=date.fromisoformat, required=True)
    f.add_argument("--end", type=date.fromisoformat, required=True)

    args = parser.parse_args()
    if args.start and args.end and args.start > args.end:
        parser.error("--start must be on or before --end")
    if args.pipeline == "bookings" and args.end and not args.start:
        parser.error("--end requires --start")
    return args


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("snowflake").setLevel(logging.WARNING)
    # The connector's core probes AWS credential sources it doesn't need for key-pair auth
    # and warns when they are absent: harmless noise for this pipeline.
    logging.getLogger("snowflake.connector._core").setLevel(logging.ERROR)
    logging.getLogger("botocore").setLevel(logging.WARNING)
    load_dotenv()
    args = parse_args()

    bucket = require_env("LANDING_BUCKET")
    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-southeast-2"))

    with connect_snowflake() as con:
        cur = con.cursor()
        runner = run_bookings if args.pipeline == "bookings" else run_fx
        failures = runner(args, s3, bucket, cur)

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
