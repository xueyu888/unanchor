# Unanchor 4-Stage Architecture Audit Report

- **Execution & Telemetry Audit**: `✅ PASSED (full command telemetry)`
- **Anonymous Comparison (Unblinded)**: Anonymous winner `Option A` → **`cleanslate`** (randomized map: `Option A = cleanslate`, `Option B = current`)
- **Best-Effort De-identification Scrubbing**: `0` replacement(s)

## 1. Executive Summary (After Repo Verification)

Both crashes were reproduced. Each manual scenario produced 21 SQLite reads, 26 writes, six simulated RPCs and zero UI updates. All four existing tests passed because they explicitly assert the historical behavior, including the crashes. The root cause is a shared conversation revision combined with separately locked snapshot reads and a fatal retry policy. Removing progress persistence alone leaves the durable-result failure intact. Adopt one file-backed SQLite store, independently committed tool outcomes, transient progress and direct browser delivery with consistent reconnect snapshots. Preserve invocation identity, transaction boundaries and both regression scenarios. The inspected repository contains only the demonstration, its tests and two documents. It provides no working browser, external tool executor, authorization layer or model-history builder. Restart durability and reconnect correctness therefore remain proposed acceptance criteria. No files were modified.

## 2. Per-Action Physical Cost Breakdown (With Explicit Provenance)

> Note: Actions occur at different frequencies in real workloads, so per-action costs are shown separately without naive summing. `Measured` reflects model-reported results from running local scripts/traces (not instrumented by Unanchor itself); `Inferred` reflects static code counts; `Estimated` reflects fresh-context estimates; `Unknown` marks indeterminate counts.

### Existing Repo Per-Action Bill (Stage 1 X-Ray)

| Atomic Action | Basis | DB Reads | DB Writes | Tables | Cross-Proc RPCs | Version Bumps | Mechanics |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Initialize one conversation and its first turn | `Measured` | 0 | 2 | 2 | 0 | 0 | Inserts two records. The conversation version starts at one. |
| Save one tool start | `Measured` | 2 | 4 | 4 | 0 | 1 | Reads the conversation version and turn status, inserts the tool, updates two parent records and appends an event. |
| Save one progress update | `Measured` | 2 | 4 | 4 | 0 | 1 | Reads two parent records, changes the progress text, updates both parents and appends an event. |
| Save one final tool result | `Measured` | 2 | 4 | 4 | 0 | 1 | Reads two parent records, saves the result and completed status, updates both parents and appends an event. |
| Dispatch one notification to one subscriber | `Inferred` | 0 | 0 | 0 | 0 | 0 | Invokes a local callback synchronously. Work performed inside the callback is counted separately. |
| Read one conversation header | `Measured` | 1 | 0 | 1 | 0 | 0 | Reads the conversation identifier, version and update time in one local call. |
| Read the turns for one conversation | `Measured` | 2 | 0 | 2 | 0 | 0 | Reads the conversation version and all associated turns under one lock. |
| Read the items for one conversation | `Measured` | 2 | 0 | 2 | 0 | 0 | Reads the conversation version and all associated items under one lock. |
| Compare one returned version with the expected version | `Inferred` | 0 | 0 | 0 | 0 | 0 | Compares two values in memory. A mismatch interrupts the retrieval attempt. |
| Handle one version mismatch | `Inferred` | 0 | 0 | 0 | 0 | 0 | Starts another attempt or raises a fatal exception. Subsequent reads are counted separately. |
| Write one mirrored conversation header | `Measured` | 0 | 1 | 1 | 0 | 0 | Stores the retrieved version and triggering event position in the second database. |
| Write one mirrored item | `Measured` | 0 | 1 | 1 | 0 | 0 | Serializes and replaces one item. This action repeats for every item in a successful retrieval. |
| Append one outgoing snapshot | `Measured` | 0 | 1 | 1 | 0 | 0 | Stores a serialized copy of the complete retrieved conversation in the second database. |
| Deliver one snapshot to the display destination | `Inferred` | 0 | 0 | 0 | 0 | 0 | Appends the snapshot to an in-memory list after the second database commits. |

### Fresh-Context Design Per-Action Bill (Stage 2)

