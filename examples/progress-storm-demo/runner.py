"""Deterministic reproduction of BOTH progress-interleaved and durable-result-interleaved crashes."""

from __future__ import annotations

import sys

from projection_sync import FatalProjectionCrash, ProjectionSyncService
from store import ConversationStore, SqlStats


def reproduce_parallel_tool_crash(*, mode: str = "progress") -> tuple[FatalProjectionCrash, SqlStats, int]:
    """Reproduces FatalProjectionCrash with either ephemeral progress OR durable tool results.

    - mode="progress": 3 interleaved progress updates trigger 3 consecutive VersionChangedErrors.
    - mode="final_results": even with ZERO progress updates, 3 durable tool result commits
      STILL crash ProjectionSyncService with 0 UI updates delivered—proving the dual root cause!
    """
    stats = SqlStats()
    core = ConversationStore(stats=stats)
    core.create_thread_and_turn("thread-1", "turn-1")

    core.record_tool_started("thread-1", "turn-1", "call-1", "search_docs")
    core.record_tool_started("thread-1", "turn-1", "call-2", "analyze_table")
    core.record_tool_started("thread-1", "turn-1", "call-3", "summarize_notes")

    interleaved_progress = [
        ("call-1", "Searching doc 1/10..."),
        ("call-2", "Parsing row 200/500..."),
        ("call-3", "Drafting outline..."),
    ]
    interleaved_results = [
        ("call-1", {"hits": 12}),
        ("call-2", {"rows": 500}),
        ("call-3", {"summary": "done"}),
    ]

    def inject_concurrent_write(attempt: int) -> None:
        if mode == "progress":
            item_id, msg = interleaved_progress[attempt]
            core.record_tool_progress("thread-1", "turn-1", item_id, msg)
        elif mode == "final_results":
            item_id, payload = interleaved_results[attempt]
            core.commit_tool_result("thread-1", "turn-1", item_id, payload)
        else:
            raise ValueError(f"Unknown mode: {mode!r}")

    sync = ProjectionSyncService(core, between_rpc_hook=inject_concurrent_write)
    try:
        sync.on_event({"seq": 3, "thread_id": "thread-1", "event_type": "item.started", "item_id": "call-3"})
    except FatalProjectionCrash as crash:
        return crash, stats, len(sync.pushed_to_ui)
    raise AssertionError("Expected FatalProjectionCrash was not raised!")


if __name__ == "__main__":
    for label, mode in (
        ("SCENARIO 1 (interleaved ephemeral progress)", "progress"),
        ("SCENARIO 2 (interleaved DURABLE final results, 0 progress updates)", "final_results"),
    ):
        crash, stats, ui_count = reproduce_parallel_tool_crash(mode=mode)
        print(f"=== {label} ===")
        print(f"CRASH REPRODUCED: {crash}")
        print(
            f"MEASURED SQLITE STATS: reads={stats.reads}, writes={stats.writes}, "
            f"simulated_rpcs={stats.simulated_rpcs}, version_bumps={stats.version_bumps}, ui_updates={ui_count}"
        )
    sys.exit(0)
