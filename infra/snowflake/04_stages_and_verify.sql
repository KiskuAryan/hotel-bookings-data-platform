/* =============================================================================
   04 - External stages + end-to-end check
   Run as LOADER, after 03 and after the AWS trust policy is updated.
   Replace <<AWS_ACCOUNT_ID>> first.

   One stage per source, pointing at that source's prefix in the bucket:
     s3://hotel-bookings-landing-<id>/bookings/arrival_date=YYYY-MM-DD/*.csv
     s3://hotel-bookings-landing-<id>/fx_rates/*.json
   ============================================================================= */

USE ROLE LOADER;
USE WAREHOUSE LOADING_WH;

CREATE STAGE IF NOT EXISTS RAW.BOOKINGS.S3_BOOKINGS_STAGE
  URL = 's3://hotel-bookings-landing-<<AWS_ACCOUNT_ID>>/bookings/'
  STORAGE_INTEGRATION = S3_LANDING_INT
  FILE_FORMAT = RAW.BOOKINGS.CSV_BOOKINGS
  COMMENT = 'Daily bookings extracts in S3';

CREATE STAGE IF NOT EXISTS RAW.FX.S3_FX_STAGE
  URL = 's3://hotel-bookings-landing-<<AWS_ACCOUNT_ID>>/fx_rates/'
  STORAGE_INTEGRATION = S3_LANDING_INT
  FILE_FORMAT = RAW.FX.JSON_FX
  COMMENT = 'Frankfurter API responses in S3';

-- -----------------------------------------------------------------------------
-- Verify. Upload one test file of each kind to S3 first (see infra/README.md).
-- -----------------------------------------------------------------------------

-- 1. Can Snowflake see the files? (An access error here means the trust policy is wrong.)
LIST @RAW.BOOKINGS.S3_BOOKINGS_STAGE;
LIST @RAW.FX.S3_FX_STAGE;

-- 2. Can it read them? Query staged files directly, without loading anything.
SELECT
    METADATA$FILENAME        AS source_file,
    METADATA$FILE_ROW_NUMBER AS row_number,
    $1 AS hotel, $4 AS arrival_year, $5 AS arrival_month, $28 AS adr
FROM @RAW.BOOKINGS.S3_BOOKINGS_STAGE
LIMIT 10;

SELECT
    METADATA$FILENAME                          AS source_file,
    $1:response:base::VARCHAR                  AS base_currency,
    $1:response:rates:"2015-07-01":THB::FLOAT  AS thb_on_2015_07_01
FROM @RAW.FX.S3_FX_STAGE;