| Atomic Action | Basis | DB Reads | DB Writes | Tables | Cross-Proc RPCs | Version Bumps | Mechanics |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Save one conversation message | `Estimated` | 0 | 1 | 1 | 0 | 0 | Insert one message into the embedded database using an assigned conversation position. |
| Record one tool invocation before execution | `Estimated` | 0 | 1 | 1 | 0 | 0 | Insert and commit one invocation row with its stable ID, original position, title, complete input and start time. Execution waits for the commit. |
| Dispatch one recorded tool invocation | `Unknown` | 0 | 0 | 0 | Unknown | 0 | Dispatch uses the invocation already held in memory. The tool's own external calls depend on its implementation. |
| Publish one temporary progress update to one connected browser | `Estimated` | 0 | 0 | 0 | 0 | 0 | Send one event over the existing browser stream. No database operation or internal service RPC is needed. |
| Advance one displayed running timer | `Estimated` | 0 | 0 | 0 | 0 | 0 | The browser calculates the elapsed time locally without contacting the service. |
| Save one tool's final result or error | `Estimated` | 0 | 1 | 1 | 0 | 0 | Commit one conditional update by invocation ID while the row is unfinished. Store the outcome and final elapsed duration together. No separate preliminary query is needed. |
| Publish one committed change to one connected browser | `Estimated` | 0 | 0 | 0 | 0 | 0 | Send the committed data already held in memory over the existing stream. |
| Stream one unfinished answer fragment to one connected browser | `Estimated` | 0 | 0 | 0 | 0 | 0 | Send the fragment directly over the existing connection. |
| Save one completed final answer | `Estimated` | 0 | 1 | 1 | 0 | 0 | Commit the complete answer as one conversation message. |
| Load one conversation snapshot for reconnect | `Estimated` | 1 | 0 | 1 | 0 | 0 | Run one ordered query against the conversation table. The number of returned rows and underlying disk operations depends on conversation size. |

### State Lifecycle Classification (Stage 2)

| State | Tier | Rationale |
| --- | --- | --- |
| Saved conversation messages and final answer | `durable_fact` | Users must recover saved messages and the final answer after reconnecting or restarting. |
| Tool invocation ID, conversation association and original order | `durable_fact` | Stable identity and ordering preserve each tool's position regardless of parallel completion order. |
| Complete invocation input and tool identity | `durable_fact` | The complete invocation must be committed before execution begins. |
| Invocation title | `durable_fact` | Preserving the original display title in the invocation row allows accurate restoration even if tool definitions change. |
| Tool start time and terminal elapsed duration | `durable_fact` | Saved timing facts allow running durations to be reconstructed and completed durations to remain fixed. |
| Individual tool result or error and terminal outcome | `durable_fact` | Each completed tool must retain its own outcome independently of sibling tools and subsequent failures. |
| Live progress text, percentages and intermediate updates | `ephemeral_best_effort` | Progress can disappear on reconnect and has no historical or model-context requirement. |
| Uncommitted answer fragments | `ephemeral_best_effort` | Streaming fragments provide immediate feedback. The completed answer becomes durable when saved. |
| Active execution handles, connected subscribers and pending stream buffers | `ephemeral_best_effort` | These exist only while the service is running. Automatic execution recovery is not required. |
| Displayed tool status | `derived_view` | A saved terminal outcome determines success or failure. An unfinished invocation with an active execution is running. An unfinished invocation left by a previous process is interrupted. |
| Displayed elapsed duration | `derived_view` | The browser calculates running time from the start time and displays the saved elapsed duration after completion. |
| Ordered tool rows and conversation display | `derived_view` | The browser projects saved records into rows keyed by invocation ID and sorted by their immutable positions. |
| Model history | `derived_view` | Project eligible saved messages, invocation inputs and terminal outcomes into model context while excluding temporary progress. |

## 3. Anonymous Verdicts → Repo Empirical Decisions (With Reversal Conditions)

