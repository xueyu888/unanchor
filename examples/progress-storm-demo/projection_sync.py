"""Synthetic ProjectionSyncService that refetches 3 times and crashes on VersionChangedError."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Callable

from store import ConversationStore


class VersionChangedError(RuntimeError):
    """Raised when global thread.revision mutates across the 3 sequential refetch RPCs."""


class FatalProjectionCrash(RuntimeError):
    """Simulates session/projection process terminating with exit code 1 after 3 retries."""


class ProjectionSyncService:
    """Maintains a second mirror SQLite database by refetching ConversationStore on every event."""

    def __init__(
        self,
        core: ConversationStore,
        *,
        db_path: str = ":memory:",
        between_rpc_hook: Callable[[int], None] | None = None,
    ) -> None:
        self._core = core
        self._between_rpc_hook = between_rpc_hook
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._init_schema()
        self.pushed_to_ui: list[dict[str, object]] = []

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projection_threads (
                thread_id TEXT PRIMARY KEY,
                revision INTEGER NOT NULL,
                consumed_seq INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projection_items (
                item_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projection_outbox (
                outbox_id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def on_event(self, event: dict[str, object]) -> None:
        thread_id = str(event["thread_id"])
        seq = int(event["seq"])

        for attempt in range(3):
            try:
                snapshot = self._fetch_consistent_snapshot(thread_id, attempt)
                self._persist_mirror_and_outbox(thread_id, seq, snapshot)
                self.pushed_to_ui.append(snapshot)
                return
            except VersionChangedError as exc:
                if attempt >= 2:
                    raise FatalProjectionCrash(
                        f"ProjectionSyncService exited (code=1): VersionChangedError persisted after 3 attempts ({exc})"
                    ) from exc

    def _fetch_consistent_snapshot(self, thread_id: str, attempt: int) -> dict[str, object]:
        header = self._core.read_thread(thread_id)
        expected_rev = int(header["revision"])

        if self._between_rpc_hook is not None:
            self._between_rpc_hook(attempt)

        turns_page = self._core.list_turns(thread_id)
        if int(turns_page["revision"]) != expected_rev:
            raise VersionChangedError(
                f"turns revision {turns_page['revision']} != header revision {expected_rev}"
            )

        items_page = self._core.read_items(thread_id)
        if int(items_page["revision"]) != expected_rev:
            raise VersionChangedError(
                f"items revision {items_page['revision']} != header revision {expected_rev}"
            )

        return {
            "thread_id": thread_id,
            "revision": expected_rev,
            "turns": turns_page["turns"],
            "items": items_page["items"],
        }

    def _persist_mirror_and_outbox(
        self,
        thread_id: str,
        seq: int,
        snapshot: dict[str, object],
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO projection_threads (thread_id, revision, consumed_seq) VALUES (?, ?, ?)",
            (thread_id, snapshot["revision"], seq),
        )
        for item in snapshot["items"]:  # type: ignore[union-attr]
            self._conn.execute(
                "INSERT OR REPLACE INTO projection_items (item_id, thread_id, payload_json) VALUES (?, ?, ?)",
                (item["item_id"], thread_id, json.dumps(item)),
            )
        self._conn.execute(
            "INSERT INTO projection_outbox (thread_id, payload_json) VALUES (?, ?)",
            (thread_id, json.dumps(snapshot)),
        )
        self._conn.commit()
        self._core.stats.writes += 2 + len(snapshot["items"])  # type: ignore[arg-type]
        self._core.stats.reads += 2
        _ = time.monotonic()
