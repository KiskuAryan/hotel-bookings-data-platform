/* =============================================================================
   Narrow REPORTER to ANALYTICS.MARTS only (see INCIDENTS.md, "REPORTER could read every
   ANALYTICS schema"). Run once on an account set up with an older 01_*.sql; a fresh setup
   with the current 01_*.sql doesn't need it. Safe to re-run.

   After this, REPORTER's access comes only from dbt:
     - SELECT on each mart:           `grants` config in transform/dbt_project.yml
     - USAGE on schema MARTS (prod):  on-run-end hook in transform/dbt_project.yml
   ============================================================================= */

USE ROLE ACCOUNTADMIN;   -- the grants were made by SECURITYADMIN and TRANSFORMER

-- 1. Stop every new schema / table / view in ANALYTICS being readable by REPORTER
REVOKE USAGE  ON FUTURE SCHEMAS IN DATABASE ANALYTICS FROM ROLE REPORTER;
REVOKE SELECT ON FUTURE TABLES  IN DATABASE ANALYTICS FROM ROLE REPORTER;
REVOKE SELECT ON FUTURE VIEWS   IN DATABASE ANALYTICS FROM ROLE REPORTER;

-- 2. Remove what was already granted, in every schema except MARTS
EXECUTE IMMEDIATE $$
DECLARE
    schemas CURSOR FOR
        SELECT schema_name FROM ANALYTICS.INFORMATION_SCHEMA.SCHEMATA
        WHERE schema_name NOT IN ('MARTS', 'INFORMATION_SCHEMA');
    narrowed INTEGER DEFAULT 0;
BEGIN
    FOR s IN schemas DO
        EXECUTE IMMEDIATE 'REVOKE SELECT ON ALL TABLES IN SCHEMA ANALYTICS."' || s.schema_name || '" FROM ROLE REPORTER';
        EXECUTE IMMEDIATE 'REVOKE SELECT ON ALL VIEWS  IN SCHEMA ANALYTICS."' || s.schema_name || '" FROM ROLE REPORTER';
        EXECUTE IMMEDIATE 'REVOKE USAGE ON SCHEMA ANALYTICS."' || s.schema_name || '" FROM ROLE REPORTER';
        narrowed := narrowed + 1;
    END FOR;
    RETURN 'Revoked REPORTER access in ' || narrowed || ' schemas';
END;
$$;

-- 3. Check: as REPORTER, only MARTS (and INFORMATION_SCHEMA) should be listed
USE SECONDARY ROLES NONE;
USE ROLE REPORTER;
USE WAREHOUSE REPORTING_WH;
SELECT table_schema, COUNT(*) AS objects
FROM ANALYTICS.INFORMATION_SCHEMA.TABLES
GROUP BY 1 ORDER BY 1;
