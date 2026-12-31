"""Synthetic single-machine ConversationStore with real SQLite statement tracing."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
import threading
import time
from typing import Callable


@dataclass
class SqlStats:
    """Measured SQLite statement counts recorded via sqlite3.set_trace_callback."""

    reads: int = 0
    writes: int = 0
    version_bumps: int = 0
    simulated_rpcs: int = 0

    def attach(self, conn: sqlite3.Connection) -> None:
        def _trace(sql: str) -> None:
            head = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ""
            if head == "SELECT":
                self.reads += 1
            elif head in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
                self.writes += 1

        conn.set_trace_callback(_trace)


class ConversationStore:
    """Core store persisting thread, turns, items, and events in SQLite."""

    def __init__(self, db_path: str = ":memory:", stats: SqlStats | None = None) -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.stats = stats if stats is not None else SqlStats()
        self._subscribers: list[Callable[[dict[str, object]], None]] = []
        self._init_schema()
        self.stats.attach(self._conn)

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS threads (
                    thread_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS turns (
                    turn_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_items (
                    item_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress_text TEXT,
                    result_json TEXT,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    item_id TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def subscribe(self, fn: Callable[[dict[str, object]], None]) -> None:
        self._subscribers.append(fn)

    def create_thread_and_turn(self, thread_id: str, turn_id: str) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO threads (thread_id, revision, updated_at) VALUES (?, 1, ?)",
                (thread_id, now),
            )
            self._conn.execute(
                "INSERT INTO turns (turn_id, thread_id, status, updated_at) VALUES (?, ?, 'in_progress', ?)",
                (turn_id, thread_id, now),
            )
            self._conn.commit()

    def record_tool_started(self, thread_id: str, turn_id: str, item_id: str, tool_name: str) -> int:
        event = self._write_item_change(
            thread_id=thread_id,
            turn_id=turn_id,
            event_type="item.started",
            item_id=item_id,
            sql=(
                "INSERT INTO conversation_items "
                "(item_id, thread_id, turn_id, tool_name, status, progress_text, result_json, updated_at) "
                "VALUES (?, ?, ?, ?, 'in_progress', '', NULL, ?)"
            ),
            params=(item_id, thread_id, turn_id, tool_name, time.time()),
        )
        self._publish(event)
        return int(event["seq"])

    def record_tool_progress(self, thread_id: str, turn_id: str, item_id: str, progress_text: str) -> int:
        """Persists ephemeral progress to SQLite and bumps global thread.revision."""
        event = self._write_item_change(
            thread_id=thread_id,
            turn_id=turn_id,
            event_type="item.updated",
            item_id=item_id,
            sql="UPDATE conversation_items SET progress_text = ?, updated_at = ? WHERE item_id = ?",
            params=(progress_text, time.time(), item_id),
        )
        self._publish(event)
        return int(event["seq"])

    def commit_tool_result(self, thread_id: str, turn_id: str, item_id: str, result: dict[str, object]) -> int:
        event = self._write_item_change(
            thread_id=thread_id,
            turn_id=turn_id,
            event_type="items.committed",
            item_id=item_id,
            sql="UPDATE conversation_items SET status = 'completed', result_json = ?, updated_at = ? WHERE item_id = ?",
            params=(json.dumps(result), time.time(), item_id),
        )
        self._publish(event)
        return int(event["seq"])

    def _write_item_change(
        self,
        *,
        thread_id: str,
        turn_id: str,
        event_type: str,
        item_id: str,
        sql: str,
        params: tuple[object, ...],
    ) -> dict[str, object]:
        now = time.time()
        with self._lock:
            self._conn.execute("SELECT revision FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
            self._conn.execute("SELECT status FROM turns WHERE turn_id = ?", (turn_id,)).fetchone()

            self._conn.execute(sql, params)
            self._conn.execute("UPDATE turns SET updated_at = ? WHERE turn_id = ?", (now, turn_id))
            self._conn.execute(
                "UPDATE threads SET revision = revision + 1, updated_at = ? WHERE thread_id = ?",
                (now, thread_id),
            )
            cur = self._conn.execute(
                "INSERT INTO conversation_events (thread_id, event_type, item_id) VALUES (?, ?, ?)",
                (thread_id, event_type, item_id),
            )
            self._conn.commit()
            self.stats.version_bumps += 1
            return {
                "seq": cur.lastrowid,
                "thread_id": thread_id,
                "event_type": event_type,
                "item_id": item_id,
            }

    def _publish(self, event: dict[str, object]) -> None:
        for fn in list(self._subscribers):
            fn(event)

    # Three separate read endpoints that each observe their own point-in-time revision
    def read_thread(self, thread_id: str) -> dict[str, object]:
        with self._lock:
            self.stats.simulated_rpcs += 1
            row = self._conn.execute(
                "SELECT thread_id, revision, updated_at FROM threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            return dict(row)

    def list_turns(self, thread_id: str) -> dict[str, object]:
        with self._lock:
            self.stats.simulated_rpcs += 1
            thread_row = self._conn.execute(
                "SELECT revision FROM threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            turns = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT turn_id, status, updated_at FROM turns WHERE thread_id = ?",
                    (thread_id,),
                ).fetchall()
            ]
            return {"revision": int(thread_row["revision"]), "turns": turns}

    def read_items(self, thread_id: str) -> dict[str, object]:
        with self._lock:
            self.stats.simulated_rpcs += 1
            thread_row = self._conn.execute(
                "SELECT revision FROM threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            items = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT item_id, turn_id, tool_name, status, progress_text, result_json "
                    "FROM conversation_items WHERE thread_id = ?",
                    (thread_id,),
                ).fetchall()
            ]
            return {"revision": int(thread_row["revision"]), "items": items}
