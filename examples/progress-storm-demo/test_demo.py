"""Unit tests showing single-tool passes while parallel tools trigger FatalProjectionCrash."""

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

    def test_parallel_tools_reproduce_fatal_crash(self) -> None:
        crash, stats = reproduce_parallel_tool_crash()
        self.assertIsInstance(crash, FatalProjectionCrash)
        self.assertIn("VersionChangedError", str(crash))
        self.assertGreater(stats.writes, 20)


if __name__ == "__main__":
    unittest.main()
