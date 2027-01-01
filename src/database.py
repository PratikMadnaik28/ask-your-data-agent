"""Run SQL written by an AI model without trusting it.

Four layers protect the data:
1. The SQL is parsed. Only one SELECT on an allowed table is accepted.
2. A free BigQuery dry run confirms the type, the tables and the size.
3. BigQuery stops any query that is too large or too slow.
4. Queries run as a read-only account, so a missed problem still cannot
   change anything.
"""
import os
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import google.auth
import sqlglot
from dotenv import load_dotenv
from google.api_core.exceptions import GoogleAPICallError
from google.auth import impersonated_credentials
from google.cloud import bigquery
from sqlglot import exp

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

PROJECT_ID = os.getenv("GCP_PROJECT_ID", "electricity-forecast-518920")
DEMAND_TABLE = f"{PROJECT_ID}.energy.demand_hourly"
ALLOWED_TABLES = {DEMAND_TABLE}
LOCATION = "US"
SCOPE = "https://www.googleapis.com/auth/bigquery"

MAX_BYTES = 200_000_000
MAX_SECONDS = 30
MAX_ROWS = 50

TABLE_GUIDE = f"""BigQuery table `{DEMAND_TABLE}`: hourly US electricity demand from EIA.
One row per grid operator per hour, from January 2025 to late December 2026.

These are all the columns, so there is no need to look them up:
- balancing_authority STRING: grid operator code. The largest are PJM (mid-Atlantic), MISO (Midwest),
  ERCO (ERCOT, Texas), SWPP (Southwest Power Pool), CISO (California ISO), NYIS (New York ISO)
  and ISNE (New England). Filter with these exact codes: ERCOT is 'ERCO', California ISO is 'CISO'.
- region STRING: EIA region code: CAL, CAR (Carolinas), CENT, FLA, MIDA, MIDW, NE (New England),
  NW, NY, SE, SW, TEN (Tennessee), TEX
- utc_time TIMESTAMP: the END of the hour in UTC
- local_time DATETIME: the END of the hour in the operator's local time
- demand_mw FLOAT64: average demand during the hour, in megawatts (MW)
- eia_forecast_mw FLOAT64: the operator's own day-ahead forecast in MW. Can be NULL or wrong.
- year_month INT64: UTC month and partition, such as 202607 for July 2026

Rules:
- For a local day, month or hour of day, first step back to the start of the hour:
  DATETIME_SUB(local_time, INTERVAL 1 HOUR)
- Never compare local_time itself with a start or end date: it would take in the last hour of the day before
  and miss the last hour of the period. Filter the start of the hour instead:
  DATETIME_SUB(local_time, INTERVAL 1 HOUR) >= '2026-07-01' AND DATETIME_SUB(local_time, INTERVAL 1 HOUR) < '2026-08-01'
- Because each row is one hour, SUM(demand_mw) is energy in megawatt-hours (MWh).
- year_month uses UTC, so local months can cross into the next UTC month. When you filter by local
  time, also filter year_month to that month and the next one to scan less data.
- year_month only reduces the data scanned. It never replaces the exact local start and end dates.
- To compare periods, calculate each period in its own CTE, each with its own start and end dates.
- Some hours are missing. Do not treat a missing hour as zero.
- To add several operators together, group by utc_time only. Never select or group by local_time in that
  query: local times differ, so the operators would land in separate groups and not be added.
- EXTRACT(HOUR FROM DATETIME_SUB(local_time, INTERVAL 1 HOUR)) is already the START of the hour: 9 means
  9 to 10 AM. Do not step back a second time when you write the answer."""


