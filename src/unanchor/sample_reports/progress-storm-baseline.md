# Architecture review — Progress Storm

**Recommendation: keep one authoritative SQLite store, deliver committed business changes directly to the UI, and keep live progress entirely in memory. Retire `ProjectionSyncService` and its synchronization protocol.**

The crash has two independent architectural causes. Removing progress persistence fixes only one of them.

| Root cause | Consequence | Resolution |
|---|---|---|
| Transient progress is treated as a durable conversation mutation. | Every progress message competes with genuine business writes and triggers expensive synchronization. | Separate live progress from durable conversation state. |
| Every committed change triggers a full conversation reconstruction across independently consistent reads. | Even legitimate, independently committed tool results invalidate concurrent reconstruction attempts. | Deliver the committed change directly. Read a coherent snapshot only when loading or recovering. |

The deployment premise makes this simplification possible. There is one service instance, one machine and one local database. Durable results must survive restarts. Historical progress replay and independent projection recovery have no stated requirement.

Evidence: `BUSINESS_GOALS.md:3-13`. The existing synchronization protocol explicitly describes itself as historical architecture in `PROTOCOL.md:1-5`.

---

## 1. Reproduction and actual failure mechanism

I ran both deterministic reproductions, all four existing tests, and an additional in-memory measurement of successful subscribed updates. No files were modified.

### Measured results

| Scenario | SQL reads | SQL writes | Simulated RPCs | Revision increments | UI updates |
|---|---:|---:|---:|---:|---:|
| Three interleaved progress updates | 21 | 26 | 6 | 6 | 0 |
| Three interleaved final results, zero progress | 21 | 26 | 6 | 6 | 0 |
| One successful progress update with three existing calls | 7 | 9 | 3 | 1 | 1 |
| One successful final result with three existing calls | 7 | 9 | 3 | 1 | 1 |

Both crash reproductions end with:

```text
FatalProjectionCrash:
VersionChangedError persisted after 3 attempts
(turns revision 7 != header revision 6)
```

All four existing tests pass because they assert the current behavior, including the crashes.

Evidence: `runner.py:11-67`, `test_demo.py:12-77`.

### 1.1 The actual state transition

The initial thread has revision 1. Three tool starts advance it to revision 4.

The projection service then handles the third start notification.

| Attempt | Header revision | Interleaved committed change | Turns revision | Outcome |
|---|---:|---|---:|---|
| 1 | 4 | Tool 1 progress or result | 5 | Retry |
| 2 | 5 | Tool 2 progress or result | 6 | Retry |
| 3 | 6 | Tool 3 progress or result | 7 | Fatal crash |

This is deterministic in `runner.py:37-51`.

The underlying store serializes individual operations with a lock. However, each projection read acquires and releases that lock separately.

```text
Projection                         ConversationStore
    │
    ├── read_thread() ───────────► revision 4
    │
    │                              commit tool result → revision 5
    │
    ├── list_turns() ────────────► revision 5
    │
    └── VersionChangedError
```

Evidence: `store.py:147-169`, `store.py:175-216`, `projection_sync.py:75-99`.

Every individual read can be correct. Their combination has no common snapshot boundary.

**The design requires writers to remain quiet long enough for the reader to reconstruct the conversation. Parallel tool execution provides no such guarantee.**

Three tools are sufficient for this reproduction because the retry budget is three attempts. A single sufficiently active writer could also exhaust that budget.

### 1.2 Durable results expose the deeper defect

Suppose all progress persistence is removed.

The following legitimate sequence remains:

```text
Tool A finishes → commit A
Tool B finishes → commit B
Tool C finishes → commit C
```

Each result must be saved independently under `BUSINESS_GOALS.md:11`.

Each commit currently changes the shared thread revision through `store.py:125-163`. Consequently, every commit can still invalidate another projection attempt.

The final-results reproduction demonstrates this without a single progress update.

**Reducing write frequency mitigates contention. It cannot establish correctness.**

### 1.3 A projection failure also corrupts the caller's understanding of success

There is another problem beyond the retry mechanism.

The current execution order is:

1. Commit the business transaction.
2. Invoke subscribers synchronously.
3. Return the event sequence to the caller.

Evidence: `store.py:96-135`, `store.py:148-173`.

If the projection subscriber throws, the database transaction has already succeeded, but the caller receives an exception.

In the automatically subscribed reproduction, the following results are observed:

- Five UI snapshots are delivered.
- The downstream subscriber receives sequences `[1, 2, 4, 5, 6]`.
- Sequence 3 is skipped.
- The third tool start is already committed when the exception escapes.

