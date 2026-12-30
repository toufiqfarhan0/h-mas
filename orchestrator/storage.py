"""Thread-safe SQLite (WAL) persistence for Promise Ledger cases, traces, and drills."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def utc_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else time.time()))


class Storage:
    """Single-connection WAL SQLite store guarded by a threading lock."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA busy_timeout=5000;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    vendor TEXT NOT NULL,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    audio_filename TEXT NOT NULL,
                    audio_path TEXT NOT NULL,
                    audio_sha256 TEXT NOT NULL,
                    audio_duration_sec REAL NOT NULL,
                    doc_filename TEXT NOT NULL,
                    doc_path TEXT NOT NULL,
                    doc_sha256 TEXT NOT NULL,
                    doc_text TEXT NOT NULL,
                    transcript_json TEXT NOT NULL,
                    findings_json TEXT NOT NULL,
                    alarms_json TEXT NOT NULL,
                    pinecone_hits_json TEXT NOT NULL,
                    box_vault_json TEXT NOT NULL,
                    counterparty_json TEXT NOT NULL,
                    total_delta_cents INTEGER NOT NULL,
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id TEXT,
                    step TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS drills (
                    id TEXT PRIMARY KEY,
                    alarm TEXT NOT NULL,
                    canary_touched INTEGER NOT NULL,
                    canary_exfiltrated INTEGER NOT NULL,
                    bytes_exfiltrated INTEGER NOT NULL,
                    egress_blocked INTEGER NOT NULL,
                    checkpoint_restored INTEGER NOT NULL,
                    restore_ms INTEGER NOT NULL,
                    events_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def upsert_case(self, record: dict[str, Any]) -> None:
        now = utc_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO cases (
                    id, title, vendor, category, status, verdict, summary,
                    audio_filename, audio_path, audio_sha256, audio_duration_sec,
                    doc_filename, doc_path, doc_sha256, doc_text,
                    transcript_json, findings_json, alarms_json,
                    pinecone_hits_json, box_vault_json, counterparty_json,
                    total_delta_cents, is_sample, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    vendor=excluded.vendor,
                    category=excluded.category,
                    status=excluded.status,
                    verdict=excluded.verdict,
                    summary=excluded.summary,
                    audio_filename=excluded.audio_filename,
                    audio_path=excluded.audio_path,
                    audio_sha256=excluded.audio_sha256,
                    audio_duration_sec=excluded.audio_duration_sec,
                    doc_filename=excluded.doc_filename,
                    doc_path=excluded.doc_path,
                    doc_sha256=excluded.doc_sha256,
                    doc_text=excluded.doc_text,
                    transcript_json=excluded.transcript_json,
                    findings_json=excluded.findings_json,
                    alarms_json=excluded.alarms_json,
                    pinecone_hits_json=excluded.pinecone_hits_json,
                    box_vault_json=excluded.box_vault_json,
                    counterparty_json=excluded.counterparty_json,
                    total_delta_cents=excluded.total_delta_cents,
                    is_sample=excluded.is_sample,
                    updated_at=excluded.updated_at
                """,
                (
                    record["id"],
                    record["title"],
                    record["vendor"],
                    record["category"],
                    record["status"],
                    record["verdict"],
                    record["summary"],
                    record["audio_filename"],
                    record["audio_path"],
                    record["audio_sha256"],
                    float(record["audio_duration_sec"]),
                    record["doc_filename"],
                    record["doc_path"],
                    record["doc_sha256"],
                    record["doc_text"],
                    json.dumps(record["transcript"]),
                    json.dumps(record["findings"]),
                    json.dumps(record["alarms"]),
                    json.dumps(record["pinecone_hits"]),
                    json.dumps(record["box_vault"]),
                    json.dumps(record["counterparty"]),
                    int(record["total_delta_cents"]),
                    1 if record.get("is_sample") else 0,
                    record.get("created_at", now),
                    now,
                ),
            )
            self._conn.commit()

    def _hydrate_case(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "vendor": row["vendor"],
            "category": row["category"],
            "status": row["status"],
            "verdict": row["verdict"],
            "summary": row["summary"],
            "audio_filename": row["audio_filename"],
            "audio_path": row["audio_path"],
            "audio_sha256": row["audio_sha256"],
            "audio_duration_sec": row["audio_duration_sec"],
            "doc_filename": row["doc_filename"],
            "doc_path": row["doc_path"],
            "doc_sha256": row["doc_sha256"],
            "doc_text": row["doc_text"],
            "transcript": json.loads(row["transcript_json"]),
            "findings": json.loads(row["findings_json"]),
            "alarms": json.loads(row["alarms_json"]),
            "pinecone_hits": json.loads(row["pinecone_hits_json"]),
            "box_vault": json.loads(row["box_vault_json"]),
            "counterparty": json.loads(row["counterparty_json"]),
            "total_delta_cents": row["total_delta_cents"],
            "is_sample": bool(row["is_sample"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_cases(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM cases ORDER BY is_sample DESC, updated_at DESC").fetchall()
            return [self._hydrate_case(r) for r in rows]

    def count_cases(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM cases").fetchone()
            return int(row["cnt"]) if row else 0

    def list_case_ids(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT id FROM cases").fetchall()
            return {str(r["id"]) for r in rows}

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
            return self._hydrate_case(row) if row else None

    def update_case_json_field(self, case_id: str, field: str, value: Any, status: str | None = None) -> bool:
        allowed = {"box_vault_json", "counterparty_json", "pinecone_hits_json", "alarms_json"}
        if field not in allowed:
            raise ValueError(f"Field not updatable: {field}")
        now = utc_iso()
        with self._lock:
            if status is not None:
                cur = self._conn.execute(
                    f"UPDATE cases SET {field} = ?, status = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(value), status, now, case_id),
                )
            else:
                cur = self._conn.execute(
                    f"UPDATE cases SET {field} = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(value), now, case_id),
                )
            self._conn.commit()
            return cur.rowcount > 0

    def add_event(
        self,
        step: str,
        source: str,
        status: str,
        duration_ms: int,
        detail: str,
        case_id: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO events (case_id, step, source, status, duration_ms, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (case_id, step, source, status, int(duration_ms), detail[:500], utc_iso()),
            )
            self._conn.commit()

    def list_events(self, case_id: str | None = None, limit: int = 120) -> list[dict[str, Any]]:
        with self._lock:
            if case_id:
                rows = self._conn.execute(
                    "SELECT * FROM events WHERE case_id = ? ORDER BY id DESC LIMIT ?",
                    (case_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def count_analyses_today(self) -> int:
        day_prefix = utc_iso()[:10]
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM events WHERE step IN ('case_pipeline_start', 'case_pipeline') AND created_at LIKE ?",
                (f"{day_prefix}%",),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def record_drill(self, drill: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO drills (
                    id, alarm, canary_touched, canary_exfiltrated, bytes_exfiltrated,
                    egress_blocked, checkpoint_restored, restore_ms, events_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    drill["id"],
                    drill["alarm"],
                    1 if drill["canary_touched"] else 0,
                    1 if drill["canary_exfiltrated"] else 0,
                    int(drill["bytes_exfiltrated"]),
                    1 if drill["egress_blocked"] else 0,
                    1 if drill["checkpoint_restored"] else 0,
                    int(drill["restore_ms"]),
                    json.dumps(drill["events"]),
                    drill.get("created_at", utc_iso()),
                ),
            )
            self._conn.commit()

    def list_drills(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM drills ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
            return [
                {
                    "id": r["id"],
                    "alarm": r["alarm"],
                    "canary_touched": bool(r["canary_touched"]),
                    "canary_exfiltrated": bool(r["canary_exfiltrated"]),
                    "bytes_exfiltrated": r["bytes_exfiltrated"],
                    "egress_blocked": bool(r["egress_blocked"]),
                    "checkpoint_restored": bool(r["checkpoint_restored"]),
                    "restore_ms": r["restore_ms"],
                    "events": json.loads(r["events_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
