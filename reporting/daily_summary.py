"""Daily commercial summary, written by Gemini from warehouse figures and fact-checked.

Replaces the manual "how did yesterday go" note. Each morning, after the marts are rebuilt:

  1. Facts.   SQL pulls the latest arrival day, the same weekday a week earlier and the
              28-day daily average, per hotel and in total, plus the market segments whose
              revenue moved most. All arithmetic (totals, rates, % changes) is done here,
              in Python, not by the model.
  2. Draft.   Gemini turns the facts into a short note (headline, 2-3 drivers, one thing to
              watch), returned as structured JSON.
  3. Check.   Every number in the draft must appear in the facts (rounding allowed). A
              draft with an invented or miscalculated number is sent back once with the
              offending numbers listed; if it fails again, a plain template note is used.
  4. Deliver. Printed, added to the GitHub Actions run summary, optionally posted to a chat
              webhook (Google Chat or Slack), and saved as JSON for the Sheets export, which
              shows it on the Looker Studio dashboard.

Only aggregated figures are sent to Gemini: no booking rows, no guest attributes.
Gemini being down, unconfigured or wrong never fails the job: the template note is used.

Usage:
    python reporting/daily_summary.py                    # latest arrival day
    python reporting/daily_summary.py --date 2017-07-14  # a specific day
    python reporting/daily_summary.py --output summary.json --no-post
"""

import argparse
import json
import logging
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

DEFAULT_MODEL = "gemini-3.8-flash"
BASELINE_DAYS = 28
TOP_SEGMENT_MOVES = 3

log = logging.getLogger("daily_summary")


# -----------------------------------------------------------------------------
# 1. Facts
# -----------------------------------------------------------------------------
def _metrics(rows: list[dict], days: int = 1) -> dict | None:
    """Sum additive measures over rows, then derive rates from the sums.
    With days > 1, counts and revenue are per-day averages; rates are unaffected."""
    if not rows:
        return None
    bookings = sum(r["bookings"] for r in rows)
    canceled = sum(r["bookings_canceled"] for r in rows)
    nights = sum(r["room_nights_sold"] for r in rows)
    revenue_thb = sum(r["room_revenue_thb"] for r in rows)
    revenue_usd = sum(r["room_revenue_usd"] for r in rows)
    def per_day(n):  # whole numbers for a single day, one decimal for an average
        return int(n) if days == 1 else round(n / days, 1)

    return {
        "bookings": per_day(bookings),
        "bookings_canceled": per_day(canceled),
        "cancellation_rate_pct": round(100 * canceled / bookings, 1) if bookings else None,
        "room_nights_sold": per_day(nights),
        "room_revenue_thb": round(revenue_thb / days),
        "room_revenue_usd": round(revenue_usd / days),
        "adr_thb": round(revenue_thb / nights) if nights else None,
    }


def _pct_change(new, old):
    if new is None or not old:
        return None
    return round(100 * (new - old) / old, 1)


def _changes(now: dict | None, then: dict | None) -> dict | None:
    if not now or not then:
        return None
    changes = {
        f"{name}_pct": _pct_change(now[name], then[name])
        for name in ("room_revenue_thb", "bookings", "room_nights_sold", "adr_thb")
    }
    if now["cancellation_rate_pct"] is not None and then["cancellation_rate_pct"] is not None:
        changes["cancellation_rate_change_pts"] = round(
            now["cancellation_rate_pct"] - then["cancellation_rate_pct"], 1
        )
    return changes


def _scope(rows: list[dict], report_date: date) -> dict:
    """Metrics for one hotel (or all hotels): the day, a week earlier, the 28-day average."""
    last_week = report_date - timedelta(days=7)
    baseline = [r for r in rows if report_date - timedelta(days=BASELINE_DAYS) <= r["arrival_date"] < report_date]
    baseline_days = len({r["arrival_date"] for r in baseline})

    today = _metrics([r for r in rows if r["arrival_date"] == report_date])
    week_ago = _metrics([r for r in rows if r["arrival_date"] == last_week])
    average = _metrics(baseline, days=baseline_days) if baseline_days else None
    return {
        "report_day": today,
        "same_weekday_last_week": week_ago,
        f"daily_average_previous_{BASELINE_DAYS}_days": average,
        "change_vs_same_weekday_last_week": _changes(today, week_ago),
        f"change_vs_{BASELINE_DAYS}_day_average": _changes(today, average),
    }