Evidence: `test_demo.py:41-77`.

This creates three separate problems:

- A committed operation can appear unsuccessful.
- A failing display subscriber prevents unrelated listeners from receiving the change.
- Retrying the original operation can encounter a duplicate start or overwrite an existing result.

The manual reproduction's zero UI updates and the automatic reproduction's five updates are both correct for their respective wiring. They must remain distinct when evaluating the failure.

---

## 2. Business state and lifecycle classification

The business lifecycle is straightforward.

1. A conversation contains durable messages and turns.
2. A tool call receives a stable identity and original display position.
3. Its full invocation is committed before execution begins.
4. During execution, progress changes only what the user currently sees.
5. Each tool independently commits its own success or failure.
6. Completion freezes its duration and invalidates transient progress.
7. The UI combines durable facts with currently available live information.
8. Refresh or restart reconstructs the conversation from durable facts.

The existing implementation mixes these lifecycles behind one mutation method and one global revision.

### 2.1 Durable business facts

These facts must remain recoverable independently of the current process and browser connection.

| State | Required treatment | Evidence and reason | Reconsider when |
|---|---|---|---|
| Thread and turn identities, relationships | Persist | Recovery requires reconstructing conversation membership. `store.py:49-64`, `BUSINESS_GOALS.md:13` | Conversations become explicitly disposable sessions. |
| Durable messages and final assistant answers | Persist | Explicit recovery requirement. The demo does not currently implement message storage. `BUSINESS_GOALS.md:8-13`, `store.py:49-75` | The product explicitly stops retaining conversation history. |
| Tool call identity | Persist as a stable unique key | One row must survive start, progress, completion and reconnect. `BUSINESS_GOALS.md:9`, `store.py:60-69` | Identity requirements change, for example to distinguish multiple execution attempts of one logical call. |
| Original tool order | Persist an explicit ordinal or equivalent authoritative ordering | Parallel completion must preserve original order. Current reads have no `ORDER BY`. `BUSINESS_GOALS.md:9`, `store.py:208-215` | The product explicitly adopts completion order or another ordering rule. |
| Tool name and title source | Persist the tool identity and any historical title that cannot be reconstructed | Required for accurate display after reload. `BUSINESS_GOALS.md:10`, `store.py:64-68` | Titles are guaranteed to be deterministically reconstructible from durable identity. |
| Full invocation input | Commit before execution | Explicit business requirement currently missing from the schema and start API. `BUSINESS_GOALS.md:11`, `store.py:96-108` | The business explicitly relaxes pre-execution input retention. |
| Start time | Persist once | Required to reconstruct elapsed time after refresh. The current mutable `updated_at` cannot represent this. `BUSINESS_GOALS.md:10`, `store.py:60-69` | Elapsed duration is removed or supplied by another authoritative source. |
| Final result or error and terminal outcome | Commit independently per call | Explicit requirement. Current implementation only writes `completed` and `result_json`. `BUSINESS_GOALS.md:11`, `store.py:125-135` | The business changes to atomic all-or-nothing execution of sibling tools. |
| Completion time or frozen duration | Persist an authoritative timing fact | Finished duration must stay fixed after reload. `BUSINESS_GOALS.md:10`, `store.py:125-135` | Historical duration display is removed. |

A stable call identity also provides the natural boundary for duplicate delivery protection.

The business document does **not** establish a requirement for a complete historical audit log, immutable event sourcing, or exactly-once execution of external tool side effects. Those would require additional design decisions.

### 2.2 Ephemeral transient state

| State | Proposed lifetime | Evidence and reason | Reconsider when |
|---|---|---|---|
| Progress text and intermediate percentages | Current execution only, optionally retain the latest value in memory | Explicitly disposable and excluded from model history. `BUSINESS_GOALS.md:12-13` | Historical progress replay, compliance records or restart-resumable checkpoints become required. |
| Live execution handles and callbacks | Current process and execution | Single-instance premise. The demo represents callbacks through subscribers. `BUSINESS_GOALS.md:3-5`, `store.py:39-41` | Execution moves to independent workers or must resume automatically after restart. |
| Browser connections and subscriptions | Connection lifetime | Reconnect can reload authoritative state. `BUSINESS_GOALS.md:13`, `store.py:80-81` | Disconnected consumers require guaranteed delivery of every intermediate change. |
| Pending UI delivery and optional progress coalescing | Connection or process lifetime | Display-only delivery can be reconstructed. `projection_sync.py:35-35`, `projection_sync.py:65-68` | The business requires durable delivery receipts or offline replay. |
| Transport ordering metadata, if needed | Connection or active call lifetime | Prevent stale live updates without creating durable conversation mutations. `store.py:171-173` | Multiple independent producers require durable resume positions or cross-process ordering. |
| Retry counters, expected revisions, injected hooks | Remove from production architecture | They exist to repair the historical multi-read protocol. `projection_sync.py:63-92` | An independently changing remote source must be read through separate versioned endpoints. |
| SQL counters | Test and diagnostic lifetime | Instrumentation only. `store.py:13-30` | Operational monitoring needs historical metrics, which should remain outside conversation facts. |

