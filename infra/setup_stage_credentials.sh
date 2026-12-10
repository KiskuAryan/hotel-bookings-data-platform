#!/usr/bin/env bash
# =============================================================================
# Fallback for AWS free-plan "project" accounts: key-based stage credentials.
#
# Why this exists: the preferred setup is a storage integration (03 + 04), where
# Snowflake's IAM user assumes our role. AWS project accounts carry an org-level
# resource control policy that denies sts/s3 calls from principals outside the
# organization, so that cross-account AssumeRole is refused (see INCIDENTS.md).
#
# Workaround: a dedicated IAM user inside our own account, allowed only to READ the
# landing bucket (same policy as the role), whose access key is given to the stages.
#
# Security notes:
# - The secret is piped straight from AWS to Snowflake. It is never printed, never
#   written to disk and never committed. In Snowflake, DESC STAGE shows only the
#   key ID, never the secret.
# - Re-running this rotates the key: a new key is created, the stages are switched
#   to it, and older keys are deleted.
# - To move back to the storage integration later, re-run 04_stages_and_verify.sql.
#
# Usage: bash infra/setup_stage_credentials.sh <aws-account-id>
# Needs: aws CLI logged in, snow CLI default connection with ACCOUNTADMIN or LOADER.
# =============================================================================
set -euo pipefail

ACCOUNT_ID="${1:?usage: setup_stage_credentials.sh <aws-account-id>}"
BUCKET="hotel-bookings-landing-${ACCOUNT_ID}"
USER_NAME="snowflake-s3-reader"
POLICY_ARN="arn:aws:iam::${ACCOUNT_ID}:policy/snowflake-s3-landing-read"

# 1. IAM user (no console access), read-only policy attached
if ! aws iam get-user --user-name "$USER_NAME" >/dev/null 2>&1; then
  aws iam create-user --user-name "$USER_NAME" \
    --tags Key=project,Value=hotel-bookings-data-platform >/dev/null
  echo "Created IAM user $USER_NAME"
fi
aws iam attach-user-policy --user-name "$USER_NAME" --policy-arn "$POLICY_ARN"

# 2. New access key, held only in shell variables
OLD_KEYS=$(aws iam list-access-keys --user-name "$USER_NAME" --query 'AccessKeyMetadata[].AccessKeyId' --output text)
read -r KEY_ID SECRET < <(aws iam create-access-key --user-name "$USER_NAME" \
  --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text)
echo "Created access key ${KEY_ID:0:8}... (secret not shown)"

echo "Waiting 15s for the new key to propagate in AWS..."
sleep 15

# 3. Re-create both stages with the key instead of the storage integration
snow sql --stdin >/dev/null <<SQL
USE ROLE LOADER;
CREATE OR REPLACE STAGE RAW.BOOKINGS.S3_BOOKINGS_STAGE
  URL = 's3://${BUCKET}/bookings/'
  CREDENTIALS = (AWS_KEY_ID = '${KEY_ID}' AWS_SECRET_KEY = '${SECRET}')
  FILE_FORMAT = RAW.BOOKINGS.CSV_BOOKINGS
  COMMENT = 'Daily bookings extracts in S3 (key-based: see infra/setup_stage_credentials.sh)';
CREATE OR REPLACE STAGE RAW.FX.S3_FX_STAGE
  URL = 's3://${BUCKET}/fx_rates/'
  CREDENTIALS = (AWS_KEY_ID = '${KEY_ID}' AWS_SECRET_KEY = '${SECRET}')
  FILE_FORMAT = RAW.FX.JSON_FX
  COMMENT = 'Frankfurter API responses in S3 (key-based: see infra/setup_stage_credentials.sh)';
SQL
unset SECRET
echo "Stages switched to the new key"

# 4. Delete the previous keys (rotation)
for OLD in $OLD_KEYS; do
  aws iam delete-access-key --user-name "$USER_NAME" --access-key-id "$OLD"
  echo "Deleted old key ${OLD:0:8}..."
done
