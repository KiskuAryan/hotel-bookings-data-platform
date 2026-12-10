"""Unit tests for the parts of the ingestion code that need no cloud access."""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ingestion"))
import pipeline  # noqa: E402
import replay_bookings  # noqa: E402


def write_csv(tmp_path: Path, header: list[str]) -> Path:
    path = tmp_path / "bookings_2015-07-01.csv"
    path.write_text(",".join(header) + "\n" + ",".join("x" for _ in header) + "\n")
    return path


def test_arrival_date_is_built_from_three_columns():
    row = {"arrival_date_year": "2016", "arrival_date_month": "February", "arrival_date_day_of_month": "29"}
    assert replay_bookings.arrival_date_of(row) == date(2016, 2, 29)


def test_header_matching_contract_passes(tmp_path):
    pipeline.check_bookings_header(write_csv(tmp_path, pipeline.EXPECTED_BOOKING_COLUMNS))


def test_added_column_fails(tmp_path):
    with pytest.raises(ValueError, match="added=\\['new_col'\\]"):
        pipeline.check_bookings_header(write_csv(tmp_path, pipeline.EXPECTED_BOOKING_COLUMNS + ["new_col"]))


def test_missing_column_fails(tmp_path):
    with pytest.raises(ValueError, match="missing=\\['adr'\\]"):
        cols = [c for c in pipeline.EXPECTED_BOOKING_COLUMNS if c != "adr"]
        pipeline.check_bookings_header(write_csv(tmp_path, cols))


def test_reordered_columns_fail(tmp_path):
    cols = pipeline.EXPECTED_BOOKING_COLUMNS[:]
    cols[0], cols[1] = cols[1], cols[0]
    with pytest.raises(ValueError, match="different order"):
        pipeline.check_bookings_header(write_csv(tmp_path, cols))


class FakeCursor:
    def __init__(self, description, rows):
        self.description = [(name,) for name in description]
        self._rows = rows

    def fetchall(self):
        return self._rows


def test_rows_loaded_sums_copy_result():
    cur = FakeCursor(["file", "status", "rows_parsed", "rows_loaded"], [("a", "LOADED", 5, 5), ("b", "LOADED", 3, 3)])
    assert pipeline.rows_loaded_from(cur) == 8


def test_rows_loaded_is_zero_when_no_files_processed():
    cur = FakeCursor(["status"], [("Copy executed with 0 files processed.",)])
    assert pipeline.rows_loaded_from(cur) == 0