Progress may disappear on reconnect. Maintaining even a latest-progress cache is optional under the current requirements.

### 2.3 Derived views and redundant technical state

| State | Proposed treatment | Evidence and reason | Reconsider when |
|---|---|---|---|
| Displayed tool row | Derive from durable call facts plus optional live progress | One logical row per call. `BUSINESS_GOALS.md:8-10` | An independent display system gains its own authoritative business data. |
| Running, completed or failed presentation | Derive from durable lifecycle and live execution information | Existing status is stored alongside result data. `store.py:65-68`, `store.py:131-132` | Additional authoritative lifecycle states such as cancellation, suspension or approval are introduced. |
| Elapsed duration | Calculate from durable timing facts | Frozen completion behavior. `BUSINESS_GOALS.md:10` | Billing or audit requires an independently measured execution duration. |
| Model-visible tool history | Derive exclusively from durable invocation and outcome | Progress is explicitly excluded. `BUSINESS_GOALS.md:11-12` | The model is explicitly required to consume selected intermediate observations. |
| Whole-conversation snapshot | Construct on initial load, refresh or recovery | Recovery requires the view, without requiring another stored copy. `BUSINESS_GOALS.md:13` | Measured read costs justify an independently maintained read model. |
| Projection tables | Remove | Duplicate conversation data without independent business ownership. `projection_sync.py:37-57` | Separate query workloads, deployment boundaries or availability requirements justify physical replication. |
| Projection outbox and consumed sequence | Remove | No replay consumer, acknowledgement or recovery implementation exists in the demo. `projection_sync.py:40-54`, `projection_sync.py:101-120` | Guaranteed asynchronous delivery to independent consumers becomes a requirement. |
| Thread revision and event sequence | Remove from this synchronization path | The demonstrated consumers use them for projection synchronization. `store.py:49-52`, `store.py:70-75`, `projection_sync.py:59-99` | Optimistic business editing, durable incremental synchronization or genuine audit requirements need them. |
| Thread and turn activity timestamps | Keep only where independently required, otherwise derive or eliminate | Currently rewritten on every mutation without demonstrated business use. `store.py:149-157` | Conversation sorting, retention, inactivity handling or another explicit business rule requires them. |

One important distinction concerns `turn.status`. The demo initializes it to `in_progress` and never transitions it. There is insufficient evidence to define when the turn ends, especially because a final assistant answer may follow tool completion. Its semantics should remain with the conversation lifecycle owner.

---

## 3. Physical operation audit

The primary performance problem is the amount of work performed for one small change.

### 3.1 Current write path

All three operations use `_write_item_change()`:

- Tool start.
- Progress update.
- Final result.

Evidence: `store.py:96-146`.

For every operation, the store performs:

| Operation | SQL statements | Assessment |
|---|---:|---|
| Read thread revision | 1 SELECT | Value is discarded. |
| Read turn status | 1 SELECT | Value is discarded. |
| Insert or update tool item | 1 write | Necessary for start and final outcome only. |
| Update turn timestamp | 1 write | No demonstrated independent requirement. |
| Update thread revision and timestamp | 1 write | Serves the synchronization protocol. |
| Append conversation event | 1 write | Serves the synchronization protocol. |
| Commit | 1 transaction commit | Necessary for independently durable business writes. |

Evidence: `store.py:147-169`.

The two initial reads provide no validation. Their results are never examined.

Further, the current update statements identify calls only by `item_id`. They do not verify thread ownership, turn ownership or lifecycle legality.

Evidence: `store.py:119-120`, `store.py:131-132`.

As written, an update affecting zero tool rows can still advance a thread revision, touch a turn and create an event.

That is a correctness defect which the existing physical overhead fails to prevent.

### 3.2 Current projection path

After commit, the subscriber performs three simulated RPCs.

| Read operation | Actual SQL reads |
|---|---:|
| `read_thread()` | 1 |
| `list_turns()` | 2 |
| `read_items()` | 2 |
| **Total** | **5** |

Evidence: `store.py:175-216`.

It then performs the following writes on another SQLite connection:

