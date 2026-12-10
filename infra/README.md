# Phase 1: Cloud and Snowflake Setup

Everything here is done once, by hand, in the AWS Console and Snowsight. Each step is
saved as a file so the setup is reviewable and repeatable.

**Region everywhere:** AWS `ap-southeast-1` (Asia Pacific, Singapore), the same region as
the Snowflake account, so data transfer is free and fast.

## What gets built

```
AWS                                          Snowflake
┌──────────────────────────────┐             ┌────────────────────────────────────┐
│ S3: hotel-bookings-landing-  │  assumes    │ STORAGE INTEGRATION S3_LANDING_INT │
│     <account-id>             │◄────────────│   (no AWS keys stored)             │
│   bookings/arrival_date=.../ │  IAM role   │ STAGES  RAW.BOOKINGS / RAW.FX      │
│   fx_rates/                  │  read-only  │ TABLES  RAW.* (owned by LOADER)    │
│ IAM role: snowflake-s3-      │             │ ROLES   LOADER/TRANSFORMER/REPORTER│
│   landing-role               │             │ WHs     XS, 60s auto-suspend,      │
└──────────────────────────────┘             │         resource monitor           │
                                             └────────────────────────────────────┘
```

## Steps

### 0. Prepare
1. **AWS:** turn on MFA for the root user (IAM → Security credentials). Top right of the
   Console: set the region to **Asia Pacific (Singapore)** and copy your 12-digit
   **account ID**.
2. Fill in the templates with your account ID:
   ```bash
   python3 infra/render.py --aws-account-id <your-12-digit-id>
   ```
   From here on, open files from `infra/.rendered/` (gitignored), not the templates.

### 1. AWS: S3 bucket
S3 → Create bucket
- Name: `hotel-bookings-landing-<your-account-id>`
- Region: Asia Pacific (Singapore)
- Keep **Block all public access** ON and default encryption (SSE-S3). Everything else default.

### 2. AWS: read-only policy
IAM → Policies → Create policy → JSON tab → paste
`infra/.rendered/aws/snowflake_s3_read_policy.json` → name it `snowflake-s3-landing-read`.

### 3. AWS: IAM role (temporary trust)
IAM → Roles → Create role
- Trusted entity: **AWS account** → **This account** → tick **Require external ID**, enter `0000`
- Attach policy `snowflake-s3-landing-read`
- Name: `snowflake-s3-landing-role`

The `0000` is a placeholder. Snowflake generates the real external ID in step 5.

### 4. Snowflake: roles, warehouses, databases, raw tables
In Snowsight, open a new SQL worksheet and run, top to bottom (Run All):
1. `01_roles_warehouses_databases.sql`
2. `02_raw_tables.sql`

### 5. Snowflake: storage integration
Run `03_storage_integration.sql`. In the `DESC INTEGRATION` output, copy:
- `STORAGE_AWS_IAM_USER_ARN`
- `STORAGE_AWS_EXTERNAL_ID`

### 6. AWS: real trust policy
Render the trust policy with those two values:
```bash
python3 infra/render.py --aws-account-id <id> --iam-user-arn '<arn>' --external-id '<external-id>'
```
IAM → Roles → `snowflake-s3-landing-role` → Trust relationships → Edit → replace everything
with `infra/.rendered/aws/snowflake_trust_policy.json`.

### 7. Upload test files
In the S3 Console, open the bucket and upload:
- `landing/bookings/arrival_date=2015-07-01/bookings_2015-07-01.csv` into the folder
  `bookings/arrival_date=2015-07-01/` (create the folders)
- `landing/fx_rates/eur_rates_2015-07-01_2017-08-31.json` into the folder `fx_rates/`

(Phase 2 automates this upload.)

### 8. Snowflake: stages + end-to-end check
Run `04_stages_and_verify.sql`. Success looks like:
- `LIST` shows both files
- The bookings query returns rows from `Resort Hotel` / `City Hotel`
- The FX query returns `EUR` and a THB rate of about 37.5

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `LIST` fails with "Access Denied" / "not authorized to perform sts:AssumeRole" | Trust policy still has `0000`, or the ARN / external ID was pasted wrong |
| Worked before, now access denied everywhere | The integration was re-created (new external ID). Redo step 6 |
| `LIST` works but returns nothing | File uploaded to the wrong prefix (check `bookings/` vs bucket root) |
| "Insufficient privileges" running 02 or 04 | 01 not run yet, or worksheet role isn't `LOADER` |
| "Location not allowed" | Bucket name in the stage URL doesn't match `STORAGE_ALLOWED_LOCATIONS` |

## Files

| File | Run as | Purpose |
|---|---|---|
| `snowflake/01_roles_warehouses_databases.sql` | ACCOUNTADMIN | Roles, warehouses, resource monitor, databases, grants |
| `snowflake/02_raw_tables.sql` | LOADER | File formats, raw tables, pipeline audit table |
| `snowflake/03_storage_integration.sql` | ACCOUNTADMIN | Snowflake ↔ S3 trust |
| `snowflake/04_stages_and_verify.sql` | LOADER | External stages and the end-to-end check |
| `aws/snowflake_s3_read_policy.json` | - | Read-only access to the landing bucket |
| `aws/snowflake_trust_policy_placeholder.json` | - | Reference: what the role's trust looks like in step 3 |
| `aws/snowflake_trust_policy.json` | - | Final trust policy for Snowflake's IAM user |
| `render.py` | - | Fills placeholders into `infra/.rendered/` |
