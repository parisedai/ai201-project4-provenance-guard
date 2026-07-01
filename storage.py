import json
import os
import sqlite3
from datetime import datetime, timezone


DATABASE_PATH = os.getenv("PROVENANCE_GUARD_DB", "provenance_guard.db")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS content_records (
                content_id TEXT PRIMARY KEY,
                creator_id TEXT NOT NULL,
                text TEXT NOT NULL,
                attribution TEXT NOT NULL,
                attribution_score REAL NOT NULL,
                confidence REAL NOT NULL,
                label TEXT NOT NULL,
                groq_score REAL NOT NULL,
                compression_score REAL,
                stylometric_score REAL NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                appeal_reasoning TEXT,
                appealed_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event_type TEXT NOT NULL,
                content_id TEXT NOT NULL,
                creator_id TEXT,
                payload_json TEXT NOT NULL
            )
            """
        )
        connection.commit()
        # Ensure migration: add compression_score column if missing
        cols = [r[1] for r in connection.execute("PRAGMA table_info(content_records)").fetchall()]
        if "compression_score" not in cols:
            try:
                connection.execute("ALTER TABLE content_records ADD COLUMN compression_score REAL")
                connection.commit()
            except Exception:
                # ignore migration errors in simple local dev
                pass


def save_content(record: dict) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO content_records (
                content_id, creator_id, text, attribution, attribution_score, confidence,
                label, groq_score, stylometric_score, status, created_at, updated_at,
                compression_score, appeal_reasoning, appealed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["content_id"],
                record["creator_id"],
                record["text"],
                record["attribution"],
                record["attribution_score"],
                record["confidence"],
                record["label"],
                record["groq_score"],
                record.get("stylometric_score"),
                record["status"],
                record["created_at"],
                record["updated_at"],
                record.get("compression_score"),
                record.get("appeal_reasoning"),
                record.get("appealed_at"),
            ),
        )
        connection.commit()


def update_content_for_appeal(content_id: str, creator_reasoning: str) -> dict | None:
    timestamp = now_iso()
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM content_records WHERE content_id = ?",
            (content_id,),
        ).fetchone()
        if row is None:
            return None

        connection.execute(
            """
            UPDATE content_records
            SET status = ?, appeal_reasoning = ?, appealed_at = ?, updated_at = ?
            WHERE content_id = ?
            """,
            ("under_review", creator_reasoning, timestamp, timestamp, content_id),
        )
        connection.commit()
        updated_row = connection.execute(
            "SELECT * FROM content_records WHERE content_id = ?",
            (content_id,),
        ).fetchone()
        return dict(updated_row) if updated_row else None


def get_content(content_id: str) -> dict | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM content_records WHERE content_id = ?",
            (content_id,),
        ).fetchone()
        return dict(row) if row else None


def log_event(event_type: str, content_id: str, creator_id: str | None, payload: dict) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO audit_log (timestamp, event_type, content_id, creator_id, payload_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (now_iso(), event_type, content_id, creator_id, json.dumps(payload, sort_keys=True)),
        )
        connection.commit()


def get_recent_log_entries(limit: int = 50) -> list[dict]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, timestamp, event_type, content_id, creator_id, payload_json
            FROM audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    entries: list[dict] = []
    for row in rows:
        payload = json.loads(row["payload_json"])
        entry = {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "event_type": row["event_type"],
            "content_id": row["content_id"],
            "creator_id": row["creator_id"],
        }
        entry.update(payload)
        entries.append(entry)
    return entries
