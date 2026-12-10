/* =============================================================================
   02 - Raw tables and file formats
   Run as LOADER (after 01). Safe to re-run.

   Design: the raw layer stores source data exactly as received.
   - Every source column is VARCHAR. The source puts text like "NULL" and "NA" in
     numeric columns; typing them here would make loads fail or silently change
     the data. Casting happens in dbt staging with TRY_CAST, where bad values
     become visible and testable.
   - Every row records where it came from (file name, row number) and when it was
     loaded, so any value in a mart can be traced back to one line of one file.
   ============================================================================= */

USE ROLE LOADER;
USE WAREHOUSE LOADING_WH;

-- -----------------------------------------------------------------------------
-- File formats
-- -----------------------------------------------------------------------------
CREATE FILE FORMAT IF NOT EXISTS RAW.BOOKINGS.CSV_BOOKINGS
  TYPE = CSV
  SKIP_HEADER = 1
  FIELD_OPTIONALLY_ENCLOSED_BY = '"'
  NULL_IF = ()                          -- keep "NULL" / "NA" strings as-is (raw stays raw)
  EMPTY_FIELD_AS_NULL = TRUE
  ERROR_ON_COLUMN_COUNT_MISMATCH = TRUE -- only applies to COPY without a SELECT; our COPY
                                        -- selects $1..$32, so the pipeline checks the
                                        -- header itself (see ingestion/pipeline.py)
  COMMENT = 'Daily bookings extracts';

CREATE FILE FORMAT IF NOT EXISTS RAW.FX.JSON_FX
  TYPE = JSON
  STRIP_OUTER_ARRAY = FALSE
  COMMENT = 'Frankfurter API responses (one JSON document per file)';

-- -----------------------------------------------------------------------------
-- Bookings: 32 source columns, all VARCHAR, in source order + load metadata
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS RAW.BOOKINGS.HOTEL_BOOKINGS (
    hotel                           VARCHAR,
    is_canceled                     VARCHAR,
    lead_time                       VARCHAR,
    arrival_date_year               VARCHAR,
    arrival_date_month              VARCHAR,
    arrival_date_week_number        VARCHAR,
    arrival_date_day_of_month       VARCHAR,
    stays_in_weekend_nights         VARCHAR,
    stays_in_week_nights            VARCHAR,
    adults                          VARCHAR,
    children                        VARCHAR,
    babies                          VARCHAR,
    meal                            VARCHAR,
    country                         VARCHAR,
    market_segment                  VARCHAR,
    distribution_channel            VARCHAR,
    is_repeated_guest               VARCHAR,
    previous_cancellations          VARCHAR,
    previous_bookings_not_canceled  VARCHAR,
    reserved_room_type              VARCHAR,
    assigned_room_type              VARCHAR,
    booking_changes                 VARCHAR,
    deposit_type                    VARCHAR,
    agent                           VARCHAR,
    company                         VARCHAR,
    days_in_waiting_list            VARCHAR,
    customer_type                   VARCHAR,
    adr                             VARCHAR,
    required_car_parking_spaces     VARCHAR,
    total_of_special_requests       VARCHAR,
    reservation_status              VARCHAR,
    reservation_status_date         VARCHAR,
    -- load metadata
    _source_file                    VARCHAR       NOT NULL,
    _source_file_row_number         NUMBER        NOT NULL,
    _source_file_last_modified      TIMESTAMP_NTZ,
    _loaded_at                      TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
)
COMMENT = 'Raw daily bookings extracts. One row per CSV line. Not deduplicated.';

-- -----------------------------------------------------------------------------
-- FX rates: the whole API response in one VARIANT column, flattened in dbt
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS RAW.FX.EUR_RATES (
    raw_payload                     VARIANT       NOT NULL,
    _source_file                    VARCHAR       NOT NULL,
    _source_file_last_modified      TIMESTAMP_NTZ,
    _loaded_at                      TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
)
COMMENT = 'Raw Frankfurter API responses (EUR base). One row per file.';

-- -----------------------------------------------------------------------------
-- Pipeline audit log: one row per load attempt, written by the ingestion job
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS RAW.OPS.PIPELINE_RUNS (
    run_id          VARCHAR       NOT NULL,
    pipeline        VARCHAR       NOT NULL,   -- e.g. 'bookings', 'fx_rates'
    partition_key   VARCHAR,                  -- e.g. arrival date being loaded
    started_at      TIMESTAMP_LTZ NOT NULL,
    finished_at     TIMESTAMP_LTZ,
    status          VARCHAR       NOT NULL,   -- 'running' | 'success' | 'failed'
    files_loaded    NUMBER,
    rows_loaded     NUMBER,
    error_message   VARCHAR
)
COMMENT = 'One row per ingestion run, for monitoring and troubleshooting';

SHOW TABLES IN DATABASE RAW;
