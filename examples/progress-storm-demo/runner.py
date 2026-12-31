"""Deterministic reproduction of the 3-parallel-tool VersionChangedError crash."""

from __future__ import annotations

import sys

from projection_sync import FatalProjectionCrash, ProjectionSyncService
from store import ConversationStore, SqlStats


def reproduce_parallel_tool_crash() -> tuple[FatalProjectionCrash, SqlStats]:
    stats = SqlStats()
    core = ConversationStore(stats=stats)
    core.create_thread_and_turn("thread-1", "turn-1")

    core.record_tool_started("thread-1", "turn-1", "call-1", "search_docs")
    core.record_tool_started("thread-1", "turn-1", "call-2", "analyze_table")
    core.record_tool_started("thread-1", "turn-1", "call-3", "summarize_notes")

    interleaved_updates = [
        ("call-1", "Searching doc 1/10..."),
        ("call-2", "Parsing row 200/500..."),
        ("call-3", "Drafting outline..."),
    ]

    def inject_concurrent_progress(attempt: int) -> None:
        item_id, msg = interleaved_updates[attempt]
        core.record_tool_progress("thread-1", "turn-1", item_id, msg)

    sync = ProjectionSyncService(core, between_rpc_hook=inject_concurrent_progress)
    try:
        sync.on_event({"seq": 4, "thread_id": "thread-1", "event_type": "item.updated", "item_id": "call-1"})
    except FatalProjectionCrash as crash:
        return crash, stats
    raise AssertionError("Expected FatalProjectionCrash was not raised!")


if __name__ == "__main__":
    crash, stats = reproduce_parallel_tool_crash()
    print(f"CRASH REPRODUCED: {crash}")
    print(
        f"PHYSICAL STATS: reads={stats.reads}, writes={stats.writes}, "
        f"rpcs={stats.rpcs}, version_bumps={stats.version_bumps}"
    )
    sys.exit(0)