| Mechanism | Blind Card (Stage 3) | Final Decision | Repo Evidence | Reconsider If |
| --- | --- | --- | --- | --- |
| `M1` | 🟢 KEEP | **`keep`** | `store.py:60-69` defines item_id as the primary key. `store.py:96-135` inserts starts and updates existing rows by ID. `runner.py:22-24` supplies explicit IDs. A read-only in-memory probe confirmed that duplicate starts raise IntegrityError, while repeated completion overwrites the saved result and late progress remains attached to a completed row. No immutable position is stored. Keep stable identity and add ordered positions and guarded terminal transitions to satisfy `BUSINESS_GOALS.md:9-11`. | The product removes individual tool rows, original call ordering and per-invocation restoration. |
| `M2` | 🔴 RED | **`delete`** | `store.py:148-152` executes two SELECT statements and discards both results before executing the mutation. Neither validates ownership, turn status or revision. A probe confirmed that completion of a nonexistent item still returns an event sequence. Remove both reads and enforce necessary conditions in the mutation itself. | An active-turn or ownership requirement needs additional information that cannot be enforced by a database constraint or conditional mutation. |
| `M3` | 🟢 KEEP | **`simplify`** | `store.py:36-43` shares one SQLite connection across threads. `store.py:125-173` commits each change before publication. Independent commits protect sibling outcomes as required by `BUSINESS_GOALS.md:11`. Keep transaction serialization for the shared connection, add rollback on failure and retain post-commit delivery. The parent timestamp updates and event insert have no independent business consumer in this repository. | The storage connection model changes, or a confirmed business operation requires several sibling outcomes to commit atomically. |
| `M4` | 🔴 RED | **`delete`** | `store.py:112-135` routes progress and final results through the same mutation helper. `store.py:153-163` increments the shared revision for both. `runner.py:37-51` deterministically invalidates all three attempts in either mode. Both reproduced with the final mismatch of revision 6 versus 7. `test_demo.py:22-23` asserts the revision value, while `PROTOCOL.md:1-11` identifies this as a historical implementation contract. No business requirement consumes it. | A confirmed consumer requires a conversation-wide ordered revision for synchronization and cannot recover from an authoritative snapshot plus individual changes. |
| `M5` | 🟡 YELLOW | **`delete`** | `store.py:70-75,158-173` appends an event and publishes its identifiers. `projection_sync.py:59-67,107-110` uses the sequence only to record consumed_seq while reloading the entire conversation. `test_demo.py:45-77` observes event sequences to demonstrate missed delivery. No code reads the event log for replay or resumes from consumed_seq. `BUSINESS_GOALS.md:12-13` permits transient progress loss and requires restoration of saved facts. Delete the durable event mechanism while retaining direct change delivery. | An independent consumer must resume from a durable offset and process every change after downtime, including intermediate transitions unavailable from saved rows. |
| `M6` | 🔴 RED | **`delete`** | `store.py:175-216` implements three independently locked local reads, with five SELECT statements on a complete attempt. `projection_sync.py:29-31,75-99` calls the store directly. The RPC counter measures local calls. `runner.py:37-49` exploits the gap between calls. Replace the split retrieval protocol with one consistent, ordered snapshot operation for initial load and recovery. | Separate data owners require independently authorized or paginated reads and provide a shared snapshot contract. |
| `M7` | 🟡 YELLOW | **`simplify`** | `projection_sync.py:75-99` rejects mixed revisions before exposing a snapshot. This protects consistency under the existing split reads. `store.py:175-216` shows all data already resides in one database. Preserve consistency through a single SQLite read transaction or one ordered query. Remove revision comparisons together with the split reads. | Required snapshot sections move to independently versioned stores that cannot participate in one consistent read. |
| `M8` | 🔴 RED | **`delete`** | `projection_sync.py:59-73` allows three total attempts and raises FatalProjectionCrash on the third mismatch. `store.py:162-173` commits before invoking callbacks, so the exception reaches a caller whose mutation has already succeeded. `test_demo.py:71-77` confirms that the exception escapes and skips a downstream notification. Both runner modes reproduced the failure. The demo simulates a fatal exit through an exception rather than terminating a real service process. | A mandatory independent consumer has a specified failure budget and its termination cannot affect committed writes, execution or other subscribers. |
| `M9` | 🔴 RED | **`delete`** | `projection_sync.py:37-57,101-120` creates three projection tables and writes a header, every item and an entire outgoing snapshot. `projection_sync.py:65-68` immediately appends the original snapshot to pushed_to_ui. No caller reads the mirror or drains the outbox. The second database adds N+2 writes per successful N-item retrieval without supplying demonstrated recovery. | An independently available read store or guaranteed outbound delivery becomes necessary and has defined consumers, recovery procedures and retention requirements. |
| `M10` | 🔴 RED | **`simplify`** | `store.py:80-81,171-173` invokes subscribers synchronously in registration order without isolating exceptions. Publication occurs outside the database lock, so a slow subscriber delays the originating caller and subsequent subscribers but does not hold the storage lock. `test_demo.py:63-77` confirms nested delivery and downstream sequences [1, 2, 4, 5, 6]. Preserve post-commit visibility through independent, bounded connection delivery with explicit recovery on overflow or failure. | Subscribers acquire an explicit ordered, fail-fast business contract requiring earlier processing to complete before later consumers may proceed. |
| `M11` | 🟢 KEEP | **`keep`** | `runner.py:18-52` independently injects progress and durable completions. `test_demo.py:25-77` covers manual and automatic subscription paths. Both scenarios reproduced, including the progress-free failure. Preserve these interleavings as regression scenarios and replace crash, revision and exact SQL-count expectations with successful delivery and persisted-state assertions. The current hooks simulate deterministic interleaving rather than genuine concurrent execution. | Parallel execution and all overlapping writes during reads are explicitly prohibited by the product contract. |
| `M12` | 🔴 RED | **`simplify`** | `store.py:36-43` and `projection_sync.py:23-35` default to in-memory databases. `runner.py:18-24` and `test_demo.py:13-20` use those defaults. `store.py:60-69,96-108,201-216` lacks complete invocation input, immutable order, dedicated error data and frozen duration. Retrieval has no ORDER BY and omits updated_at. These gaps conflict with `BUSINESS_GOALS.md:4-13`. Keep SQLite and optional in-memory test fixtures, replace the application default with a durable database and complete the authoritative schema. | The application explicitly becomes a disposable demonstration without restart recovery, complete invocation history, ordered display or duration requirements. |

