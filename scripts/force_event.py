from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Optional


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Force synthetic quota-change events by editing stored state."
    )
    parser.add_argument(
        "--db-path",
        default="data/monitor.db",
        help="SQLite path (default: data/monitor.db)",
    )
    parser.add_argument(
        "--program-key",
        required=True,
        help="Exact program_key. Example: 경북대학교::의예과",
    )
    parser.add_argument(
        "--mode",
        choices=("created", "increased"),
        required=True,
        help="created: set prev quota to NULL, increased: reduce prev quota",
    )
    parser.add_argument(
        "--delta",
        type=int,
        default=1,
        help="Reduction amount when mode=increased (default: 1)",
    )
    return parser.parse_args()


def to_int_or_none(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    return int(value)


def main() -> None:
    args = parse_args()
    db_path = Path(args.db_path)
    if not db_path.exists():
        raise SystemExit(f"DB not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    row = conn.execute(
        "SELECT program_key, university, department, quota FROM state WHERE program_key = ?",
        (args.program_key,),
    ).fetchone()

    if row is None:
        conn.close()
        raise SystemExit(f"program_key not found: {args.program_key}")

    current_quota = to_int_or_none(row["quota"])
    if args.mode == "created":
        new_quota = None
    else:
        if current_quota is None:
            new_quota = 0
        else:
            new_quota = max(0, current_quota - max(1, args.delta))

    conn.execute(
        "UPDATE state SET quota = ? WHERE program_key = ?",
        (new_quota, args.program_key),
    )
    conn.commit()
    conn.close()

    print("Updated")
    print(f"- key: {args.program_key}")
    print(f"- mode: {args.mode}")
    print(f"- quota: {current_quota} -> {new_quota}")


if __name__ == "__main__":
    main()