def build_facts(report_date: date, daily_rows: list[dict], segment_rows: list[dict]) -> dict:
    """Pure function: query results in, the fact sheet the model is allowed to use out.

    daily_rows:   arrival_date, hotel_name, bookings, bookings_canceled, room_nights_sold,
                  room_revenue_thb, room_revenue_usd, used_carried_forward_fx_rate
    segment_rows: arrival_date, market_segment, room_revenue_thb (report day and week before)
    """
    last_week = report_date - timedelta(days=7)
    hotels = sorted({r["hotel_name"] for r in daily_rows})

    by_segment: dict[str, dict] = {}
    for r in segment_rows:
        seg = by_segment.setdefault(r["market_segment"], {"today": 0.0, "last_week": 0.0})
        seg["today" if r["arrival_date"] == report_date else "last_week"] += r["room_revenue_thb"]
    moves = sorted(
        (
            {
                "market_segment": name,
                "room_revenue_thb_report_day": round(v["today"]),
                "room_revenue_thb_last_week": round(v["last_week"]),
                "room_revenue_thb_change": round(v["today"] - v["last_week"]),
            }
            for name, v in by_segment.items()
        ),
        key=lambda m: abs(m["room_revenue_thb_change"]),
        reverse=True,
    )[:TOP_SEGMENT_MOVES]

    notes = []
    if any(r["used_carried_forward_fx_rate"] for r in daily_rows if r["arrival_date"] == report_date):
        notes.append("No exchange rate was published for the report day; THB and USD use the last published rate.")
    if not any(r["arrival_date"] == last_week for r in daily_rows):
        notes.append("No arrivals data for the same weekday last week, so there is no week-on-week comparison.")

    return {
        "report_day": report_date.isoformat(),
        "weekday": report_date.strftime("%A"),
        "same_weekday_last_week": last_week.isoformat(),
        "basis": "Bookings by arrival date. Room revenue counts stays that happened (cancellations and no-shows earn 0).",
        "all_hotels": _scope(daily_rows, report_date),
        "by_hotel": {h: _scope([r for r in daily_rows if r["hotel_name"] == h], report_date) for h in hotels},
        "market_segments_biggest_revenue_moves_vs_last_week": moves,
        "data_notes": notes,
    }


def fetch_facts(cur, schema: str, report_date: date | None) -> dict | None:
    if not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", schema):
        raise ValueError(f"Invalid schema name {schema!r}")
    if report_date is None:
        cur.execute(f"select max(arrival_date) from {schema}.agg_daily_hotel_performance")
        report_date = cur.fetchone()[0]
        if report_date is None:
            return None

    daily = common.fetch_dicts(
        cur,
        f"""
        select arrival_date, hotel_name, bookings_all as bookings, bookings_canceled,
               room_nights_sold, room_revenue_thb, room_revenue_usd, used_carried_forward_fx_rate
        from {schema}.agg_daily_hotel_performance
        where arrival_date between dateadd(day, -{BASELINE_DAYS}, %(d)s::date) and %(d)s::date
        """,
        {"d": report_date.isoformat()},
    )
    segments = common.fetch_dicts(
        cur,
        f"""
        select arrival_date, market_segment, sum(room_revenue_thb) as room_revenue_thb
        from {schema}.fct_bookings
        where arrival_date in (%(d)s::date, dateadd(day, -7, %(d)s::date))
        group by arrival_date, market_segment
        """,
        {"d": report_date.isoformat()},
    )
    if not any(r["arrival_date"] == report_date for r in daily):
        return None
    numeric = ("room_revenue_thb", "room_revenue_usd")
    for r in daily + segments:
        for k in numeric:
            if k in r and r[k] is not None:
                r[k] = float(r[k])
    return build_facts(report_date, daily, segments)


# -----------------------------------------------------------------------------
# 2-3. Draft with Gemini, check every number
# -----------------------------------------------------------------------------
class Summary(BaseModel):
    headline: str = Field(description="One sentence, at most 25 words: the main takeaway for the day.")
    drivers: list[str] = Field(description="2 or 3 bullets, each at most 30 words: what explains the headline.")
    watch_item: str = Field(description="One sentence, at most 30 words: the one thing to keep an eye on.")


