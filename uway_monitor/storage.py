from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

from .models import ProgramRecord


class MonitorStore:
    def __init__(self, db_path: str) -> None:
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS state (
                program_key TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                university TEXT NOT NULL,
                department TEXT NOT NULL,
                admission_type TEXT,
                quota INTEGER,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outbox (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                sent_at TEXT
            );

            CREATE TABLE IF NOT EXISTS deadlines (
                university TEXT PRIMARY KEY,
                close_at_kst TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox(sent_at, created_at);
            CREATE INDEX IF NOT EXISTS idx_deadlines_close_at ON deadlines(close_at_kst);
            """
        )
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self) -> None:
        state_columns = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(state)").fetchall()
        }
        if "admission_type" not in state_columns:
            self.conn.execute("ALTER TABLE state ADD COLUMN admission_type TEXT")

    def close(self) -> None:
        self.conn.close()

    def get_meta(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            """
            INSERT INTO meta(key, value) VALUES(?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self.conn.commit()

    def delete_meta(self, key: str) -> None:
        self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self.conn.commit()

    def is_baseline_ready(self) -> bool:
        return self.get_meta("baseline_ready") == "1"

    def set_baseline_ready(self) -> None:
        self.set_meta("baseline_ready", "1")

    def get_state_quotas(self) -> Dict[str, Optional[int]]:
        rows = self.conn.execute("SELECT program_key, quota FROM state").fetchall()
        return {row["program_key"]: row["quota"] for row in rows}

    def upsert_programs(self, programs: List[ProgramRecord], observed_at: str) -> None:
        with self.conn:
            for program in programs:
                self.conn.execute(
                    """
                    INSERT INTO state(
                        program_key,
                        source,
                        university,
                        department,
                        admission_type,
                        quota,
                        first_seen_at,
                        last_seen_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(program_key) DO UPDATE SET
                        source = excluded.source,
                        university = excluded.university,
                        department = excluded.department,
                        admission_type = CASE
                            WHEN excluded.admission_type IS NULL OR excluded.admission_type = ''
                                THEN state.admission_type
                            ELSE excluded.admission_type
                        END,
                        quota = CASE
                            WHEN excluded.quota IS NULL THEN state.quota
                            ELSE excluded.quota
                        END,
                        last_seen_at = excluded.last_seen_at
                    """,
                    (
                        program.program_key,
                        program.source,
                        program.university,
                        program.department,
                        program.admission_type,
                        program.quota,
                        observed_at,
                        observed_at,
                    ),
                )

    def queue_message(self, message_id: str, kind: str, message: str, created_at: str) -> bool:
        cursor = self.conn.execute(
            """
            INSERT OR IGNORE INTO outbox(id, kind, message, created_at)
            VALUES(?, ?, ?, ?)
            """,
            (message_id, kind, message, created_at),
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def fetch_pending_messages(self, limit: int = 20) -> List[sqlite3.Row]:
        rows = self.conn.execute(
            """
            SELECT id, kind, message, created_at
            FROM outbox
            WHERE sent_at IS NULL
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return list(rows)

    def mark_message_sent(self, message_id: str, sent_at: str) -> None:
        self.conn.execute(
            "UPDATE outbox SET sent_at = ? WHERE id = ?",
            (sent_at, message_id),
        )
        self.conn.commit()

    def replace_deadlines(
        self,
        deadlines: Dict[str, datetime],
        observed_at: str,
    ) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM deadlines")
            for university, close_dt in sorted(deadlines.items()):
                self.conn.execute(
                    """
                    INSERT INTO deadlines(university, close_at_kst, updated_at)
                    VALUES(?, ?, ?)
                    """,
                    (
                        university,
                        close_dt.isoformat(timespec="minutes"),
                        observed_at,
                    ),
                )

    def list_deadlines(self) -> List[sqlite3.Row]:
        rows = self.conn.execute(
            """
            SELECT university, close_at_kst, updated_at
            FROM deadlines
            ORDER BY close_at_kst ASC, university ASC
            """
        ).fetchall()
        return list(rows)
