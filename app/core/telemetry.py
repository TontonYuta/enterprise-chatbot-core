import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from app.core.config import settings


class TelemetryStore:
    """Lightweight SQLite telemetry tracker for latency, grounding rate, and tool usage."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path or settings.KNOWLEDGE_DB_PATH)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    session_id TEXT NOT NULL,
                    intent TEXT NOT NULL,
                    source_status TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    tools_json TEXT NOT NULL,
                    used_web INTEGER NOT NULL,
                    used_vision INTEGER NOT NULL
                )
                """
            )
            conn.commit()

    def record(
        self,
        session_id: str,
        intent: str,
        source_status: str,
        latency_ms: int,
        tools_used: List[str],
        used_web: bool = False,
        used_vision: bool = False,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_logs
                (created_at, session_id, intent, source_status, latency_ms, tools_json, used_web, used_vision)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    session_id,
                    intent,
                    source_status,
                    int(latency_ms),
                    json.dumps(tools_used, ensure_ascii=False),
                    1 if used_web else 0,
                    1 if used_vision else 0,
                ),
            )
            conn.commit()

    def summary(self, limit: int = 20) -> Dict[str, Any]:
        with self._connect() as conn:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(AVG(latency_ms), 0) AS avg_latency,
                    SUM(CASE WHEN source_status = 'grounded' THEN 1 ELSE 0 END) AS grounded_count
                FROM telemetry_logs
                """
            ).fetchone()
            rows = conn.execute(
                "SELECT * FROM telemetry_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()

        total = int(agg["total"] or 0)
        grounded = int(agg["grounded_count"] or 0)
        return {
            "total_requests": total,
            "avg_latency_ms": round(float(agg["avg_latency"] or 0.0), 1),
            "grounded_rate": round((grounded / total) * 100, 1) if total > 0 else 0.0,
            "recent_logs": [
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "session_id": r["session_id"],
                    "intent": r["intent"],
                    "source_status": r["source_status"],
                    "latency_ms": r["latency_ms"],
                    "tools_used": json.loads(r["tools_json"]),
                    "used_web": bool(r["used_web"]),
                    "used_vision": bool(r["used_vision"]),
                }
                for r in rows
            ],
        }
