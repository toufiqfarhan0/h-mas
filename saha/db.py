"""Thread-safe SQLite (WAL) store for Saha's family, medicines, memories, turns, and alerts."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def utc_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else time.time()))


class SahaDB:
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

                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    text TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'local_index',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS medicines (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    dose TEXT NOT NULL,
                    schedule_time TEXT NOT NULL,
                    slot TEXT NOT NULL,
                    with_food INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'due',
                    taken_at TEXT,
                    notes TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    tone TEXT NOT NULL,
                    time_label TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    input_mode TEXT NOT NULL,
                    text TEXT NOT NULL,
                    reply TEXT NOT NULL,
                    guard_json TEXT NOT NULL,
                    hits_json TEXT NOT NULL,
                    tool_json TEXT NOT NULL,
                    audio_file TEXT,
                    latency_ms INTEGER NOT NULL,
                    voice_source TEXT NOT NULL,
                    memory_source TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    level TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    due_label TEXT NOT NULL DEFAULT 'Today',
                    assignee TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS profile_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def upsert_memory(self, memory_id: str, kind: str, title: str, text: str, tags: str = "", source: str = "local_index") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memories (id, kind, title, text, tags, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    kind=excluded.kind,
                    title=excluded.title,
                    text=excluded.text,
                    tags=excluded.tags,
                    source=excluded.source
                """,
                (memory_id[:64], kind[:40], title[:140], text[:1800], tags[:240], source, utc_iso()),
            )
            self._conn.commit()

    def list_memories(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM memories ORDER BY kind ASC, title ASC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, memory_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def upsert_medicine(self, med: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO medicines (id, name, dose, schedule_time, slot, with_food, status, taken_at, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    med["id"],
                    med["name"],
                    med["dose"],
                    med["schedule_time"],
                    med["slot"],
                    1 if med.get("with_food", True) else 0,
                    med.get("status", "due"),
                    med.get("taken_at"),
                    med.get("notes", ""),
                ),
            )
            self._conn.commit()

    def create_or_update_medicine(self, med: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO medicines (id, name, dose, schedule_time, slot, with_food, status, taken_at, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    dose=excluded.dose,
                    schedule_time=excluded.schedule_time,
                    slot=excluded.slot,
                    with_food=excluded.with_food,
                    notes=excluded.notes
                """,
                (
                    med["id"],
                    med["name"],
                    med["dose"],
                    med["schedule_time"],
                    med["slot"],
                    1 if med.get("with_food", True) else 0,
                    med.get("status", "due"),
                    med.get("taken_at"),
                    med.get("notes", ""),
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM medicines WHERE id = ?", (med["id"],)).fetchone()
            return {**dict(row), "with_food": bool(row["with_food"])}

    def delete_medicine(self, med_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM medicines WHERE id = ?", (med_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def list_medicines(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM medicines ORDER BY schedule_time ASC LIMIT ?", (limit,)).fetchall()
            return [{**dict(r), "with_food": bool(r["with_food"])} for r in rows]

    def mark_medicine_status(self, med_id: str, status: str) -> dict[str, Any] | None:
        now = utc_iso() if status == "taken" else None
        with self._lock:
            cur = self._conn.execute(
                "UPDATE medicines SET status = ?, taken_at = ? WHERE id = ?",
                (status, now, med_id),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = self._conn.execute("SELECT * FROM medicines WHERE id = ?", (med_id,)).fetchone()
            return {**dict(row), "with_food": bool(row["with_food"])} if row else None

    def add_event(self, kind: str, tone: str, time_label: str, title: str, detail: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (kind, tone, time_label, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, tone, time_label, title[:140], detail[:400], utc_iso()),
            )
            self._conn.commit()

    def list_events(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def add_alert(self, alert_id: str, category: str, level: str, title: str, detail: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO alerts (id, category, level, title, detail, resolved, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (alert_id, category, level, title[:140], detail[:400], utc_iso()),
            )
            self._conn.commit()

    def list_alerts(self, include_resolved: bool = True, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if include_resolved:
                rows = self._conn.execute("SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM alerts WHERE resolved = 0 ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            return [{**dict(r), "resolved": bool(r["resolved"])} for r in rows]

    def resolve_alert(self, alert_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("UPDATE alerts SET resolved = 1 WHERE id = ?", (alert_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def add_task(self, task_id: str, title: str, due_label: str = "Today", assignee: str = "") -> dict[str, Any]:
        now = utc_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks (id, title, due_label, assignee, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (task_id, title[:180], due_label[:60], assignee[:80], now),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return dict(row)

    def list_tasks(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END ASC, created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def set_task_status(self, task_id: str, status: str) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    def delete_task(self, task_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_profile(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM profile_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def set_profile(self, values: dict[str, str]) -> dict[str, str]:
        now = utc_iso()
        with self._lock:
            for k, v in values.items():
                self._conn.execute(
                    """
                    INSERT INTO profile_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                    """,
                    (k, v[:160], now),
                )
            self._conn.commit()
            rows = self._conn.execute("SELECT key, value FROM profile_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def add_conversation(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO conversations (
                    id, role, input_mode, text, reply, guard_json, hits_json,
                    tool_json, audio_file, latency_ms, voice_source, memory_source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["id"],
                    entry.get("role", "parent"),
                    entry.get("input_mode", "text"),
                    entry["text"][:2000],
                    entry["reply"][:2000],
                    json.dumps(entry.get("guard", {})),
                    json.dumps(entry.get("hits", [])),
                    json.dumps(entry.get("tool", {})),
                    entry.get("audio_file"),
                    int(entry.get("latency_ms", 0)),
                    entry.get("voice_source", "text_only"),
                    entry.get("memory_source", "local_index"),
                    entry.get("created_at", utc_iso()),
                ),
            )
            self._conn.commit()

    def update_conversation_tool(self, conv_id: str, tool: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE conversations SET tool_json = ? WHERE id = ?",
                (json.dumps(tool), conv_id),
            )
            self._conn.commit()

    def list_conversations(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM conversations ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["guard"] = json.loads(d.pop("guard_json"))
                d["hits"] = json.loads(d.pop("hits_json"))
                d["tool"] = json.loads(d.pop("tool_json"))
                d["audio_url"] = f"/api/audio/{d['audio_file']}" if d.get("audio_file") else None
                out.append(d)
            return out

    def close(self) -> None:
        with self._lock:
            self._conn.close()
