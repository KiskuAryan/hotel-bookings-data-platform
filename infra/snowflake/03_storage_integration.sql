/* =============================================================================
   03 - Storage integration (Snowflake <-> S3 trust)
   Run as ACCOUNTADMIN, after the S3 bucket and IAM role exist (see infra/README.md).
   Replace <<AWS_ACCOUNT_ID>> first.

   How it works: Snowflake never holds AWS access keys. Instead, Snowflake's own
   IAM user assumes our IAM role, which only allows reading this one bucket.
   The external ID stops any other Snowflake customer from assuming our role.

   WARNING: never use CREATE OR REPLACE on this integration. Re-creating it
   generates a new external ID, which breaks the AWS trust policy and every stage
   that uses it.
   ============================================================================= */

USE ROLE ACCOUNTADMIN;

CREATE STORAGE INTEGRATION IF NOT EXISTS S3_LANDING_INT
  TYPE = EXTERNAL_STAGE
  STORAGE_PROVIDER = 'S3'
  ENABLED = TRUE
  STORAGE_AWS_ROLE_ARN = 'arn:aws:iam::<<AWS_ACCOUNT_ID>>:role/snowflake-s3-landing-role'
  STORAGE_ALLOWED_LOCATIONS = ('s3://hotel-bookings-landing-<<AWS_ACCOUNT_ID>>/')
  COMMENT = 'Read access to the landing bucket';

-- Copy STORAGE_AWS_IAM_USER_ARN and STORAGE_AWS_EXTERNAL_ID from this output
-- into infra/aws/snowflake_trust_policy.json, then paste that into the IAM role's
-- trust policy in the AWS Console.
DESC INTEGRATION S3_LANDING_INT;

-- LOADER creates the stages that use this integration
GRANT USAGE ON INTEGRATION S3_LANDING_INT TO ROLE LOADER;