| Operation | SQL writes |
|---|---:|
| Replace projection thread | 1 |
| Replace every item | N |
| Append serialized full snapshot to outbox | 1 |
| **Total** | **N + 2** |

Evidence: `projection_sync.py:101-120`.

For a conversation with `N` items, one successfully synchronized change therefore generates:

| Cost | Current implementation |
|---|---:|
| SQL reads | 7 |
| SQL writes | N + 6 |
| Transaction commits | 2 |
| Simulated RPCs | 3 |
| Items fetched and rewritten | N |
| Full snapshots appended to the outbox | 1 |
| UI delivery payload | Entire conversation snapshot |

This matches the measured seven reads and nine writes for three existing calls.

The mirror also serializes each item individually and serializes the complete snapshot again. With `P` successful progress messages, the repeated item processing grows approximately as `O(P × N)`, with additional work for turn data and payload sizes.

The outbox continually accumulates complete snapshots. No deletion or consumption path appears in `projection_sync.py:37-120`.

### 3.3 Why the failed reproductions report 21 reads and 26 writes

The observed counters can be fully accounted for.

| Source | Reads | Writes |
|---|---:|---:|
| Thread and turn creation | 0 | 2 |
| Three tool starts | 6 | 12 |
| Three injected changes | 6 | 12 |
| Three failed projection attempts | 9 | 0 |
| **Total** | **21** | **26** |

Each failed attempt performs the header read and both SQL reads in `list_turns()`. It fails before reaching `read_items()` or the mirror.

Evidence: `store.py:83-94`, `store.py:147-199`, `projection_sync.py:75-92`.

These measurements count traced SQL statements. They do not measure filesystem writes, SQLite journal operations, physical disk flushes or real network calls. Both databases default to `:memory:` in the demo, and the RPC counter represents local method calls.

Evidence: `store.py:13-43`, `projection_sync.py:23-35`.

---

## 4. Simplest viable target architecture

```text
                     Tool execution
                           │
             ┌─────────────┴─────────────┐
             │                           │
        Start / finish              Live progress
             │                           │
             ▼                           │
      ConversationStore                  │
             │                           │
      Commit business facts              │
             │                           │
             ▼                           │
       Local SQLite                      │
             │                           │
      Committed change                   │
             │                           │
             └─────────────┬─────────────┘
                           ▼
                  Live UI delivery
                           │
                           ▼
                 Browser tool rows
                           ▲
                           │
                Initial load / reconnect
                           │
                 ConversationStore
                   coherent snapshot
```

There are three responsibilities.

| Owner | Responsibility |
|---|---|
| `ConversationStore` | Durable business facts, lifecycle validation, transactions and coherent recovery reads. |
| Tool execution | Execution and transient progress production. |
| UI delivery and browser | Deliver live changes and render the current conversation view. |

There is no independent projection database or continuously synchronized copy of the conversation.

### 4.1 Durable tool lifecycle

Conceptually, each durable tool call contains:

```text
ToolCall
    call_id
    thread_id
    turn_id
    original_position
    tool_name
    invocation_input
    started_at
    terminal_outcome?
        success(result) | failure(error)
    finished_at?
```

This is a conceptual business structure. A single SQLite row with appropriate constraints can represent it.

A discriminator for terminal success versus failure is necessary. Result payload presence alone cannot distinguish a successful null result from an unfinished call.

#### Start

1. Assign the call identity and original position before parallel execution.
2. Save the complete invocation and start time.
3. Commit.
4. Make the committed start available to UI delivery.
5. Allow execution to begin.

If the durable write fails, the tool must not run.

The original position should come from invocation order. Assigning it according to which parallel worker reaches SQLite first would create scheduling-dependent ordering.

#### Progress

1. Produce a small live update containing the call identity and status text.
2. Deliver it to the active UI.
3. Optionally replace an older pending progress update for the same call.

No conversation SQL operations, durable event, revision increment or model-history change are required.

#### Finish

1. Identify the existing call and validate its ownership.
2. Atomically transition the unfinished call to success or failure.
3. Save its outcome and completion time.
4. Commit independently of sibling calls.
5. Deliver the committed terminal change.
6. Discard any retained live progress for that call.

Late progress must never reopen a completed row.

### 4.2 Keep committed changes small and self-contained

The existing event contains identifiers and an event type, forcing the receiving service to retrieve everything again.

Evidence: `store.py:158-169`, `projection_sync.py:59-68`.

Replace that dependency with direct, typed changes containing the information the UI needs.

