"""Read-only audit of database timestamp columns and runtime timezone policy.

Run from the backend environment so the normal ``DATABASE_URL`` is loaded::

    python ../scripts/audit_time_contract.py

The script never updates data and never prints historical row values.  It only
prints the current runtime clock pair for comparison.  A non-zero exit code
(2) means that the PostgreSQL session timezone differs from ``Asia/Shanghai``
or one or more populated ``timestamp without time zone`` columns need a human
to confirm whether their wall-clock values represent Beijing time or UTC before
any migration is considered.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _quote_identifier(value: str) -> str:
    """Quote an identifier returned by PostgreSQL metadata safely."""

    return '"' + value.replace('"', '""') + '"'


def main() -> int:
    from sqlalchemy import text

    from app.core.database import engine
    from app.core.time import BEIJING_TZ, now_beijing, now_utc

    with engine.connect() as connection:
        database_timezone = connection.execute(text("SHOW TIME ZONE")).scalar()
        rows = connection.execute(
            text(
                """
                SELECT table_schema, table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND data_type IN ('timestamp with time zone', 'timestamp without time zone')
                ORDER BY table_schema, table_name, ordinal_position
                """
            )
        ).mappings().all()

        columns: list[dict[str, object]] = []
        naive_columns: list[dict[str, object]] = []
        for row in rows:
            item = {
                "schema": str(row["table_schema"]),
                "table": str(row["table_name"]),
                "column": str(row["column_name"]),
                "data_type": str(row["data_type"]),
            }
            columns.append(item)
            if item["data_type"] != "timestamp without time zone":
                continue

            # Metadata names originate from information_schema; quote them
            # before constructing the count query and do not select values.
            qualified = f"{_quote_identifier(str(row['table_schema']))}.{_quote_identifier(str(row['table_name']))}"
            column = _quote_identifier(str(row["column_name"]))
            non_null_count = connection.execute(
                text(f"SELECT count(*) FROM {qualified} WHERE {column} IS NOT NULL")
            ).scalar()
            naive_columns.append({**item, "non_null_count": int(non_null_count or 0)})

    process_tz = os.environ.get("TZ")
    issues: list[str] = []
    if process_tz and process_tz != BEIJING_TZ.key:
        issues.append("process_timezone_mismatch")
    if str(database_timezone) != BEIJING_TZ.key:
        issues.append("database_timezone_mismatch")
    if any(item["non_null_count"] for item in naive_columns):
        issues.append("populated_naive_timestamp_column")

    report = {
        "status": "review_required" if issues else "ok",
        "issues": issues,
        "process_tz": process_tz,
        "python_now_beijing": now_beijing().isoformat(),
        "python_now_utc": now_utc().isoformat(),
        "beijing_timezone": BEIJING_TZ.key,
        "database_timezone": str(database_timezone) if database_timezone else None,
        "timestamp_columns": columns,
        "naive_columns": naive_columns,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["status"] == "review_required" else 0


if __name__ == "__main__":
    raise SystemExit(main())