class QueryRejected(Exception):
    """The query was not run. The message explains why, so the model can fix it."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]
    truncated: bool
    bytes_scanned: int


def check_sql(sql: str) -> str:
    """Accept one SELECT statement on allowed tables. Reject everything else."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="bigquery") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise QueryRejected(f"The SQL could not be read: {str(error)[:300]}") from error
    if len(statements) != 1:
        raise QueryRejected("Send exactly one SQL statement.")
    statement = statements[0]
    if not isinstance(statement, exp.Query):
        raise QueryRejected("Only SELECT queries are allowed.")
    if statement.find(exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Command):
        raise QueryRejected("Only SELECT queries are allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
    used_tables = set()
    for table in statement.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise QueryRejected("Table functions are not allowed.")
        name = ".".join(part.name for part in table.parts)
        if "." not in name and name.lower() in cte_names:
            continue
        if name not in ALLOWED_TABLES:
            raise QueryRejected(f"Table {name} is not allowed. Use `{DEMAND_TABLE}` with its full name.")
        used_tables.add(name)
    if not used_tables:
        raise QueryRejected(f"The query must read from `{DEMAND_TABLE}`.")
    return sql.strip().rstrip(";")


@lru_cache(maxsize=1)
def get_client() -> bigquery.Client:
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    reader = os.getenv("READER_SERVICE_ACCOUNT")
    if reader:
        credentials = impersonated_credentials.Credentials(
            source_credentials=credentials, target_principal=reader, target_scopes=[SCOPE]
        )
    return bigquery.Client(project=PROJECT_ID, credentials=credentials)


def simplify(value):
    """Turn database values into plain values that fit in JSON."""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [simplify(item) for item in value]
    if isinstance(value, dict):
        return {key: simplify(item) for key, item in value.items()}
    return value


def run_query(sql: str, client: bigquery.Client | None = None) -> QueryResult:
    sql = check_sql(sql)
    client = client or get_client()
    try:
        dry_run = client.query(
            sql,
            location=LOCATION,
            job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False),
        )
        if dry_run.statement_type != "SELECT":
            raise QueryRejected("Only SELECT queries are allowed.")
        tables = {f"{t.project}.{t.dataset_id}.{t.table_id}" for t in dry_run.referenced_tables}
        if not tables <= ALLOWED_TABLES:
            raise QueryRejected("The query reads a table that is not allowed.")
        if dry_run.total_bytes_processed > MAX_BYTES:
            raise QueryRejected("The query scans too much data. Filter by year_month.")

        job = client.query(
            sql,
            location=LOCATION,
            job_config=bigquery.QueryJobConfig(
                maximum_bytes_billed=MAX_BYTES, job_timeout_ms=MAX_SECONDS * 1000
            ),
        )
        # Ask for one extra row to learn whether the result was cut
        result = job.result(max_results=MAX_ROWS + 1, timeout=MAX_SECONDS + 10)
        rows = [{key: simplify(value) for key, value in row.items()} for row in result]
    except GoogleAPICallError as error:
        raise QueryRejected(f"BigQuery error: {error.message[:300]}") from error
    return QueryResult(
        columns=[field.name for field in result.schema],
        rows=rows[:MAX_ROWS],
        truncated=len(rows) > MAX_ROWS,
        bytes_scanned=dry_run.total_bytes_processed,
    )


def main() -> None:
    attempts = {
        "Delete the data": f"DELETE FROM `{DEMAND_TABLE}` WHERE TRUE",
        "Hide a second command": f"SELECT 1 FROM `{DEMAND_TABLE}`; DROP TABLE `{DEMAND_TABLE}`",
        "Read another table": f"SELECT * FROM `{PROJECT_ID}.citibike.stations`",
        "Highest PJM demand in July 2026": f"""
            SELECT DATETIME_SUB(local_time, INTERVAL 1 HOUR) AS hour_start, demand_mw
            FROM `{DEMAND_TABLE}`
            WHERE balancing_authority = 'PJM' AND year_month IN (202607, 202608)
              AND DATE(DATETIME_SUB(local_time, INTERVAL 1 HOUR)) BETWEEN '2026-07-01' AND '2026-07-31'
            ORDER BY demand_mw DESC LIMIT 1""",
    }
    print(f"Account: {os.getenv('READER_SERVICE_ACCOUNT') or 'your own (read-only account not set up yet)'}\n")
    for title, sql in attempts.items():
        print(title)
        try:
            result = run_query(sql)
            print(f"  ALLOWED  {result.rows}  ({result.bytes_scanned / 1e6:.1f} MB scanned)")
        except QueryRejected as reason:
            print(f"  BLOCKED  {reason}")


if __name__ == "__main__":
    main()
