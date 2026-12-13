# Phase 1: Cloud and Snowflake Setup

Everything here is done once. Each step is saved as a file so the setup is reviewable and
repeatable. It can be done by clicking through the AWS Console and Snowsight (steps below),
or from the terminal with the AWS CLI and Snowflake CLI (see [Setup via CLI](#setup-via-cli),
which is how this project was actually set up).

**Regions:** Snowflake runs in AWS `ap-southeast-1` (Singapore). The S3 bucket is in
`ap-southeast-2` (Sydney), because the AWS account is a region-bound project created in
Sydney. Snowflake reads across regions without any change to the setup. The cross-region
transfer cost for this project's ~20 MB of data is a fraction of a cent. With a free choice,
put the bucket in the same region as Snowflake.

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
   Console: set the region to your bucket's region and copy your 12-digit
   **account ID**.
2. Fill in the templates with your account ID:
   ```bash
   python3 infra/render.py --aws-account-id <your-12-digit-id>
   ```
   From here on, open files from `infra/.rendered/` (gitignored), not the templates.

### 1. AWS: S3 bucket
S3 → Create bucket
- Name: `hotel-bookings-landing-<your-account-id>`
- Region: same as Snowflake if possible (this project: Asia Pacific (Sydney))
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

## Setup via CLI

The same steps from the terminal. Requires `aws login` (temporary console credentials, no
access keys) and a Snowflake CLI connection using key-pair auth (`snow connection add
--authenticator SNOWFLAKE_JWT --private-key-file ...`).

```bash
ID=<aws-account-id>; B=hotel-bookings-landing-$ID; R=ap-southeast-2
python3 infra/render.py --aws-account-id $ID

# Snowflake: roles, warehouses, databases, raw tables
snow sql -f infra/.rendered/snowflake/01_roles_warehouses_databases.sql
snow sql -f infra/.rendered/snowflake/02_raw_tables.sql

# AWS: private bucket, read-only policy, role with placeholder trust
aws s3api create-bucket --bucket $B --region $R --create-bucket-configuration LocationConstraint=$R
aws s3api put-public-access-block --bucket $B --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws iam create-policy --policy-name snowflake-s3-landing-read \
  --policy-document file://infra/.rendered/aws/snowflake_s3_read_policy.json
aws iam create-role --role-name snowflake-s3-landing-role \
  --assume-role-policy-document file://infra/.rendered/aws/snowflake_trust_policy_placeholder.json
aws iam attach-role-policy --role-name snowflake-s3-landing-role \
  --policy-arn arn:aws:iam::$ID:policy/snowflake-s3-landing-read

# Snowflake: integration, then copy its two values into the real trust policy
snow sql -f infra/.rendered/snowflake/03_storage_integration.sql
python3 infra/render.py --aws-account-id $ID --iam-user-arn '<arn>' --external-id '<id>'
aws iam update-assume-role-policy --role-name snowflake-s3-landing-role \
  --policy-document file://infra/.rendered/aws/snowflake_trust_policy.json

# Test files, then stages + end-to-end check (run as LOADER)
aws s3 cp landing/ s3://$B/ --recursive --exclude "*" \
  --include "bookings/arrival_date=2015-07-01/*" --include "fx_rates/*"
snow sql -f infra/.rendered/snowflake/04_stages_and_verify.sql
```

### Fallback used in this project: key-based stages

This project's AWS account is a free-plan "project", whose organization-level resource
control policy blocks Snowflake's IAM user from assuming the role (see INCIDENTS.md). The
stages therefore use a read-only IAM user's access key instead:

```bash
bash infra/setup_stage_credentials.sh <aws-account-id>   # also rotates the key on re-run
```

On a regular AWS account, skip this and use the storage integration (`04_stages_and_verify.sql`).

## Automation access (Phase 5)

| What | Created by | Used by |
|---|---|---|
| Snowflake users `LOADER_SVC`, `DBT_SVC` (one role each, key-pair) | `snowflake/05_service_users.sql`, `create_service_user_keys.sh` | GitHub Actions |
| AWS OIDC provider `token.actions.githubusercontent.com` | `aws iam create-open-id-connect-provider` | GitHub Actions |
| AWS role `github-actions-landing-writer` (upload to `bookings/`, `fx_rates/` only; `main` branch only) | `aws/github_actions_*.json` | Daily workflow |
| Snowflake user `REPORTER_SVC` (role `REPORTER`, read-only on `MARTS`) | `snowflake/07_reporter_service_user.sql` | Daily workflow, `report` job |
| Google service account `sheets-writer` via Workload Identity (`main` only) | [gcp/README.md](gcp/README.md) | Daily workflow, `report` job |

GitHub repository settings: secrets `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_LOADER_PRIVATE_KEY`,
`SNOWFLAKE_DBT_PRIVATE_KEY`, `SNOWFLAKE_REPORTER_PRIVATE_KEY`, `GEMINI_API_KEY`
(`SUMMARY_WEBHOOK_URL` optional); variables `LANDING_BUCKET`, `AWS_REGION`, `AWS_ROLE_ARN`,
`GOOGLE_SHEET_ID`, `GCP_SERVICE_ACCOUNT`, `GCP_WORKLOAD_IDENTITY_PROVIDER` (`GEMINI_MODEL` optional).

To rotate a service user's key: delete its files in `~/.snowflake/keys/`, re-run
`create_service_user_keys.sh <USER>`, then update the matching GitHub secret.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `LIST` fails with "Access Denied" / "not authorized to perform sts:AssumeRole" | Trust policy still has `0000`, or the ARN / external ID was pasted wrong |
| Worked before, now access denied everywhere | The integration was re-created (new external ID). Redo step 6 |
| `LIST` works but returns nothing | File uploaded to the wrong prefix (check `bookings/` vs bucket root) |
| "Insufficient privileges" running 02 or 04 | 01 not run yet, or worksheet role isn't `LOADER` |
| "Location not allowed" | Bucket name in the stage URL doesn't match `STORAGE_ALLOWED_LOCATIONS` |
| `sts:AssumeRole` denied although the trust policy is correct | Org-level RCP/SCP blocks outside principals (e.g. AWS free-plan project accounts). Use the key-based fallback |
| S3 `NotSignedUp` on a brand-new AWS account | Account activation isn't finished. See INCIDENTS.md |
| Snowflake CLI: `JWT token is invalid` | Public key not set on the user. `DESC USER` → `RSA_PUBLIC_KEY_FP` must match the local key's fingerprint |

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
