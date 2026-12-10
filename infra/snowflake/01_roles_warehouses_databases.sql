/* =============================================================================
   01 - Roles, warehouses, databases and grants
   Run in a Snowsight worksheet as ACCOUNTADMIN. Safe to re-run (IF NOT EXISTS).

   Design: one role per workload, least privilege.
     LOADER      - lands raw data. Owns everything in RAW. Cannot see ANALYTICS.
     TRANSFORMER - dbt. Reads RAW, builds and owns schemas in ANALYTICS.
     REPORTER    - read-only access to ANALYTICS (dashboards, analysts).
   All three roll up to SYSADMIN so admins can manage what they create.
   ============================================================================= */

-- -----------------------------------------------------------------------------
-- 1. Roles (USERADMIN creates roles; SECURITYADMIN manages grants)
-- -----------------------------------------------------------------------------
USE ROLE USERADMIN;

CREATE ROLE IF NOT EXISTS LOADER      COMMENT = 'Loads raw data from S3 into the RAW database';
CREATE ROLE IF NOT EXISTS TRANSFORMER COMMENT = 'dbt: reads RAW, builds ANALYTICS';
CREATE ROLE IF NOT EXISTS REPORTER    COMMENT = 'Read-only access to ANALYTICS';

USE ROLE SECURITYADMIN;

GRANT ROLE LOADER      TO ROLE SYSADMIN;
GRANT ROLE TRANSFORMER TO ROLE SYSADMIN;
GRANT ROLE REPORTER    TO ROLE SYSADMIN;

-- Let the person running this script test each role
SET my_user = CURRENT_USER();
GRANT ROLE LOADER      TO USER IDENTIFIER($my_user);
GRANT ROLE TRANSFORMER TO USER IDENTIFIER($my_user);
GRANT ROLE REPORTER    TO USER IDENTIFIER($my_user);

-- -----------------------------------------------------------------------------
-- 2. Warehouses: one per workload, so cost and load can be tracked separately.
--    X-Small, suspend after 60s idle, and a 10 minute cap on any single query.
-- -----------------------------------------------------------------------------
USE ROLE SYSADMIN;

CREATE WAREHOUSE IF NOT EXISTS LOADING_WH
  WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 600
  COMMENT = 'COPY INTO loads';

CREATE WAREHOUSE IF NOT EXISTS TRANSFORMING_WH
  WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 600
  COMMENT = 'dbt runs';

CREATE WAREHOUSE IF NOT EXISTS REPORTING_WH
  WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 600
  COMMENT = 'Ad-hoc queries and dashboards';

GRANT USAGE ON WAREHOUSE LOADING_WH      TO ROLE LOADER;
GRANT USAGE ON WAREHOUSE TRANSFORMING_WH TO ROLE TRANSFORMER;
GRANT USAGE ON WAREHOUSE REPORTING_WH    TO ROLE REPORTER;

-- -----------------------------------------------------------------------------
-- 3. Cost guardrail: a resource monitor across all three warehouses.
--    Trial = $400 of credits. Warn at 50% / 75%, stop new queries at 90%,
--    kill running queries at 100% of a 40 credit monthly quota.
-- -----------------------------------------------------------------------------
USE ROLE ACCOUNTADMIN;

CREATE RESOURCE MONITOR IF NOT EXISTS PROJECT_MONTHLY_MONITOR
  WITH CREDIT_QUOTA = 40
  FREQUENCY = MONTHLY
  START_TIMESTAMP = IMMEDIATELY
  TRIGGERS
    ON 50  PERCENT DO NOTIFY
    ON 75  PERCENT DO NOTIFY
    ON 90  PERCENT DO SUSPEND
    ON 100 PERCENT DO SUSPEND_IMMEDIATE;

ALTER WAREHOUSE LOADING_WH      SET RESOURCE_MONITOR = PROJECT_MONTHLY_MONITOR;
ALTER WAREHOUSE TRANSFORMING_WH SET RESOURCE_MONITOR = PROJECT_MONTHLY_MONITOR;
ALTER WAREHOUSE REPORTING_WH    SET RESOURCE_MONITOR = PROJECT_MONTHLY_MONITOR;

-- -----------------------------------------------------------------------------
-- 4. Databases
--    RAW       - exact copies of source data, owned by LOADER
--    ANALYTICS - everything dbt builds (staging / intermediate / marts schemas)
-- -----------------------------------------------------------------------------
USE ROLE SYSADMIN;

CREATE DATABASE IF NOT EXISTS RAW       COMMENT = 'Source data as landed. Never edited by hand.';
CREATE DATABASE IF NOT EXISTS ANALYTICS COMMENT = 'Models built by dbt';

-- Schemas in RAW: one per source, plus OPS for pipeline audit tables
CREATE SCHEMA IF NOT EXISTS RAW.BOOKINGS COMMENT = 'Hotel bookings daily extracts';
CREATE SCHEMA IF NOT EXISTS RAW.FX       COMMENT = 'Frankfurter API exchange rates';
CREATE SCHEMA IF NOT EXISTS RAW.OPS      COMMENT = 'Pipeline run logs';

-- LOADER owns the RAW schemas, so it owns every table / stage / file format it creates
GRANT OWNERSHIP ON SCHEMA RAW.BOOKINGS TO ROLE LOADER COPY CURRENT GRANTS;
GRANT OWNERSHIP ON SCHEMA RAW.FX       TO ROLE LOADER COPY CURRENT GRANTS;
GRANT OWNERSHIP ON SCHEMA RAW.OPS      TO ROLE LOADER COPY CURRENT GRANTS;
GRANT USAGE ON DATABASE RAW TO ROLE LOADER;

-- TRANSFORMER: read everything in RAW (now and in future), build inside ANALYTICS
GRANT USAGE ON DATABASE RAW TO ROLE TRANSFORMER;

USE ROLE SECURITYADMIN;  -- bulk and future grants need MANAGE GRANTS
GRANT USAGE  ON ALL SCHEMAS    IN DATABASE RAW TO ROLE TRANSFORMER;
GRANT USAGE  ON FUTURE SCHEMAS IN DATABASE RAW TO ROLE TRANSFORMER;
GRANT SELECT ON ALL TABLES    IN DATABASE RAW TO ROLE TRANSFORMER;
GRANT SELECT ON FUTURE TABLES IN DATABASE RAW TO ROLE TRANSFORMER;

USE ROLE SYSADMIN;
GRANT USAGE, CREATE SCHEMA ON DATABASE ANALYTICS TO ROLE TRANSFORMER;

-- REPORTER: read-only on ANALYTICS. Will be narrowed to the MARTS schema via
-- dbt's `grants` config in Phase 3, once dbt creates the schemas.
GRANT USAGE ON DATABASE ANALYTICS TO ROLE REPORTER;

USE ROLE SECURITYADMIN;
GRANT USAGE  ON FUTURE SCHEMAS IN DATABASE ANALYTICS TO ROLE REPORTER;
GRANT SELECT ON FUTURE TABLES  IN DATABASE ANALYTICS TO ROLE REPORTER;
GRANT SELECT ON FUTURE VIEWS   IN DATABASE ANALYTICS TO ROLE REPORTER;

-- -----------------------------------------------------------------------------
-- 5. Quick check
-- -----------------------------------------------------------------------------
SHOW GRANTS TO ROLE LOADER;
SHOW GRANTS TO ROLE TRANSFORMER;
SHOW GRANTS TO ROLE REPORTER;