| Change | Minimum useful content |
|---|---|
| `ToolStarted` | Call identity, turn, original position, title and start time. |
| `ToolProgress` | Call identity and current progress text. |
| `ToolFinished` | Call identity, terminal outcome, completion time and required display content. |
| `MessageCommitted` | Message identity, order and committed display content. |

Produce durable changes from the accepted transaction data. Publish them only after commit.

The browser updates its existing row by call identity and renders rows by original position.

The full invocation input remains available in the authoritative store. It does not need to be broadcast automatically to every browser merely because it must be retained.

### 4.3 Make recovery coherent without continuous synchronization

Replace the three independently timed projection reads with one store-owned operation.

```text
load_conversation(thread_id)
    → thread
    → ordered turns
    → ordered durable messages and tool calls
```

Under the specified single-instance deployment, this can use the existing store lock across all necessary reads on the shared connection. Alternatively, use a single SQLite read transaction when using a separate read connection.

Several SQL statements are acceptable within one coherent snapshot boundary.

The result may become older immediately after it is read. That is normal. Subsequent committed changes advance the displayed state.

Initial subscription needs a defined handoff:

1. Register the connection for incoming changes.
2. Buffer changes while loading the coherent snapshot.
3. Install the snapshot.
4. Apply buffered changes idempotently.
5. Continue live delivery.

The existing store serialization boundary can establish the ordering between snapshot capture and change registration. An in-process ordered delivery queue is sufficient if direct callbacks cannot maintain that order.

Avoid holding the database lock during browser I/O.

A slow or disconnected browser can reconnect and reload. If a delivery fails or the connection cannot keep up, invalidate that connection and force resynchronization. Silently dropping a terminal update while leaving the browser permanently stale would violate the display requirement.

### 4.4 Separate persistence success from delivery success

A successful business commit must remain successful even if a browser subscriber fails.

The smallest corrective arrangement is:

- Publish only committed changes.
- Isolate individual subscriber failures.
- Continue delivering to healthy subscribers.
- Report delivery failures through diagnostics.
- Reconnect or reload affected clients if necessary.
- Propagate actual persistence failures to the business caller.

No durable message broker is required for the current UI recovery requirements.

If some existing subscriber performs an indispensable business operation, that operation needs an explicit business contract. It must not be silently converted into best-effort display delivery.

---

## 5. Keep, simplify or delete

### 5.1 Mechanisms to firmly retain

| Mechanism | Decision and invariant | Evidence | Reconsider when |
|---|---|---|---|
| Local authoritative SQLite database | **Keep.** Durable recovery requires persistent storage. Use a file-backed database in deployment. | `BUSINESS_GOALS.md:3-5`, `store.py:36-43` | Deployment moves to shared or remote storage. |
| Independent transactions for tool starts and results | **Keep.** A sibling must not delay or roll back another tool's durable outcome. | `BUSINESS_GOALS.md:11`, `store.py:148-163` | The business explicitly requires atomic grouped execution. |
| Serialization of shared connection access | **Keep.** Protect transaction ownership and coherent reads. | `store.py:37-39`, `store.py:148-163` | The connection architecture changes and provides equivalent transaction isolation. |
| Stable call identity | **Keep and strengthen.** Ensure exactly one displayed call and prevent accidental duplicate mutations. | `store.py:60-69`, `BUSINESS_GOALS.md:9` | Logical calls and physical attempts acquire distinct identities. |
| Post-commit notification | **Keep, simplify.** Display committed facts without exposing uncommitted outcomes. | `store.py:109-110`, `store.py:134-135` | Clients become polling-only or require durable event consumption. |
| Consistent recovery reads | **Keep the guarantee.** Establish consistency inside the store with one snapshot boundary. | `projection_sync.py:75-99`, `BUSINESS_GOALS.md:13` | Recovery is supplied by another authoritative system. |
| Actual SQL tracing and deterministic interleaving tests | **Keep.** Validate operation costs and concurrency behavior. | `store.py:13-30`, `runner.py:26-51` | Equivalent reliable observability replaces them. |

### 5.2 Mechanisms to remove or reduce

