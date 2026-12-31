# Technical Sync Protocol (Historical Implementation Contract)

> Note: This document reflects the historical implementation architecture currently maintained in code and tests.

1. `ConversationStore` persists every tool start, tool progress update (`record_tool_progress`), and tool result in `conversation_items`, incrementing `threads.revision` and appending a row to `conversation_events` on every update.
2. On commit, `ConversationStore` emits an ID-only notification `{ thread_id, event_seq, event_type }` to `ProjectionSyncService`.
3. Upon receiving a notification, `ProjectionSyncService` performs three sequential read RPCs against `ConversationStore`:
   - `read_thread(thread_id)` -> records `expected_revision`
   - `list_turns(thread_id)` -> asserts `revision == expected_revision`
   - `read_items(thread_id)` -> asserts `revision == expected_revision`
4. If `revision` changes between any of the three reads, `ProjectionSyncService` raises `VersionChangedError` and retries up to 3 times (`attempt >= 2` -> `FatalProjectionCrash`, terminating the projection service).
5. On success, `ProjectionSyncService` mirrors the data into its own SQLite projection tables (`projection_threads`, `projection_items`, `projection_outbox`) before pushing to connected browser clients.
