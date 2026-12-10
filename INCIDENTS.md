# Incident Log

Real problems hit while building and running this pipeline, and how they were fixed.
Each entry: what broke, how it was noticed, root cause, fix, and what would prevent it next time.

### 2026-12-10 - Snowflake CLI rejected key-pair login ("JWT token is invalid")
- **Symptom:** `snow connection test` failed with `390144: JWT token is invalid`, even though
  the key pair had been generated and the `ALTER USER ... SET RSA_PUBLIC_KEY` statement had
  been pasted into a Snowsight worksheet.
- **How it was detected:** The connection test after `snow connection add`.
- **Root cause:** The `ALTER USER` never ran. In the Snowsight Workspaces editor, the Run
  button runs only the statement under the cursor, so only the final `SELECT` executed.
  `DESC USER` showed `RSA_PUBLIC_KEY_FP = null`.
- **Fix:** Selected all statements before clicking Run, then confirmed `RSA_PUBLIC_KEY_FP`
  matched the local fingerprint
  (`openssl rsa -pubin -in key.pub -outform DER | openssl dgst -sha256 -binary | openssl enc -base64`).
- **Prevention:** After any security change, verify the result instead of assuming it ran.
  Comparing fingerprints proves the server has the same key as the client.

### 2026-12-10 - AWS account bound to a different region than planned
- **Symptom:** `aws login` refused the sign-in: the account (an AWS "project") is set up in
  `ap-southeast-2` (Sydney), not `ap-southeast-1` (Singapore) where Snowflake runs.
- **Root cause:** Region chosen when the AWS account was created.
- **Fix:** Kept the bucket in Sydney. Snowflake storage integrations work across regions, and
  the inter-region transfer cost for ~20 MB is negligible.
- **Prevention:** Decide regions for all platforms before creating accounts.

### 2026-12-10 - S3 `NotSignedUp` on a new AWS account
- **Symptom:** `aws s3api create-bucket` failed: "Your account is not signed up for the S3
  service". IAM calls on the same account worked.
- **Root cause:** The account was about an hour old; not every service is enabled until AWS
  finishes account activation.
- **Fix:** _(pending)_
- **Prevention:** Create cloud accounts a day before they are needed.

## Template

### YYYY-MM-DD - Short title
- **Symptom:**
- **How it was detected:**
- **Root cause:**
- **Fix:**
- **Prevention:**