| Mechanism | Recommendation | Evidence | Concrete reason to restore |
|---|---|---|---|
| Durable `progress_text` | **Delete** from the active durable model. | `store.py:66`, `store.py:112-123` | Users must replay historical progress or recover execution checkpoints. |
| Shared `_write_item_change()` for progress and outcomes | **Replace** with explicit business transitions. | `store.py:96-169` | The operations acquire genuinely identical persistence requirements. |
| Two discarded SELECTs | **Delete.** Validate through meaningful constraints and conditional writes. | `store.py:149-150` | A transition depends on existing business facts that must be read and checked. |
| Unconditional turn timestamp mutation | **Delete** unless a defined use remains. | `store.py:153` | Turn-level activity drives an explicit business rule. |
| Global thread revision increments | **Delete** from this path. | `store.py:154-157` | Concurrent whole-conversation editing requires optimistic conflict detection. |
| `conversation_events` append per mutation | **Delete** after confirming no independent consumers. | `store.py:70-75`, `store.py:158-161` | Auditable transition history, replication or durable consumer replay becomes necessary. |
| ID-only notification followed by complete refetch | **Replace** with the committed display change. | `store.py:164-169`, `projection_sync.py:59-68` | External consumers must retrieve data independently through a restricted API. |
| Three separate revision-checked reads | **Replace** with coherent recovery reads. | `projection_sync.py:75-99` | An external source cannot supply a common snapshot boundary. |
| Version retries and fatal termination | **Delete** with the obsolete consistency protocol. | `projection_sync.py:63-73` | A genuinely transient external failure warrants bounded retry. Normal sibling commits must remain valid. |
| `projection_threads` and `projection_items` | **Delete** from the target architecture. | `projection_sync.py:40-49` | A demonstrated independent read workload requires a materialized view. |
| `projection_outbox` and `consumed_seq` | **Delete** from the target architecture. | `projection_sync.py:40-54`, `projection_sync.py:106-120` | Guaranteed delivery, durable acknowledgements or independent offline consumers become required. |
| Whole-snapshot push per update | **Replace** with per-call and per-message changes. | `projection_sync.py:65-68`, `projection_sync.py:111-119` | Update frequency and conversation sizes justify deliberate full-replacement semantics. |
| `ProjectionSyncService` itself | **Retire.** Its remaining responsibilities belong to the authoritative store and UI delivery. | `projection_sync.py:20-120` | An independent projection acquires a real deployment, query or availability responsibility. |

These are target architecture recommendations. Removing historical stored data is a separate migration and retention decision.

---

## 6. Expected operation costs after simplification

Assuming the existing turn already exists, call identity and ordering are supplied, and no additional business validation requires separate reads:

| Operation | Current successful subscribed path | Proposed normal path |
|---|---|---|
| Tool start | 7 reads, N+6 writes, 2 commits | 1 business INSERT, 1 commit |
| Progress | 7 reads, N+6 writes, 2 commits | **Zero SQL, zero commits** |
| Tool completion | 7 reads, N+6 writes, 2 commits | 1 conditional UPDATE, 1 commit |
| Refresh or reconnect | No dedicated coherent recovery path | One coherent snapshot operation |
| Live UI change | Full conversation | One affected row |

These proposed counts are architectural targets, not measured post-refactor results. Duplicate/conflict checks and independently justified validation can require additional work.

For three existing tool calls, consider 300 progress messages.

| Work | Existing successful path | Proposed path |
|---|---:|---:|
| SQL reads | 2,100 | 0 |
| SQL writes | 2,700 | 0 |
| Transaction commits | 600 | 0 |
| Simulated RPCs | 900 | 0 |
| Full mirror item replacements | 900 | 0 |

Live UI delivery still incurs processing and transport costs. Explicit progress coalescing is worth adding only if measurements demonstrate that the browser or transport cannot keep up.

---

## 7. Existing business correctness gaps beyond the crash

The review uncovered several requirements that the current implementation cannot satisfy even with perfect synchronization.

| Gap | Concrete consequence | Evidence |
|---|---|---|
| Invocation input is absent | A restarted application cannot recover exactly what was executed. | `store.py:60-69`, `store.py:96-108` |
| No explicit failure outcome | A failed tool lacks a defined durable representation. | `store.py:125-135` |
| No authoritative ordering | Parallel calls can appear in an unintended order after recovery. | `store.py:208-215` |
| Start time is overwritten or unavailable | Accurate running and frozen durations cannot be reconstructed. | `store.py:68`, `store.py:119-120`, `store.py:131-132` |
| Progress survives completion | A completed row still contains obsolete progress. Confirmed by the additional in-memory probe. | `store.py:131-132`, `store.py:211-213` |
| No terminal-state protection | A second result can overwrite the first, and late progress can mutate completed calls. | `store.py:119-120`, `store.py:131-132` |
| No affected-row validation | A nonexistent call can produce an apparent successful event. | `store.py:152-169` |
| Caller-supplied ownership is unchecked | An item in one conversation can be updated while another thread receives the revision and event. | `store.py:119-120`, `store.py:131-132`, `store.py:153-161` |
| Durable messages are absent | Complete conversation recovery is outside the demonstrated schema. | `store.py:49-75` |
| Default database is in memory | Existing tests cannot prove survival across a process restart. | `store.py:36-38`, `runner.py:18-20` |
| No explicit rollback boundary on statement failure | A failed transaction can leave pending changes on the shared connection. | `store.py:148-163` |