## 4. Minimal Action Plan & Deletion List

### Actionable Steps
1. Make `BUSINESS_GOALS.md:4-13` the acceptance baseline. Update `PROTOCOL.md:1-12` to describe the replacement and retire historical tests that require crashes or implementation-specific counters.
2. Use one file-backed SQLite database owned by ConversationStore. Store ordered messages and tool invocations with stable IDs and immutable conversation positions. Record tool title, complete input, lifecycle state, execution start time, terminal result or error and frozen elapsed duration. Retain thread and turn relationships where needed for ownership and history.
3. Assign IDs and positions in original call order before parallel dispatch. Commit complete invocation inputs before execution. Distinguish a prepared invocation from a running one. Dispatch only after the corresponding durable transition succeeds. Keep database transactions short and run tools outside the storage lock.
4. Commit each outcome independently with a conditional update matching the invocation, conversation, turn and eligible state. Check the affected row count, reject conflicting terminal writes and roll back failed transactions. Treat identical repeated completion as harmless. Publish the committed row only after success.
5. Send temporary progress directly to connected clients by invocation ID. Keep it outside SQLite and model history. Update browser rows in place, derive running elapsed time from the saved start time and freeze the committed duration on completion. Ignore late progress and stale nonterminal updates.
6. Replace ProjectionSyncService with direct delivery from the service. Register the authorized connection before loading one consistent ordered snapshot. Buffer changes during loading and merge them by ID and lifecycle state so a stale snapshot cannot replace a completion. Isolate connection writes, coalesce disposable progress and force reconnection with a fresh snapshot if committed changes cannot be delivered.
7. On restart, restore committed messages and outcomes from SQLite. Distinguish prepared calls from previously running calls whose external outcome is unknown. Mark abandoned running calls as interrupted and avoid automatic re-execution of ambiguous side effects. Build model history exclusively from eligible durable facts.
8. Migrate existing data only after identifying actual file-backed installations and consumers. Preserve available IDs, relationships, names, results and timestamps. Represent historically unavailable inputs, errors, ordering and durations as unknown. Verify migration and recovery before retiring obsolete persisted structures.

### Explicit Deletion List
- Remove the discarded revision and turn-status reads in `store.py:149-150`.
- Remove persistent progress writes, per-change parent timestamp updates without consumers, conversation revision increments and the version-bump counter in `store.py:112-123,153-163`.
- Remove the conversation_events append, sequence-return contract and identifier-only refetch notifications in `store.py:70-75,158-169` after migrating local callers.
- Remove the split snapshot endpoints and simulated RPC counting in `store.py:175-216` when their consistent replacement is available.
- Remove ProjectionSyncService, VersionChangedError, FatalProjectionCrash, retry hooks, mirror writes and projection outbox machinery in `projection_sync.py:12-120`.
- Remove synchronous fail-fast subscriber dispatch in `store.py:171-173` after isolated delivery is in place.
- Remove historical crash expectations, exact statement-count assertions and revision assertions from `test_demo.py:22-39,71-77`, retaining the scenarios and replacing their assertions with business outcomes.
- Remove in-memory storage as the application default. Keep explicitly selected in-memory fixtures for isolated tests. Do not physically discard existing database records as part of code removal.

