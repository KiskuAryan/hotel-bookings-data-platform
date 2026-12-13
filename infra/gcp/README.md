# Reporting setup: Gemini, Google Sheets, Looker Studio

One-time setup for the `report` job in the [daily workflow](../../.github/workflows/daily.yml):
the Gemini daily summary ([reporting/daily_summary.py](../../reporting/daily_summary.py)) and
the Sheets export behind the Looker Studio dashboard
([reporting/export_to_sheets.py](../../reporting/export_to_sheets.py)).

Each part is optional and the job degrades gracefully:

| Missing | What happens |
|---|---|
| `GEMINI_API_KEY` | the summary uses the template note instead of Gemini |
| `GOOGLE_SHEET_ID` variable | the Sheets steps are skipped; the summary still runs |

## What gets built

```mermaid
flowchart LR
    MARTS[(Snowflake MARTS)] -- "REPORTER_SVC<br/>(read-only)" --> JOB[GitHub Actions<br/>report job]
    JOB -- "aggregates only" --> GEM[Gemini API]
    GEM -- "draft, number-checked" --> JOB
    JOB -- "OIDC → WIF → service account<br/>(no key file)" --> SHEET[(Google Sheet<br/>one tab per table)]
    JOB -. optional .-> CHAT[Google Chat / Slack]
    SHEET --> LS[Looker Studio dashboard]
```

## 1. Snowflake: read-only service user

```bash
snow sql -f infra/snowflake/07_reporter_service_user.sql
```

```bash
bash infra/create_service_user_keys.sh REPORTER_SVC
```

```bash
gh secret set SNOWFLAKE_REPORTER_PRIVATE_KEY < ~/.snowflake/keys/reporter_svc.p8
```

## 2. Gemini API key

Create a key in [Google AI Studio](https://aistudio.google.com/apikey) and store it as a
secret. Only aggregated figures from a public dataset are sent, so the free tier is fine;
use a paid key for anything confidential, since free-tier prompts may be used by Google
to improve its products.

```bash
gh secret set GEMINI_API_KEY
```

The model is `gemini-3.8-flash` unless the repository variable `GEMINI_MODEL` says
otherwise (check the [models page](https://ai.google.dev/gemini-api/docs/models) for
current IDs).

## 3. Google Cloud: service account + Workload Identity Federation

Same idea as the AWS role: GitHub's OIDC token is exchanged for a short-lived Google token,
and only this repository's `main` branch may do it. The condition uses the repository's
numeric ID, not its name, so it works with either OIDC subject format (see INCIDENTS.md,
"OIDC subject") and a recreated repo with the same name can't use it.

```bash
PROJECT_ID=hotel-bookings-reporting     # an existing project works too
REPO_ID=$(gh api repos/KiskuAryan/hotel-bookings-data-platform --jq .id)
gcloud config set project "$PROJECT_ID"
gcloud services enable sheets.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
```

```bash
gcloud iam service-accounts create sheets-writer --display-name="GitHub Actions: dashboard Sheet writer"
```

```bash
gcloud iam workload-identity-pools create github --location=global --display-name="GitHub Actions"
```

```bash
gcloud iam workload-identity-pools providers create-oidc hotel-bookings-repo \
  --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id,attribute.ref=assertion.ref" \
  --attribute-condition="assertion.repository_id == '$REPO_ID' && assertion.ref == 'refs/heads/main'"
```

```bash
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
gcloud iam service-accounts add-iam-policy-binding "sheets-writer@$PROJECT_ID.iam.gserviceaccount.com" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository_id/$REPO_ID"
```

The service account gets **no project roles**. Its only access is the one Sheet shared
with it in the next step.

## 4. The Google Sheet

1. Create an empty Google Sheet (e.g. "Hotel bookings dashboard data").
2. **Share** it with `sheets-writer@<PROJECT_ID>.iam.gserviceaccount.com` as **Editor**.
3. Copy its ID from the URL: `docs.google.com/spreadsheets/d/<SHEET_ID>/edit`.

```bash
gh variable set GOOGLE_SHEET_ID --body "<SHEET_ID>"
gh variable set GCP_SERVICE_ACCOUNT --body "sheets-writer@$PROJECT_ID.iam.gserviceaccount.com"
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body "projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/providers/hotel-bookings-repo"
```

Then run the workflow once by hand (Actions → Daily pipeline → Run workflow) and check that
the tabs appear in the Sheet.

## 5. Optional: post the summary to chat

Create an incoming webhook in Google Chat (space → Apps & integrations → Webhooks) or Slack,
then:

```bash
gh secret set SUMMARY_WEBHOOK_URL
```

## 6. Looker Studio

Build the dashboard on the Sheet: [docs/dashboard.md](../../docs/dashboard.md).

## Running locally

```bash
.venv/bin/python reporting/daily_summary.py --no-post            # reads GEMINI_API_KEY from .env if set
```

```bash
.venv/bin/python reporting/export_to_sheets.py --csv-dir data/exports   # CSVs, no Google needed
```

To write the real Sheet from your laptop, sign in as yourself, impersonating the service
account (needs `roles/iam.serviceAccountTokenCreator` on it):

```bash
gcloud auth application-default login --impersonate-service-account="sheets-writer@$PROJECT_ID.iam.gserviceaccount.com" --scopes=https://www.googleapis.com/auth/spreadsheets,https://www.googleapis.com/auth/cloud-platform
```

To try unmerged dashboard models from the dev schemas (REPORTER can only read prod MARTS):

```bash
REPORT_MARTS_SCHEMA=ANALYTICS.DEV_MARTS REPORT_ROLE=TRANSFORMER REPORT_WAREHOUSE=TRANSFORMING_WH .venv/bin/python reporting/export_to_sheets.py --csv-dir data/exports
```