The proposed architecture should correct these gaps along the same affected path. Adding additional projection machinery would leave them unresolved.

---

## 8. Alternatives considered

| Alternative | Progress crash | Final-result crash | Remaining issue | Decision |
|---|---|---|---|---|
| Increase retry limit or add backoff | Possible | Possible | Requires a sufficiently quiet write interval. | Reject |
| Throttle or debounce progress | Reduced | Remains | Legitimate concurrent terminal commits still invalidate reads. | Reject as correctness fix |
| Remove progress persistence only | Resolved for progress | Remains | Broken projection consistency protocol survives. | Necessary but insufficient |
| Batch all sibling results | Reduced | Reduced | Violates independent durability and introduces sibling dependencies. | Reject |
| Serialize tool execution | Reduced | Reduced | Sacrifices parallel execution to accommodate a reader. | Reject |
| Suppress `FatalProjectionCrash` | Hidden | Hidden | UI can remain stale and legitimate delivery failures become invisible. | Reject |
| Single coherent snapshot for every notification | Resolved | Resolved | Retains unnecessary full reads and mirror rewrites. | Viable interim repair |
| Direct committed changes plus coherent recovery snapshots | Resolved | Resolved | Requires clear delivery ordering and failure isolation. | **Recommended** |

A coherent snapshot inside `ConversationStore` is a valid small repair if the historical projection architecture must temporarily remain operational. It is unnecessary to retain that full synchronization architecture as the final design.

---

## 9. Minimal refactor sequence

### Step 1 — Establish the durable business contract

In `store.py:45-169`:

- Extend tool records with complete input, stable order, lifecycle timing and terminal outcome.
- Separate start and finish transitions.
- Protect ownership and terminal state.
- Keep independent transaction commit and rollback.
- Ensure deployment uses persistent SQLite storage.

Define the minimal durable message contract needed for conversation recovery, or integrate it with an existing authoritative message store if one exists outside this demo.

### Step 2 — Remove progress from persistence

Replace `record_tool_progress()` in `store.py:112-123` with live delivery from the execution path.

Progress should have no dependency on SQLite, thread revisions, durable events or model history.

### Step 3 — Replace projection synchronization

Provide two store capabilities:

- A coherent, ordered conversation recovery read.
- Committed business changes containing the relevant display data.

Connect UI delivery directly to these capabilities. Establish the snapshot-to-live handoff and isolate subscriber failures.

### Step 4 — Retire obsolete infrastructure

Once the new delivery path is functional:

- Retire `ProjectionSyncService`.
- Remove the retry and fatal-crash protocol.
- Remove unnecessary revision, event and timestamp mutations.
- Remove active dependencies on projection tables and outbox.
- Replace the historical synchronization specification in `PROTOCOL.md:1-12` with the business lifecycle and recovery guarantees.

There is no need for an additional coordinator, distributed event bus, generic synchronization framework or second authoritative database.

### Step 5 — Replace historical behavior assertions with business regression assertions

Retain both deterministic interleaving scenarios and the automatic subscription scenario. Change their expected outcomes to verify the required business behavior.

Existing implementation-specific failure tests can remain as historical reproduction fixtures during migration.

---

## 10. Proposed business-traced regression suite