SYSTEM_PROMPT = """\
You write the morning commercial note for hotel revenue managers. You get a JSON fact
sheet about one arrival day. Write a short, plain-English note: a headline, 2 or 3 drivers
and one thing to watch.

Rules:
- Use only the facts given. Every number you write must be copied from the fact sheet.
  You may round it to fewer decimals. Never calculate a new number (no differences,
  sums or ratios of your own) and never abbreviate (write 1,234,567, not 1.2M).
- Write money as "THB 1,234,567". Percent changes as "+12.3%" or "-4.5%".
  Percentage-point changes as "+2.1 pts".
- Lead with what changed most versus the same weekday last week; use the 28-day average
  for context. Name the hotel or market segment responsible when the facts show it.
- Do not guess at causes that are not in the facts. If data_notes is not empty, mention it.
- No greetings, no sign-off, no markdown."""

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
ALWAYS_ALLOWED = {7.0}  # "7 days"; 28 comes from the fact sheet's own keys


def _numbers_in(obj) -> list[float]:
    """Every number in the fact sheet: values, and digits inside strings and keys (dates, '28')."""
    if isinstance(obj, bool) or obj is None:
        return []
    if isinstance(obj, (int, float)):
        return [abs(float(obj))]
    if isinstance(obj, str):
        return [float(m.replace(",", "")) for m in NUMBER.findall(obj)]
    if isinstance(obj, dict):
        return [n for k, v in obj.items() for n in _numbers_in(k) + _numbers_in(v)]
    if isinstance(obj, (list, tuple)):
        return [n for item in obj for n in _numbers_in(item)]
    return []


def ungrounded_numbers(text: str, facts: dict) -> list[str]:
    """Numbers in `text` that are not in `facts`, allowing rounding (12.34 -> 12.3 -> 12)
    and 0.5% tolerance. Signs are ignored: "-4.5%" and "down 4.5%" are the same fact."""
    allowed = set(_numbers_in(facts)) | ALWAYS_ALLOWED
    bad = []
    for match in NUMBER.finditer(text):
        token = match.group().rstrip(",")
        value = float(token.replace(",", ""))
        decimals = len(token.split(".")[1]) if "." in token else 0
        if not any(round(a, decimals) == value or abs(value - a) <= 0.005 * a for a in allowed):
            bad.append(token)
    return bad


def ask_gemini(facts: dict, client, model: str, feedback: str | None = None) -> Summary:
    from google.genai import types

    prompt = "Fact sheet:\n" + json.dumps(facts, indent=2)
    if feedback:
        prompt += f"\n\nYour previous draft was rejected: {feedback} Rewrite it following the rules."
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=Summary,
        ),
    )
    summary = response.parsed if isinstance(response.parsed, Summary) else Summary.model_validate_json(response.text)
    if not 1 <= len(summary.drivers) <= 3:
        raise ValueError(f"expected 2-3 drivers, got {len(summary.drivers)}")
    return summary


def draft_with_gemini(facts: dict, client, model: str, attempts: int = 2) -> tuple[Summary | None, str | None]:
    """Returns (summary, None) on success or (None, reason) if every attempt failed."""
    from google.genai import errors

    feedback, reason = None, None
    for attempt in range(1, attempts + 1):
        try:
            summary = ask_gemini(facts, client, model, feedback)
        except errors.ClientError as e:  # bad key, unknown model, quota: retrying won't help
            return None, f"Gemini request rejected: {e}"
        except (errors.APIError, ValidationError, ValueError) as e:
            reason = f"attempt {attempt}: {type(e).__name__}: {e}"
            log.warning("Gemini %s", reason)
            continue
        bad = ungrounded_numbers(" ".join([summary.headline, *summary.drivers, summary.watch_item]), facts)
        if not bad:
            return summary, None
        reason = f"attempt {attempt}: numbers not in the fact sheet: {', '.join(bad)}"
        log.warning("Draft rejected, %s", reason)
        feedback = f"it used numbers that are not in the fact sheet ({', '.join(bad)})."
    return None, reason


# -----------------------------------------------------------------------------
# Template note (used when Gemini is unavailable or its draft fails the check)
# -----------------------------------------------------------------------------
def _signed(value, suffix="%") -> str:
    return "n/a" if value is None else f"{value:+.1f}{suffix}"


