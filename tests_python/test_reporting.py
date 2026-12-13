"""Unit tests for the reporting jobs: no Snowflake, Gemini or Google access needed."""

import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reporting"))
import daily_summary as ds  # noqa: E402
import export_to_sheets as ex  # noqa: E402

REPORT_DAY = date(2017, 7, 5)


def day_row(day, hotel, bookings, canceled, nights, revenue_thb, fx_carried=False):
    return {
        "arrival_date": day, "hotel_name": hotel, "bookings": bookings, "bookings_canceled": canceled,
        "room_nights_sold": nights, "room_revenue_thb": revenue_thb, "room_revenue_usd": revenue_thb / 34,
        "used_carried_forward_fx_rate": fx_carried,
    }


@pytest.fixture
def facts():
    last_week = REPORT_DAY - timedelta(days=7)
    daily = [
        day_row(REPORT_DAY, "City Hotel", 100, 50, 120, 600_000.0),
        day_row(REPORT_DAY, "Resort Hotel", 40, 10, 100, 500_000.0, fx_carried=True),
        day_row(last_week, "City Hotel", 200, 100, 240, 1_200_000.0),
        day_row(last_week, "Resort Hotel", 40, 20, 100, 400_000.0),
        day_row(REPORT_DAY - timedelta(days=1), "City Hotel", 150, 30, 200, 900_000.0),
    ]
    segments = [
        {"arrival_date": REPORT_DAY, "market_segment": "Online TA", "room_revenue_thb": 700_000.0},
        {"arrival_date": last_week, "market_segment": "Online TA", "room_revenue_thb": 650_000.0},
        {"arrival_date": REPORT_DAY, "market_segment": "Groups", "room_revenue_thb": 100_000.0},
        {"arrival_date": last_week, "market_segment": "Groups", "room_revenue_thb": 600_000.0},
    ]
    return ds.build_facts(REPORT_DAY, daily, segments)


# -----------------------------------------------------------------------------
# Facts
# -----------------------------------------------------------------------------
def test_totals_and_rates_are_computed_from_sums(facts):
    day = facts["all_hotels"]["report_day"]
    assert day["bookings"] == 140
    assert day["room_revenue_thb"] == 1_100_000
    assert day["cancellation_rate_pct"] == round(100 * 60 / 140, 1)  # 60/140, not mean of 50% and 25%
    assert day["adr_thb"] == 5_000  # 1,100,000 / 220 nights


def test_week_on_week_changes(facts):
    change = facts["all_hotels"]["change_vs_same_weekday_last_week"]
    assert change["room_revenue_thb_pct"] == round(100 * (1_100_000 - 1_600_000) / 1_600_000, 1)
    assert change["cancellation_rate_change_pts"] == round(42.9 - 50.0, 1)


def test_28_day_average_is_per_day_with_data(facts):
    avg = facts["all_hotels"]["daily_average_previous_28_days"]
    # two days with data before the report day: last week (240 bookings) and yesterday (150)
    assert avg["bookings"] == 195.0


def test_segment_moves_sorted_by_size(facts):
    moves = facts["market_segments_biggest_revenue_moves_vs_last_week"]
    assert [m["market_segment"] for m in moves] == ["Groups", "Online TA"]
    assert moves[0]["room_revenue_thb_change"] == -500_000


def test_fx_carry_forward_is_noted(facts):
    assert any("exchange rate" in n for n in facts["data_notes"])


def test_missing_last_week_is_noted():
    facts = ds.build_facts(REPORT_DAY, [day_row(REPORT_DAY, "City Hotel", 10, 1, 5, 1000.0)], [])
    assert facts["all_hotels"]["change_vs_same_weekday_last_week"] is None
    assert any("same weekday last week" in n for n in facts["data_notes"])


# -----------------------------------------------------------------------------
# Number check
# -----------------------------------------------------------------------------
def test_copied_and_rounded_numbers_pass(facts):
    text = "Revenue THB 1,100,000, down 31.3% vs last week; 42.9% cancelled (42.86 -> 43%); Groups THB -500,000."
    assert ds.ungrounded_numbers(text.replace(" (42.86 -> 43%)", ""), facts) == []
    assert ds.ungrounded_numbers("cancellation rate 43%", facts) == []


def test_dates_and_window_lengths_pass(facts):
    assert ds.ungrounded_numbers("Arrivals on 5 July 2017 vs the 28-day average and 7 days ago", facts) == []


def test_invented_or_calculated_numbers_fail(facts):
    # 500,000 + 600,000 = 1,100,000 is in the facts, but 1,700,000 is not
    assert ds.ungrounded_numbers("Revenue THB 1,700,000 and 12.5% growth", facts) == ["1,700,000", "12.5"]


def test_template_note_uses_only_fact_numbers(facts):
    s = ds.template_summary(facts)
    assert ds.ungrounded_numbers(" ".join([s.headline, *s.drivers, s.watch_item]), facts) == []


