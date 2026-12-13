"""Publish the dashboard tables to Google Sheets, the data source of the Looker Studio dashboard.

Looker Studio has no free native Snowflake connector, so the daily job copies the small,
pre-aggregated dashboard tables (rpt_* in MARTS, a few thousand rows each) into one Google
Sheet, one tab per table. Looker Studio reads the Sheet with its built-in connector.

Tabs written:
    rpt_daily_hotel_kpis, rpt_daily_segment_mix, rpt_monthly_source_markets,
    agg_monthly_cancellations    replaced in full on every run
    ai_summaries                 one row per arrival day from daily_summary.py (upserted)
    _export_info                 when the export ran, data as of, rows per tab

Each tab is resized to the data and overwritten, so a re-run never leaves stale rows.
Values that a spreadsheet would read as a formula (=, +, -, @) are written as text.

Auth: Google Application Default Credentials with the Sheets scope. On GitHub Actions this
is Workload Identity Federation (no key file); locally, a service-account key in
GOOGLE_APPLICATION_CREDENTIALS. The Sheet must be shared with the service account (Editor).

Usage:
    python reporting/export_to_sheets.py --summary summary.json       # needs GOOGLE_SHEET_ID
    python reporting/export_to_sheets.py --csv-dir data/exports       # no Google: CSV files
"""

import argparse
import csv
import json
import logging
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TABLES = {  # table -> sort order (keeps the Sheet readable for people who open it)
    "rpt_daily_hotel_kpis": "arrival_date, hotel_name",
    "rpt_daily_segment_mix": "arrival_date, hotel_name, market_segment, distribution_channel, customer_type",
    "rpt_monthly_source_markets": "month_start, hotel_name, country_code",
    "agg_monthly_cancellations": "arrival_month, hotel_name, market_segment, deposit_type",
}
SUMMARY_TAB = "ai_summaries"
SUMMARY_COLUMNS = ["report_day", "headline", "drivers", "watch_item", "source", "model", "generated_at"]
INFO_TAB = "_export_info"
SHEET_CELL_LIMIT = 10_000_000  # Google Sheets' per-spreadsheet limit

log = logging.getLogger("export_to_sheets")


# -----------------------------------------------------------------------------
# Building tab contents (pure functions)
# -----------------------------------------------------------------------------
def to_cell(value):
    """A warehouse value as a spreadsheet cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value  # never let data become a formula
    return value


def summary_rows(existing: list[list], summary: dict) -> list[list]:
    """Upsert today's summary into the ai_summaries tab: one row per report_day, newest first."""
    new = [
        summary["report_day"],
        summary["headline"],
        "\n".join(f"- {d}" for d in summary["drivers"]),
        summary["watch_item"],
        summary["source"],
        summary.get("model") or "",
        summary["generated_at"],
    ]
    kept = [row for row in existing[1:] if row and row[0] != summary["report_day"]]
    rows = sorted(kept + [new], key=lambda r: r[0], reverse=True)
    return [SUMMARY_COLUMNS] + rows


def info_rows(schema: str, tabs: dict[str, list[list]], latest_day) -> list[list]:
    rows = [
        ["key", "value"],
        ["exported_at_utc", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")],
        ["latest_arrival_date", to_cell(latest_day)],
        ["source", schema],
    ]
    rows += [[f"rows_{name}", len(values) - 1] for name, values in tabs.items()]
    return rows


# -----------------------------------------------------------------------------
# Destinations
# -----------------------------------------------------------------------------
class SheetsDestination:
    def __init__(self, sheet_id: str):
        import google.auth
        import gspread

        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.gspread = gspread
        self.spreadsheet = gspread.authorize(credentials).open_by_key(sheet_id)

    def _worksheet(self, name: str, rows: int, cols: int):
        try:
            return self.spreadsheet.worksheet(name)
        except self.gspread.exceptions.WorksheetNotFound:
            return self.spreadsheet.add_worksheet(name, rows=rows, cols=cols)

    def read(self, name: str) -> list[list]:
        try:
            return self.spreadsheet.worksheet(name).get_all_values()
        except self.gspread.exceptions.WorksheetNotFound:
            return []

    def write(self, name: str, values: list[list], as_text: bool = False) -> None:
        rows, cols = max(len(values), 1), max(len(values[0]) if values else 1, 1)
        ws = self._worksheet(name, rows, cols)
        ws.resize(rows=rows, cols=cols)
        option = self.gspread.utils.ValueInputOption
        ws.update(
            values=values,
            range_name="A1",
            # USER_ENTERED so ISO dates and numbers arrive typed (Looker Studio infers types);
            # RAW for free text (the AI summaries), so nothing in it is ever interpreted.
            value_input_option=option.raw if as_text else option.user_entered,
        )
        ws.freeze(rows=1)


class CsvDestination:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def read(self, name: str) -> list[list]:
        path = self.directory / f"{name}.csv"
        if not path.exists():
            return []
        with path.open(newline="") as f:
            return list(csv.reader(f))

    def write(self, name: str, values: list[list], as_text: bool = False) -> None:
        with (self.directory / f"{name}.csv").open("w", newline="") as f:
            csv.writer(f).writerows(values)


# -----------------------------------------------------------------------------
# Export
# -----------------------------------------------------------------------------
def read_table(cur, schema: str, table: str, order_by: str) -> list[list]:
    cur.execute(f"select * from {schema}.{table} order by {order_by}")
    header = [c[0].lower() for c in cur.description]
    return [header] + [[to_cell(v) for v in row] for row in cur.fetchall()]


def export(cur, schema: str, destination, summary: dict | None) -> dict[str, int]:
    tabs = {table: read_table(cur, schema, table, order) for table, order in TABLES.items()}
    cells = sum(len(v) * len(v[0]) for v in tabs.values())
    if cells > SHEET_CELL_LIMIT * 0.8:
        raise RuntimeError(f"{cells:,} cells is close to the Google Sheets limit; aggregate further first")

    for name, values in tabs.items():
        destination.write(name, values)
        log.info("Wrote %s: %d rows", name, len(values) - 1)

    if summary:
        destination.write(SUMMARY_TAB, summary_rows(destination.read(SUMMARY_TAB), summary), as_text=True)
        log.info("Upserted %s for %s (%s)", SUMMARY_TAB, summary["report_day"], summary["source"])

    latest = max((row[0] for row in tabs["rpt_daily_hotel_kpis"][1:]), default=None)
    destination.write(INFO_TAB, info_rows(schema, tabs, latest))
    return {name: len(values) - 1 for name, values in tabs.items()}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--summary", type=Path, help="JSON written by daily_summary.py --output")
    p.add_argument("--csv-dir", type=Path, help="write CSV files here instead of Google Sheets")
    return p.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    common.quiet_libraries()
    args = parse_args()
    common.load_dotenv()

    summary = json.loads(args.summary.read_text()) if args.summary and args.summary.exists() else None
    if args.csv_dir:
        destination = CsvDestination(args.csv_dir)
    else:
        destination = SheetsDestination(common.require_env("GOOGLE_SHEET_ID"))

    con = common.connect_snowflake("export_to_sheets")
    try:
        counts = export(con.cursor(), common.marts_schema(), destination, summary)
    finally:
        con.close()
    log.info("Export done: %s", ", ".join(f"{k}={v:,}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
