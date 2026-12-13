# Looker Studio dashboard

A self-service commercial dashboard on the Google Sheet that the daily job refreshes
(setup: [infra/gcp/README.md](../infra/gcp/README.md)). Three pages: commercial overview
with the AI daily summary, channels and segments, cancellations and source markets.

## Data flow

```
dbt rpt_* models (MARTS, tested) ──► export_to_sheets.py (daily) ──► Google Sheet ──► Looker Studio
daily_summary.py (Gemini) ─────────────────────────────────────────► ai_summaries tab ─┘
```

| Sheet tab | Grain | Used for |
|---|---|---|
| `rpt_daily_hotel_kpis` | arrival date × hotel | KPIs, trends (pages 1, 3) |
| `rpt_daily_segment_mix` | arrival date × hotel × market segment × channel × customer type | mix (page 2) |
| `rpt_monthly_source_markets` | month × hotel × country | source markets (page 3) |
| `agg_monthly_cancellations` | month × hotel × segment × deposit type | cancellation drivers (page 3) |
| `ai_summaries` | one row per arrival day | Gemini daily note (page 1) |
| `_export_info` | key / value | "data as of" (page 1) |

### The one rule: ratios are calculated in the dashboard

The tables hold **only counts and sums**. Every rate is a calculated field of the form
`SUM(x) / SUM(y)`, so it stays correct however the dashboard slices it. A pre-computed
daily cancellation rate, averaged over a month, would weight a quiet Tuesday the same as
a busy Saturday and give the wrong answer. dbt tests check that every dashboard table adds
up to `fct_bookings` (`assert_dashboard_tables_reconcile_to_fct`).

## Build it (about 30 minutes)

### 1. Data sources

[lookerstudio.google.com](https://lookerstudio.google.com) → Create → Data source →
**Google Sheets** → the Sheet → one data source per tab above (keep "Use first row as
headers" on). In each, check the field types:

- `arrival_date`, `week_start`: **Date**. `month_start`, `arrival_month`: **Date** (or Year Month).
- `room_revenue_thb`: **Currency (THB)**; `room_revenue_usd`: **Currency (USD)**.
- Text fields stay **Text**; counts and sums **Number** with aggregation **Sum**.

Data credentials: **Owner's credentials**, so viewers don't need access to the Sheet.

### 2. Calculated fields

Add to `rpt_daily_hotel_kpis` (and the same ones to `rpt_daily_segment_mix` where the
columns exist):

| Field | Formula | Type |
|---|---|---|
| Cancellation rate | `SUM(bookings_canceled) / SUM(bookings)` | Percent |
| No-show rate | `SUM(no_shows) / SUM(bookings)` | Percent |
| ADR (THB) | `SUM(room_revenue_thb) / SUM(room_nights_sold)` | Currency (THB) |
| Avg lead time (days) | `SUM(lead_time_days_sum) / SUM(bookings)` | Number |
| Avg length of stay | `SUM(room_nights_sold) / (SUM(bookings) - SUM(bookings_canceled))` | Number |

On `agg_monthly_cancellations`: Cancellation rate = `SUM(canceled) / SUM(bookings)`.

### 3. Page 1: Commercial overview

| Element | Data source | Setup |
|---|---|---|
| Date range control | — | **Default: a fixed range, e.g. 1 Jun 2017 to the latest day.** The data is 2015–2017, so relative ranges like "Last 28 days" show nothing. |
| Hotel drop-down | `rpt_daily_hotel_kpis` | control field `hotel_name` |
| 5 scorecards | `rpt_daily_hotel_kpis` | Room revenue (THB), Room nights sold, ADR (THB), Cancellation rate, Avg lead time; comparison: **previous period**, so each shows its change |
| Revenue trend | `rpt_daily_hotel_kpis` | time series, dimension `week_start`, metric `room_revenue_thb`, breakdown `hotel_name` |
| Bookings vs cancellations | `rpt_daily_hotel_kpis` | combo chart, dimension `month_start`: bars `bookings`, line Cancellation rate (right axis) |
| AI daily summary | `ai_summaries` | table: `report_day`, `headline`, `drivers`, `watch_item`; sort `report_day` descending; 1 row per page; enable text wrapping |
| Data as of | `_export_info` | table: `value`, filter `key` = `latest_arrival_date` |

Text under the summary: *"Written by Gemini from warehouse figures; every number is
checked against them before it is published. `source` = template means Gemini was
unavailable or its draft failed the check."*

### 4. Page 2: Channels and segments (`rpt_daily_segment_mix`)

| Element | Setup |
|---|---|
| Revenue mix over time | stacked column, dimension `month_start`, breakdown `market_segment`, metric `room_revenue_thb` |
| Channel scorecard table | table, dimension `distribution_channel`, metrics bookings, room_revenue_thb, ADR (THB), Cancellation rate, Avg lead time; heatmap on Cancellation rate |
| Customer type share | donut, dimension `customer_type`, metric `room_revenue_thb` |
| Segment × hotel | pivot table, rows `market_segment`, columns `hotel_name`, metric Cancellation rate |

### 5. Page 3: Cancellations and source markets

| Element | Data source | Setup |
|---|---|---|
| Cancellation by deposit type | `agg_monthly_cancellations` | bar, dimension `deposit_type`, metric Cancellation rate, breakdown `hotel_name` |
| Cancellation trend by segment | `agg_monthly_cancellations` | line, dimension `arrival_month`, breakdown `market_segment`, metric Cancellation rate |
| Top 10 source markets | `rpt_monthly_source_markets` | bar, dimension `country_code`, metric `room_revenue_thb`, sort descending, 10 bars |
| Lead time vs cancellation | `rpt_daily_hotel_kpis` | scatter, dimension `month_start`, x Avg lead time, y Cancellation rate |

### 6. Finish

- Theme: one accent colour per hotel, used the same on every page.
- File → Report settings → data freshness: every 12 hours is plenty for a daily feed.
- Share → "Anyone with the link can view", and add the link to the README.
- Take a screenshot of page 1 for the README.

## What the dashboard shows (checked against the data, Jul 2015 – Jul 2017)

- **Non-refundable bookings cancel 99.4% of the time**, against 27.7% for "No Deposit"
  (14,353 vs 94,802 bookings). The opposite of what the label suggests, so it reads as a
  recording issue in the source rather than guest behaviour: a question to take back to
  the data owner before anyone sets deposit policy on it.
- **Groups cancel most (61.5%)**, then Online TA (35.9%) and Offline TA/TO (35.0%);
  Direct (14.9%) and Corporate (18.7%) are the most reliable. Online TA is also the biggest
  segment (50,194 bookings), so it carries most of the cancellation volume.
- **Seasonality differs by hotel.** Resort Hotel ADR goes from THB 1,893 in January to
  THB 6,430 in August (3.4x); City Hotel stays between THB 3,230 and THB 4,751, peaking in May–June.
- There is a small **Aviation** segment (231 bookings, 21.6% cancelled): airline crew and
  partner stays.
