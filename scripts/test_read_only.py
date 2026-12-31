"""Prove that the agent's account can read the data but cannot change it.

This skips the SQL checks on purpose, to test the account itself.
"""
import sys
from pathlib import Path

from google.api_core.exceptions import Forbidden

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from database import DEMAND_TABLE, LOCATION, PROJECT_ID, get_client


def is_denied(sql: str) -> bool:
    try:
        get_client().query(sql, location=LOCATION).result()
    except Forbidden:
        return True
    return False


def main() -> None:
    [row] = get_client().query(f"SELECT COUNT(*) AS n FROM `{DEMAND_TABLE}`", location=LOCATION).result()
    tests = {
        "Create a table": f"CREATE TABLE `{PROJECT_ID}.energy.write_test` (x INT64)",
        "Read the Citi Bike data": f"SELECT COUNT(*) FROM `{PROJECT_ID}.citibike.stations`",
    }
    results = {name: is_denied(sql) for name, sql in tests.items()}
    print(f"  Read the energy data: allowed ({row.n:,} rows)")
    for name, denied in results.items():
        print(f"  {name}: {'denied' if denied else 'ALLOWED, THIS IS A PROBLEM'}")
    if not all(results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
