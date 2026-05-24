"""SQLite-backed Edit Diff store.

This is the **most important** persistence in v0.1. Per ARCHITECTURE §1.1
principle 5, the (ai_version, user_version) pair captured here IS the
product's strategic asset — every other system feeds into and out of this.

Schema is intentionally simple; we'll let real usage drive normalization.
"""

from __future__ import annotations

import difflib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional


_SCHEMA = """
CREATE TABLE IF NOT EXISTS edit_diffs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    ts           TEXT NOT NULL,
    field_path   TEXT NOT NULL,
    ai_version   TEXT NOT NULL,
    user_version TEXT NOT NULL,
    diff_unified TEXT NOT NULL,
    review_label TEXT,            -- nullable; weekly review fills this
    notes        TEXT,
    schema_version TEXT NOT NULL DEFAULT '0.1.0'
);

CREATE INDEX IF NOT EXISTS idx_edit_diffs_session ON edit_diffs(session_id);
CREATE INDEX IF NOT EXISTS idx_edit_diffs_ts ON edit_diffs(ts);
CREATE INDEX IF NOT EXISTS idx_edit_diffs_label ON edit_diffs(review_label);
"""


def compute_diff(ai_version: str, user_version: str) -> str:
    """Return a unified-diff string.

    Stored alongside the raw versions so analysts can scan diffs quickly
    without recomputing.
    """
    return "\n".join(
        difflib.unified_diff(
            ai_version.splitlines(),
            user_version.splitlines(),
            fromfile="ai",
            tofile="user",
            lineterm="",
        )
    )


class EditDiffStore:
    """Thin SQLite wrapper.

    Use `get_default_store()` from app code; instantiate directly in tests.
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    def record(
        self,
        *,
        session_id: str,
        field_path: str,
        ai_version: str,
        user_version: str,
        notes: Optional[str] = None,
    ) -> int:
        """Insert one diff row. Returns row id.

        No-ops silently if ai_version == user_version (avoids polluting
        the dataset with non-edits).
        """
        if ai_version == user_version:
            return -1

        diff = compute_diff(ai_version, user_version)
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO edit_diffs
                    (session_id, ts, field_path, ai_version, user_version,
                     diff_unified, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    datetime.utcnow().isoformat(),
                    field_path,
                    ai_version,
                    user_version,
                    diff,
                    notes,
                ),
            )
            return int(cur.lastrowid or -1)

    def list_for_session(self, session_id: str) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM edit_diffs WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
            cols = [d[0] for d in conn.execute("SELECT * FROM edit_diffs LIMIT 0").description]
            return [dict(zip(cols, r)) for r in rows]

    def list_unreviewed(self, limit: int = 100) -> list[dict]:
        """Pull diffs awaiting weekly human review."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM edit_diffs
                WHERE review_label IS NULL
                ORDER BY ts DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            cols = [d[0] for d in conn.execute("SELECT * FROM edit_diffs LIMIT 0").description]
            return [dict(zip(cols, r)) for r in rows]

    def export_jsonl(self, out_path: str) -> int:
        """Dump all diffs as JSONL — handy for v0.5 weekly review pipelines."""
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM edit_diffs ORDER BY ts").fetchall()
            cols = [d[0] for d in conn.execute("SELECT * FROM edit_diffs LIMIT 0").description]
            with open(out_path, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(dict(zip(cols, r)), ensure_ascii=False) + "\n")
            return len(rows)


@lru_cache(maxsize=1)
def get_default_store() -> EditDiffStore:
    db_path = os.getenv("EDIT_DIFF_DB_PATH", "./data/edit_diffs.sqlite")
    return EditDiffStore(db_path)
