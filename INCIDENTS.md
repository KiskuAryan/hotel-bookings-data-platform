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
- **Fix:** Completed account verification (confirmation email); S3 worked straight after.
- **Prevention:** Create cloud accounts a day before they are needed.

### 2026-12-10 - Snowflake could not assume the IAM role (storage integration)
- **Symptom:** `LIST @RAW.BOOKINGS.S3_BOOKINGS_STAGE` failed: Snowflake's IAM user
  `is not authorized to perform: sts:AssumeRole` on `snowflake-s3-landing-role`.
- **How it was detected:** The end-to-end check in `04_stages_and_verify.sql`.
- **Investigation:** Re-read the role's trust policy: principal ARN and external ID matched
  `DESC INTEGRATION` exactly. Retried after several minutes to rule out IAM propagation
  delay. Found the account is a free-plan AWS "project", a member of an AWS-managed
  organization. AWS documents that project accounts carry a resource control policy denying
  `sts`/`s3` calls from principals outside the organization; it cannot be edited on the
  free plan. An RCP deny overrides any trust policy allow.
- **Root cause:** Cross-account access is blocked at the organization level, so no trust
  policy in the account can allow Snowflake's IAM user in.
- **Fix:** Fallback in `infra/setup_stage_credentials.sh`: a dedicated IAM user inside the
  account with the same read-only bucket policy; its access key is piped directly into the
  stage definitions (never printed or stored). This worked immediately, which supports
  the diagnosis: the same S3 access succeeds when the caller is inside the organization.
- **Trade-off:** A long-lived key is less secure than role assumption. Mitigations:
  read-only on one bucket, rotation by re-running the script. The storage integration and
  role are kept, so moving back on a normal AWS account is one script (04).
- **Prevention:** Check account-level guardrails (SCPs/RCPs) before designing cross-account
  access.

### 2026-12-10 - A file with an extra column loaded without any error
- **Symptom:** A deliberate failure test (a bookings file with a 33rd column, simulating an
  upstream schema change) loaded successfully instead of failing.
- **How it was detected:** Failure-path testing of the pipeline before relying on it.
- **Root cause:** The file format sets `ERROR_ON_COLUMN_COUNT_MISMATCH = TRUE`, but that
  option only applies to a plain `COPY`. Our `COPY` uses a `SELECT $1..$32` (to add load
  metadata), and in that mode Snowflake silently ignores extra columns. An inserted column
  would have shifted every later value into the wrong column, with no error.
- **Fix:** The pipeline checks the file's header against an explicit column contract
  (`EXPECTED_BOOKING_COLUMNS`) before uploading, and fails the run with the added/missing
  columns named. Corrected the misleading comment in `02_raw_tables.sql`.
- **Prevention:** Test failure paths deliberately; don't assume a setting does what its
  name says in every mode.

### 2026-12-10 - REPORTER could read RAW (secondary roles)
- **Symptom:** While checking access after the first prod dbt build, a session using role
  `REPORTER` could query `RAW.BOOKINGS.HOTEL_BOOKINGS`, which REPORTER has no grant on.
- **How it was detected:** Testing the negative case ("this role must NOT see that"),
  not just the positive one.
- **Root cause:** The user has `DEFAULT_SECONDARY_ROLES = ('ALL')` (Snowflake's default for
  new users), so every session silently gets the privileges of all roles the user holds,
  including ACCOUNTADMIN. The grants were correct: with `USE SECONDARY ROLES NONE`,
  REPORTER can't see RAW, can read MARTS, and TRANSFORMER can't write to RAW.
- **Impact:** The pipeline and dbt run as the same user, so least privilege wasn't actually
  enforced for them.
- **Fix:** The pipeline runs `USE SECONDARY ROLES NONE` right after connecting (verified: it
  still loads, and is blocked from ANALYTICS). Full fix (Phase 5): service users `LOADER_SVC`
  and `DBT_SVC`, each holding a single role. A full prod `dbt build` and a pipeline load
  both succeeded as these users, proving the grants work without any borrowed privileges.
- **Prevention:** Always test access with the exact session settings the workload will use.

### 2026-12-10 - First scheduled-pipeline run could not get AWS credentials
- **Symptom:** The first `Daily pipeline` run on GitHub Actions failed at the AWS step:
  `Could not assume role with OIDC: Not authorized to perform sts:AssumeRoleWithWebIdentity`.
  Nothing was loaded; the later steps were skipped.
- **How it was detected:** The workflow run failed (manual `workflow_dispatch` test right after merge).
- **Root cause:** Not the AWS org restriction from the storage-integration incident. The role's
  trust policy expected the token subject `repo:KiskuAryan/hotel-bookings-data-platform:ref:refs/heads/main`,
  but this repo issues GitHub's *immutable* subject format, which embeds owner and repo IDs:
  `repo:KiskuAryan@143648820/hotel-bookings-data-platform@1490811520:ref:refs/heads/main`.
  Found with `gh api repos/OWNER/NAME/actions/oidc/customization/sub`.
- **Fix:** The trust policy now accepts both subject formats (still `main` only).
  `infra/render.py --github-sub-prefix` fills in the repo's actual prefix. The re-run passed:
  2017-07-03 loaded (174 rows), prod `dbt build` 78/78, freshness OK.
- **Prevention:** Before writing an OIDC trust policy, read the repo's real subject format
  instead of assuming the documented default. The immutable format is also safer: a
  deleted-and-recreated repo with the same name can't reuse the role.

### 2026-12-10 - REPORTER could read every ANALYTICS schema, not just the marts
- **Symptom:** While preparing demo queries as `REPORTER`, a query on
  `ANALYTICS.AUDIT.QUARANTINE_BOOKINGS` worked. REPORTER is documented as marts-only.
  Listing its visible objects showed 11 schemas: `STAGING`, `INTERMEDIATE`, `AUDIT`,
  `TEST_FAILURES` (68 tables of failing rows) and every `DEV_*` schema.
- **How it was detected:** Running the demo as the role a dashboard would use, then checking
  `information_schema.tables` as that role. Not caught by the earlier access test, which
  only checked RAW (blocked) and MARTS (allowed).
- **Root cause:** Phase 1 gave REPORTER database-wide *future* grants on ANALYTICS
  (schemas, tables, views), with a comment saying they would be "narrowed to MARTS in
  Phase 3". Phase 3 added the per-model `grants` config for the marts, but never removed the
  future grants, so every new object in ANALYTICS stayed readable. The secondary-roles fix
  wasn't involved: this reproduced with `USE SECONDARY ROLES NONE`.
- **Impact:** Read-only exposure of intermediate data, stored failing rows and dev builds to
  the reporting role. No sensitive personal data in this dataset, but in a real company
  `TEST_FAILURES` and dev schemas can hold exactly the rows that shouldn't be shared.
- **Fix:** `infra/snowflake/06_reporter_marts_only.sql` revokes the future grants and the
  existing grants in the 10 other schemas. REPORTER's access now comes only from dbt: the
  `grants` config (SELECT on each mart) and an `on-run-end` hook (USAGE on schema `MARTS`,
  prod only). `01_*.sql` no longer creates the future grants. Verified: after a full prod
  build as `DBT_SVC`, REPORTER sees only `MARTS` (5 objects), reads `fct_bookings`, and is
  refused on `STAGING`.
- **Prevention:** Test a role's access by listing everything it can see, not just a
  couple of expected allow/deny cases. Don't leave "we'll narrow this later" grants: make
  the narrow version from the start.

## Template

### YYYY-MM-DD - Short title
- **Symptom:**
- **How it was detected:**
- **Root cause:**
- **Fix:**
- **Prevention:**