### Deferred / Retained for Follow-Up
- Actual database durability remains unverified. The inspected demo uses in-memory storage. Validate file-backed commit settings, abrupt process termination and reopening against a real database before claiming restart safety.
- No external executor is present. A crash after an external side effect but before its result commit leaves an unknown outcome. Define tool-specific reconciliation or idempotency before enabling automatic retry. Exactly-once external execution is unproven.
- No browser transport or reconnect implementation exists in the inspected directory. Verify live subscription registration, snapshot merging, bounded delivery and recovery with a real client.
- No authorization or revocation implementation is present. Establish conversation access checks for reads and subscriptions, separately define tool-input visibility, and stop delivery and discard pending data when access is revoked. Durable storage of full inputs does not imply permission to display them.
- No historical database files, external API clients, migration definitions or model-history builders were found within the permitted directory. Confirm their contracts before destructive schema cleanup. Missing historical inputs, original ordering and elapsed durations cannot be reconstructed reliably from updated_at alone.
- Replay infrastructure, a separate projection database and conversation-wide sequencing remain unnecessary unless an independently verified consumer requires them.

## 5. Proposed Regression Assertions (Business-Traced)

| ID | Proposed Behavioral Assertion | Business Basis (Re-evaluate if Goal Changes) |
| --- | --- | --- |
| `R1` | Run three parallel calls in original order A, B, C with interleaved progress, then repeat with zero progress and interleaved final results. Both runs complete without projection exceptions. Each invocation has one row in A, B, C order, all committed outcomes remain available, and healthy clients converge on those outcomes. | `BUSINESS_GOALS.md:8-11` requires continuous visibility, stable row identity, original ordering and independently saved outcomes. `runner.py:26-51` demonstrates both failure triggers. |
| `R2` | Use a file-backed database and terminate the service before dispatch, during execution, after one sibling commits and after commit but before notification. Reopen the database and verify that execution never precedes durable full input, committed results and errors survive, and interrupted executions are distinguishable from live calls without unsafe automatic replay. | `BUSINESS_GOALS.md:4-5,11,13` requires restart durability, pre-execution input persistence and independent restoration of outcomes. |
| `R3` | Deliver a completion while a reconnect snapshot containing the older running row is loading. Apply the snapshot, duplicate completion and late progress in different orders. The browser retains one terminal row with the original result and unchanged frozen duration. Duplicate starts, conflicting terminal writes and updates to missing or unrelated invocations cannot create or overwrite saved outcomes. | `BUSINESS_GOALS.md:9-11,13` requires in-place updates, frozen duration and accurate restoration of durable tool facts. |
| `R4` | Send a burst of progress messages and verify live status updates without SQLite writes for progress. Rebuild model history and reload the page. Durable messages, complete invocation inputs and terminal results or errors remain available, and progress text is absent from model history. | `BUSINESS_GOALS.md:8,11-13` separates temporary feedback from durable conversation facts and model history. |
| `R5` | Block one subscriber, make another throw and allow a third to remain healthy. Independent result commits succeed without waiting for client I/O. The healthy client receives committed outcomes. A failed or overflowing connection explicitly resynchronizes from saved rows instead of silently losing a result. | `BUSINESS_GOALS.md:8,11,13` requires visible activity, independent persistence and accurate recovery. `test_demo.py:41-77` demonstrates the existing subscriber failure. |
| `R6` | Open a historical database fixture with existing IDs, results and timestamps but missing modern fields. Migration preserves all known facts without inventing original inputs, order or durations. New invocations retain their complete metadata across restart and reconnect. | `BUSINESS_GOALS.md:11,13` requires accurate durable restoration. `store.py:60-69` documents the historical fields available for compatibility. |

## 6. Execution & Command Telemetry Audit

- ✅ [xray] complete command telemetry observed (3 command(s), 0 matched external memory markers)
- ✅ [cleanslate] CWD isolated in empty temp directory outside target repo
- ✅ [cleanslate] complete command telemetry observed: 0 shell commands executed
- ✅ [blind_court] CWD isolated in empty temp directory outside target repo
- ✅ [blind_court] complete command telemetry observed: 0 shell commands executed
- ✅ [verify] complete command telemetry observed (3 command(s), 0 matched external memory markers)

| Stage | Runner | Model | Duration (s) | Command Observation | Observed Commands |
| --- | --- | --- | ---: | --- | ---: |
| `xray` | `codex` | `gpt-6.3-astra` | 73.36 | `observed` | 3 |
| `cleanslate` | `codex` | `gpt-6.3-astra` | 39.07 | `observed` | 0 |
| `blind_court` | `codex` | `gpt-6.3-astra` | 32.56 | `observed` | 0 |
| `verify` | `codex` | `gpt-6.3-astra` | 84.28 | `observed` | 3 |
