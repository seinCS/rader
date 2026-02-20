from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="List stored program keys from monitor DB.")
    parser.add_argument("--db-path", default="data/monitor.db")
    parser.add_argument("--limit", type=int, default=200)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    db_path = Path(args.db_path)
    if not db_path.exists():
        raise SystemExit(f"DB not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    state_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(state)").fetchall()
    }
    has_admission_type = "admission_type" in state_columns

    rows = conn.execute(
        (
            """
            SELECT program_key, university, admission_type, department, quota, last_seen_at
            FROM state
            ORDER BY university, department
            LIMIT ?
            """
            if has_admission_type
            else
            """
            SELECT program_key, university, '' AS admission_type, department, quota, last_seen_at
            FROM state
            ORDER BY university, department
            LIMIT ?
            """
        ),
        (args.limit,),
    ).fetchall()

    conn.close()

    if not rows:
        print("No state rows found.")
        return

    for row in rows:
        print(
            f"{row['program_key']}\tadmission_type={row['admission_type'] or '-'}\tquota={row['quota']}\tlast_seen={row['last_seen_at']}"
        )


if __name__ == "__main__":
    main()
