"""Unit tests showing single-tool passes while manual AND auto-subscribed parallel runs crash."""

from __future__ import annotations

import unittest

from projection_sync import FatalProjectionCrash, ProjectionSyncService
from runner import reproduce_parallel_tool_crash
from store import ConversationStore


class TestProgressStormDemo(unittest.TestCase):
    def test_single_tool_progress_persists_and_syncs(self) -> None:
        core = ConversationStore()
        sync = ProjectionSyncService(core)
        core.subscribe(sync.on_event)
        core.create_thread_and_turn("t1", "turn-1")
        core.record_tool_started("t1", "turn-1", "c1", "search")
        core.record_tool_progress("t1", "turn-1", "c1", "step 1")
        core.commit_tool_result("t1", "turn-1", "c1", {"hits": 3})

        self.assertEqual(len(sync.pushed_to_ui), 3)
        self.assertEqual(core.read_thread("t1")["revision"], 4)

    def test_parallel_tools_crash_with_interleaved_progress(self) -> None:
        crash, stats, ui_count = reproduce_parallel_tool_crash(mode="progress")
        self.assertIsInstance(crash, FatalProjectionCrash)
        self.assertIn("VersionChangedError", str(crash))
        self.assertEqual(ui_count, 0)
        self.assertEqual(stats.reads, 21)
        self.assertEqual(stats.writes, 26)

    def test_parallel_tools_still_crash_with_durable_final_results(self) -> None:
        crash, stats, ui_count = reproduce_parallel_tool_crash(mode="final_results")
        self.assertIsInstance(crash, FatalProjectionCrash)
        self.assertIn("VersionChangedError", str(crash))
        self.assertEqual(ui_count, 0)
        self.assertEqual(stats.reads, 21)
        self.assertEqual(stats.writes, 26)

    def test_auto_subscribed_parallel_tools_crash_and_drop_downstream_listener(self) -> None:
        """With automatic subscription, earlier/sibling events deliver partial UI updates before FatalProjectionCrash escapes and skips later subscribers."""
        for mode in ("progress", "final_results"):
            with self.subTest(mode=mode):
                core = ConversationStore()
                downstream_seqs: list[int] = []
                inject_armed = False

                def inject_sibling_write(attempt: int) -> None:
                    nonlocal inject_armed
                    if not inject_armed or attempt >= 3:
                        return
                    target = f"call-{attempt + 1}"
                    inject_armed = False
                    try:
                        if mode == "progress":
                            core.record_tool_progress("t1", "turn-1", target, f"working {attempt + 1}")
                        else:
                            core.commit_tool_result("t1", "turn-1", target, {"ok": True, "n": attempt + 1})
                    finally:
                        inject_armed = True

                sync = ProjectionSyncService(core, between_rpc_hook=inject_sibling_write)
                core.subscribe(sync.on_event)
                core.subscribe(lambda ev: downstream_seqs.append(int(ev["seq"])))

                core.create_thread_and_turn("t1", "turn-1")
                core.record_tool_started("t1", "turn-1", "call-1", "search_docs")
                core.record_tool_started("t1", "turn-1", "call-2", "query_metrics")

                inject_armed = True
                with self.assertRaises(FatalProjectionCrash):
                    core.record_tool_started("t1", "turn-1", "call-3", "summarize")

                # Partial UI updates arrived (2 initial starts + 3 sibling updates = 5), while seq 3 skipped the downstream subscriber.
                self.assertEqual(len(sync.pushed_to_ui), 5)
                self.assertEqual(downstream_seqs, [1, 2, 4, 5, 6])


if __name__ == "__main__":
    unittest.main()