def template_summary(facts: dict) -> Summary:
    total = facts["all_hotels"]
    day, change = total["report_day"], total["change_vs_same_weekday_last_week"] or {}
    weekday = facts["weekday"]
    headline = (
        f"Room revenue THB {day['room_revenue_thb']:,} ({_signed(change.get('room_revenue_thb_pct'))} "
        f"vs last {weekday}) from {day['bookings']:,} arrivals, {day['cancellation_rate_pct']}% cancelled."
    )
    drivers = []
    for hotel, scope in facts["by_hotel"].items():
        d, c = scope["report_day"], scope["change_vs_same_weekday_last_week"] or {}
        if d:
            drivers.append(
                f"{hotel}: THB {d['room_revenue_thb']:,} ({_signed(c.get('room_revenue_thb_pct'))}), "
                f"ADR THB {d['adr_thb'] or 0:,}, cancellation rate {d['cancellation_rate_pct']}%."
            )
    moves = facts["market_segments_biggest_revenue_moves_vs_last_week"]
    if facts["data_notes"]:
        watch = facts["data_notes"][0]
    elif moves:
        m = moves[0]
        watch = f"Biggest segment move: {m['market_segment']}, THB {m['room_revenue_thb_change']:+,} vs last week."
    else:
        watch = "No segment data for comparison."
    return Summary(headline=headline, drivers=drivers[:3], watch_item=watch)


# -----------------------------------------------------------------------------
# 4. Deliver
# -----------------------------------------------------------------------------
def render(result: dict, bold: str = "**", heading: str = "### ") -> str:
    """Markdown by default. Chat apps (Google Chat, Slack) want bold="*", heading=""."""
    day = date.fromisoformat(result["report_day"]).strftime("%a %d %b %Y")
    title = f"Daily commercial summary: arrivals on {day}"
    lines = [f"{heading}{title}" if heading else f"{bold}{title}{bold}", "", result["headline"], ""]
    lines += [f"- {d}" for d in result["drivers"]]
    lines += ["", f"{bold}Watch:{bold} {result['watch_item']}", ""]
    if result["source"] == "gemini":
        lines.append(f"_Written by {result['model']} from warehouse figures; every number checked against them._")
    else:
        lines.append(f"_Template summary ({result['fallback_reason']})._")
    return "\n".join(lines)


def post_to_webhook(url: str, text: str) -> None:
    """Google Chat and Slack incoming webhooks both accept {"text": ...}."""
    if not url.startswith("https://"):
        raise ValueError("Webhook URL must be https")
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 (https enforced above)
        resp.read()


def summarise(facts: dict, use_gemini: bool = True, client=None) -> dict:
    model = os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL
    summary, reason = None, None
    if not use_gemini:
        reason = "Gemini switched off"
    elif client is None and not os.environ.get("GEMINI_API_KEY"):
        reason = "GEMINI_API_KEY not set"
    else:
        if client is None:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=60_000)
            )
        summary, reason = draft_with_gemini(facts, client, model)
    source = "gemini" if summary else "template"
    summary = summary or template_summary(facts)
    return {
        "report_day": facts["report_day"],
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "source": source,
        "model": model if source == "gemini" else None,
        "fallback_reason": None if source == "gemini" else reason,
        **summary.model_dump(),
        "facts": facts,
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--date", type=date.fromisoformat, help="arrival day to summarise (default: latest loaded)")
    p.add_argument("--output", type=Path, help="write the summary and its facts as JSON here")
    p.add_argument("--no-gemini", action="store_true", help="use the template note only")
    p.add_argument("--no-post", action="store_true", help="don't post to SUMMARY_WEBHOOK_URL")
    return p.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    common.quiet_libraries()
    args = parse_args()
    common.load_dotenv()

    con = common.connect_snowflake("daily_summary")
    try:
        facts = fetch_facts(con.cursor(), common.marts_schema(), args.date)
    finally:
        con.close()
    if facts is None:
        sys.exit("No arrivals data for the requested day.")

    result = summarise(facts, use_gemini=not args.no_gemini)
    markdown = render(result)
    print(markdown)

    if args.output:
        args.output.write_text(json.dumps(result, indent=2))
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a") as f:
            f.write(markdown + "\n")
    if (url := os.environ.get("SUMMARY_WEBHOOK_URL")) and not args.no_post:
        try:
            post_to_webhook(url, render(result, bold="*", heading=""))
            log.info("Posted summary to webhook")
        except Exception as e:  # delivery problems must not lose the summary itself
            log.error("Webhook post failed: %s", e)


if __name__ == "__main__":
    main()
