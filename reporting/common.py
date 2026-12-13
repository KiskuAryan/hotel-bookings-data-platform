"""Shared helpers for the reporting jobs: settings and a read-only Snowflake connection."""

import logging
import os
import sys
from pathlib import Path

import snowflake.connector

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Where the reporting jobs read from. Prod marts by default; point it at DEV_MARTS to try
# a change before it is merged (e.g. REPORT_MARTS_SCHEMA=ANALYTICS.DEV_MARTS).
DEFAULT_MARTS_SCHEMA = "ANALYTICS.MARTS"


def load_dotenv(path: Path = PROJECT_ROOT / ".env") -> None:
    """Minimal .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Missing setting {name}. Set it in .env (see .env.example) or the environment.")
    return value


def quiet_libraries() -> None:
    """The Snowflake and Google clients log every request at INFO; keep warnings only."""
    for name in ("snowflake", "httpx", "google_genai", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)


def marts_schema() -> str:
    return os.environ.get("REPORT_MARTS_SCHEMA", DEFAULT_MARTS_SCHEMA)


def connect_snowflake(query_tag: str) -> snowflake.connector.SnowflakeConnection:
    """Always runs as REPORTER on REPORTING_WH: read-only, and only the marts.
    Secondary roles are switched off so a user holding other roles gets no more than
    REPORTER (see INCIDENTS.md, DEFAULT_SECONDARY_ROLES)."""
    common = dict(
        # Overridable only to try unmerged models in DEV_MARTS, which REPORTER can't read
        role=os.environ.get("REPORT_ROLE", "REPORTER"),
        warehouse=os.environ.get("REPORT_WAREHOUSE", "REPORTING_WH"),
        session_parameters={"QUERY_TAG": query_tag},
        enable_server_session_keep_alive_auto_detection=False,
    )
    if os.environ.get("SNOWFLAKE_ACCOUNT"):  # CI: service user REPORTER_SVC, key-pair auth
        con = snowflake.connector.connect(
            account=require_env("SNOWFLAKE_ACCOUNT"),
            user=require_env("SNOWFLAKE_USER"),
            authenticator="SNOWFLAKE_JWT",
            private_key_file=require_env("SNOWFLAKE_PRIVATE_KEY_PATH"),
            **common,
        )
    else:  # local: named connection in ~/.snowflake/config.toml
        con = snowflake.connector.connect(
            connection_name=os.environ.get("SNOWFLAKE_CONNECTION_NAME", "hotel_admin"), **common
        )
    con.cursor().execute("USE SECONDARY ROLES NONE")
    return con


def fetch_dicts(cur, sql: str, params=None) -> list[dict]:
    """Run a query and return rows as dicts with lower-case column names."""
    cur.execute(sql, params)
    columns = [c[0].lower() for c in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]