# -----------------------------------------------------------------------------
# Gemini drafting (fake client)
# -----------------------------------------------------------------------------
class FakeClient:
    """Returns the queued responses in order; records the prompts it was sent."""

    def __init__(self, *responses):
        self.responses, self.prompts = list(responses), []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, model, contents, config):
        self.prompts.append(contents)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(parsed=item, text=item.model_dump_json())


GOOD = ds.Summary(
    headline="Room revenue THB 1,100,000, down 31.3% on last Wednesday.",
    drivers=["Groups revenue fell by THB 500,000.", "City Hotel cancellation rate was 50%."],
    watch_item="THB figures use a carried-forward exchange rate.",
)
INVENTED = ds.Summary(headline="Revenue down THB 523,456.", drivers=["Groups fell."], watch_item="None.")


def test_good_draft_is_accepted(facts):
    summary, reason = ds.draft_with_gemini(facts, FakeClient(GOOD), "test-model")
    assert summary == GOOD and reason is None


def test_ungrounded_draft_is_retried_with_feedback(facts):
    client = FakeClient(INVENTED, GOOD)
    summary, _ = ds.draft_with_gemini(facts, client, "test-model")
    assert summary == GOOD
    assert "523,456" in client.prompts[1]


def test_two_bad_drafts_fall_back(facts):
    summary, reason = ds.draft_with_gemini(facts, FakeClient(INVENTED, INVENTED), "test-model")
    assert summary is None and "523,456" in reason


def test_client_error_is_not_retried(facts):
    client = FakeClient(errors.ClientError(400, {"error": {"message": "API key not valid"}}), GOOD)
    summary, reason = ds.draft_with_gemini(facts, client, "test-model")
    assert summary is None and "rejected" in reason and len(client.prompts) == 1


def test_server_error_is_retried(facts):
    client = FakeClient(errors.ServerError(503, {"error": {"message": "overloaded"}}), GOOD)
    summary, _ = ds.draft_with_gemini(facts, client, "test-model")
    assert summary == GOOD


def test_no_api_key_uses_template(facts, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = ds.summarise(facts)
    assert result["source"] == "template" and result["fallback_reason"] == "GEMINI_API_KEY not set"
    assert "Daily commercial summary" in ds.render(result)


def test_gemini_result_is_labelled(facts):
    result = ds.summarise(facts, client=FakeClient(GOOD))
    assert result["source"] == "gemini" and result["headline"] == GOOD.headline
    assert "every number checked" in ds.render(result)


def test_webhook_requires_https():
    with pytest.raises(ValueError):
        ds.post_to_webhook("http://example.com/hook", "text")


# -----------------------------------------------------------------------------
# Sheets export
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value, cell",
    [
        (None, ""),
        (True, "TRUE"),
        (Decimal("12"), 12),
        (Decimal("12.50"), 12.5),
        (date(2017, 7, 5), "2017-07-05"),
        ("Online TA", "Online TA"),
        ("=IMPORTXML(...)", "'=IMPORTXML(...)"),
        ("-1", "'-1"),
    ],
)
def test_to_cell(value, cell):
    assert ex.to_cell(value) == cell


def summary_for(day, headline):
    return {"report_day": day, "headline": headline, "drivers": ["a", "b"], "watch_item": "w",
            "source": "gemini", "model": "m", "generated_at": "now"}


def test_summary_upsert_replaces_same_day_and_sorts_newest_first():
    rows = ex.summary_rows([], summary_for("2017-07-04", "old day"))
    rows = ex.summary_rows(rows, summary_for("2017-07-05", "first try"))
    rows = ex.summary_rows(rows, summary_for("2017-07-05", "re-run"))
    assert rows[0] == ex.SUMMARY_COLUMNS
    assert [(r[0], r[1]) for r in rows[1:]] == [("2017-07-05", "re-run"), ("2017-07-04", "old day")]
    assert rows[1][2] == "- a\n- b"


class FakeCursor:
    def __init__(self, tables):
        self.tables, self.description, self._rows = tables, None, []

    def execute(self, sql, params=None):
        name = sql.split(" from ")[1].split()[0].split(".")[-1]
        header, rows = self.tables[name]
        self.description = [(h.upper(),) for h in header]
        self._rows = rows

    def fetchall(self):
        return self._rows


def test_export_writes_every_tab(tmp_path):
    tables = {name: (["arrival_date", "revenue"], [(date(2017, 7, 5), Decimal("1.5"))]) for name in ex.TABLES}
    destination = ex.CsvDestination(tmp_path)
    counts = ex.export(FakeCursor(tables), "ANALYTICS.MARTS", destination, summary_for("2017-07-05", "h"))

    assert counts == {name: 1 for name in ex.TABLES}
    assert destination.read("rpt_daily_hotel_kpis") == [["arrival_date", "revenue"], ["2017-07-05", "1.5"]]
    assert destination.read(ex.SUMMARY_TAB)[1][0] == "2017-07-05"
    info = dict(destination.read(ex.INFO_TAB)[1:])
    assert info["latest_arrival_date"] == "2017-07-05" and info["rows_rpt_daily_segment_mix"] == "1"
