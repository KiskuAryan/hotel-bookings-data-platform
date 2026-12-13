/* =============================================================================
   07 - Service user for the reporting job (Gemini daily summary + Sheets export)
   Run as ACCOUNTADMIN. Safe to re-run. Then set its key:
       bash infra/create_service_user_keys.sh REPORTER_SVC
   and put ~/.snowflake/keys/reporter_svc.p8 in the GitHub secret SNOWFLAKE_REPORTER_PRIVATE_KEY.

   REPORTER_SVC holds only REPORTER: SELECT on ANALYTICS.MARTS, nothing else (see
   06_reporter_marts_only.sql). The reporting job can't read RAW, the audit tables or any
   staging data, and can't write anywhere in Snowflake.
   ============================================================================= */

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS REPORTER_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = REPORTER
  DEFAULT_WAREHOUSE = REPORTING_WH
  DEFAULT_SECONDARY_ROLES = ()
  COMMENT = 'reporting/ (GitHub Actions daily job): Gemini summary and Google Sheets export';

USE ROLE SECURITYADMIN;

GRANT ROLE REPORTER TO USER REPORTER_SVC;

-- Must hold exactly one role (plus PUBLIC)
SHOW GRANTS TO USER REPORTER_SVC;