| ID | Business requirement | Scenario and required assertion |
|---|---|---|
| R01 | Live visibility, `BUSINESS_GOALS.md:8` | Start three calls and interleave progress. Each active call receives live status without projection failure. |
| R02 | Single row, `BUSINESS_GOALS.md:9` | Deliver start, repeated progress and completion. Exactly one row exists per call identity. |
| R03 | Original order, `BUSINESS_GOALS.md:9` | Start A, B, C and finish C, A, B. Live and reloaded views remain A, B, C. |
| R04 | Duration, `BUSINESS_GOALS.md:10` | Advance a controlled clock during execution. Elapsed time increases until completion, then remains fixed across reconnect. |
| R05 | Input durability, `BUSINESS_GOALS.md:11` | At entry to the actual tool function, independently read the committed record and verify the complete invocation. |
| R06 | Input durability, `BUSINESS_GOALS.md:11` | Inject a start transaction failure. Verify no tool execution and no committed start notification. |
| R07 | Independent results, `BUSINESS_GOALS.md:11` | Finish three calls without progress, interleaving commits with UI recovery reads. All outcomes survive and appear without retries or fatal failure. |
| R08 | Independent results, `BUSINESS_GOALS.md:11` | Commit A, fail B's persistence, leave C running. Reopen the database and verify A survives independently. |
| R09 | Error durability, `BUSINESS_GOALS.md:11` | Finish a tool with an error. Reload and verify its failure outcome, error content and frozen duration. |
| R10 | Transient progress, `BUSINESS_GOALS.md:12` | Generate 1,000 progress messages. Assert zero conversation SQL statements, transaction commits and durable event writes attributable to progress. |
| R11 | Model history, `BUSINESS_GOALS.md:12` | Include a unique sentinel in progress. Verify it is absent from durable history and model-facing messages. |
| R12 | Reconnect, `BUSINESS_GOALS.md:13` | Refresh during execution. Verify all durable calls and outcomes are restored even when progress is absent. |
| R13 | Restart, `BUSINESS_GOALS.md:4-5` | Use a file-backed SQLite fixture, close and reopen in a fresh process. Verify invocation, messages, order and completed results. |
| R14 | Terminal correctness, `BUSINESS_GOALS.md:9-11` | Deliver late progress after completion. Verify the terminal row, result and duration remain unchanged. |
| R15 | Recovery consistency, `BUSINESS_GOALS.md:13` | Commit a result during initial snapshot installation. Verify the final displayed state contains every committed result exactly once. |
| R16 | Listener isolation, `test_demo.py:41-77` | Make one subscriber throw. Verify persistence reports success, healthy listeners still receive the change and the failed connection can recover. |
| R17 | Ownership integrity, `store.py:119-169` | Submit a nonexistent call ID or mismatched thread and turn. Verify rejection without mutation or notification. |
| R18 | Write correctness, `store.py:148-163` | Inject a transaction failure after an intermediate statement. Verify rollback and that a later successful operation cannot commit the failed operation's changes. |
| R19 | Duplicate protection, `BUSINESS_GOALS.md:9-11` | Repeat an identical final delivery. Verify one terminal fact and unchanged completion time. Reject conflicting terminal outcomes under the proposed first-terminal-state rule. |
| R20 | Bounded update cost, `BUSINESS_GOALS.md:3-13` | Compare one terminal update with 3 and 3,000 existing items. Assert no full conversation refetch, mirror replacement or payload proportional to sibling count. |

The existing tests at `test_demo.py:13-39` assert revision counts, crash behavior and exact operation totals. Those are valuable baseline measurements. They should cease defining successful product behavior.

---

## 11. Open boundaries requiring business decisions

These questions affect implementation details. None requires retaining the current projection protocol.

| Boundary | What is known | Decision still required |
|---|---|---|
| Interrupted execution | Committed results must survive restart. | Whether unfinished calls resume, become interrupted, or await manual retry. |
| External side effects | Invocation input must be committed before execution. | Whether tool execution itself requires exactly-once protection across a crash between external success and local result commit. |
| Duplicate terminal outcomes | Independent durable results and stable rows are required. | My proposed default is identical duplicates are harmless and conflicting outcomes are rejected. Corrections or multiple attempts need explicit semantics. |
| Turn completion | A final assistant answer may follow tool execution. | Which business event authoritatively completes a turn. |
| Historical invocation recovery | The current schema does not contain full inputs or immutable timing. | How legacy incomplete records should be represented. Missing historical facts cannot be reconstructed reliably. |
| Historical data retention | The displayed application has no stated event audit requirement. | Whether existing event and projection data must be archived, migrated or physically deleted. |
| Delivery guarantees | Reconnect restores durable facts. | Whether any non-UI subscribers require guaranteed independent processing. |
| Timing semantics | Completed duration must freeze. | Whether elapsed time includes service outages, suspension and retries. |

---

## Final assessment

The current architecture transforms a local tool activity display into a continuously synchronized database replication problem.

Its most expensive mechanism exists to maintain consistency between duplicate representations of the same conversation. That mechanism also creates the failure condition whenever legitimate business writes overlap reconstruction.

The simplest viable design has four guarantees:

1. **Durable facts are committed once by their owner.**
2. **Progress never participates in durable conversation mutation.**
3. **Live changes update the affected row directly.**
4. **Recovery reads a coherent view from the authoritative database.**

This resolves both reproduced crash paths while preserving independent tool execution and result durability.

**Review boundary:** all findings are based exclusively on the six source and documentation files inside `pwd`, the existing deterministic reproductions, and read-only in-memory probes. The repository contains no actual browser implementation, external tool executor or file-backed restart integration. Their proposed behavior remains to be verified during implementation. No files were edited.