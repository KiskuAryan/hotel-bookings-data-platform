/* =============================================================================
   05 - Service users for automated jobs
   Run as ACCOUNTADMIN. Safe to re-run. Keys are set by infra/create_service_user_keys.sh.

   Why: the pipeline and dbt used to run as a human user who holds every role. With
   Snowflake's default DEFAULT_SECONDARY_ROLES = ALL, that silently gave them every
   privilege (see INCIDENTS.md). Each job now gets its own user holding exactly one role.

   TYPE = SERVICE: no password, no MFA prompts, can't log in to Snowsight. Key-pair only.
   ============================================================================= */

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS LOADER_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = LOADER
  DEFAULT_WAREHOUSE = LOADING_WH
  DEFAULT_SECONDARY_ROLES = ()
  COMMENT = 'ingestion/pipeline.py (GitHub Actions daily job)';

CREATE USER IF NOT EXISTS DBT_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = TRANSFORMER
  DEFAULT_WAREHOUSE = TRANSFORMING_WH
  DEFAULT_SECONDARY_ROLES = ()
  COMMENT = 'dbt (GitHub Actions CI and daily job)';

USE ROLE SECURITYADMIN;

GRANT ROLE LOADER      TO USER LOADER_SVC;
GRANT ROLE TRANSFORMER TO USER DBT_SVC;

-- Each user must hold exactly one role (plus PUBLIC, which every user has)
SHOW GRANTS TO USER LOADER_SVC;
SHOW GRANTS TO USER DBT_SVC;
