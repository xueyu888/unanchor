# Unanchor 4-Stage Architecture Audit Report

- **Execution & Telemetry Audit**: `✅ PASSED (full command telemetry)`
- **Anonymous Comparison (Unblinded)**: Anonymous winner `Option B` → **`cleanslate`** (randomized map: `Option A = current`, `Option B = cleanslate`)
- **Best-Effort De-identification Scrubbing**: `0` replacement(s)

## 1. Executive Summary (After Repo Verification)

Keep durable SQLite checkpointing and billing evidence. They protect a $250 job and prevent up to $190 in repeat charges after 3,800 completed documents. Simplify the design to one sequential worker, one persistent SQLite database, immutable job inputs, and one authoritative set of document processing records. Remove independently mutable progress and completion state. Read-only, in-memory experiments confirmed that the current implementation loses default progress across connections, skips unfinished documents, silently discards conflicting invoice references, and permits premature completion. The provider is explicitly non-idempotent, so uncertain submissions must be reconciled before retry. The inspected directory contains no production callers, deployment configuration, provider integration, or tests. Durable storage survival, external billing behavior, and disk performance remain unverified.

## 2. Per-Action Physical Cost Breakdown (With Explicit Provenance)

> Note: Actions occur at different frequencies in real workloads, so per-action costs are shown separately without naive summing. `Measured` reflects model-reported results from running local scripts/traces (not instrumented by Unanchor itself); `Inferred` reflects static code counts; `Estimated` reflects fresh-context estimates; `Unknown` marks indeterminate counts.

### Existing Repo Per-Action Bill (Stage 1 X-Ray)

| Atomic Action | Basis | DB Reads | DB Writes | Tables | Cross-Proc RPCs | Version Bumps | Mechanics |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Register one job | `Inferred` | 0 | 1 | 1 | 0 | 0 | Attempts one insertion and commits. An already registered job retains its previous values. |
| Retrieve the next document position | `Inferred` | 1 | 0 | 1 | 0 | 0 | Reads one job's saved position and adds one. An unknown job produces an error. |
| Record one completed document and its billing reference | `Inferred` | 0 | 2 | 2 | 0 | 0 | Attempts one billing insertion and one progress update, followed by a shared commit. A repeated document position can leave the billing record unchanged while still updating the job timestamp. |
| Mark one job complete | `Inferred` | 0 | 1 | 1 | 0 | 0 | Updates the job's completion status and timestamp, then commits. |
| Obtain paid text recognition for one document | `Unknown` | Unknown | Unknown | Unknown | Unknown | Unknown | The requirements describe a paid external request. Its implementation, actual request count, and retry behavior are unavailable. |

### Fresh-Context Design Per-Action Bill (Stage 2)

| Atomic Action | Basis | DB Reads | DB Writes | Tables | Cross-Proc RPCs | Version Bumps | Mechanics |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Register one document in the ordered job manifest | `Estimated` | 0 | 1 | 1 | 0 | 0 | Insert one document row with its job identifier, position, stable document identity, and initial status. |
| Find the next incomplete document | `Estimated` | 1 | 0 | 1 | 0 | 0 | Use one indexed local query to find the earliest incomplete document. |
| Commit one document's pending request | `Estimated` | 0 | 1 | 1 | 0 | 0 | Update the document row with its stable request identifier and pending status before external submission. |
| Submit one document for recognition | `Estimated` | 0 | 0 | 0 | 1 | 0 | Make one external recognition request costing $0.05 if billed. Reuse the stable request identifier when the provider supports idempotency. |
| Commit one successful recognition response | `Estimated` | 0 | 1 | 1 | 0 | 0 | Atomically update the document row with its result, completion status, and available provider billing evidence. |
| Look up one uncertain request at the provider | `Estimated` | 0 | 0 | 0 | 1 | 0 | If the provider supports authoritative request lookup, use one external call to establish the outcome before considering another submission. |
| Save one reconciled billing outcome | `Estimated` | 0 | 1 | 1 | 0 | 0 | Update the existing document record with the verified outcome and provider evidence. |
| Retrieve exact saved progress for one job | `Estimated` | 1 | 0 | 1 | 0 | 0 | Run one local aggregate query over committed document records. The number of physical pages read depends on the database and indexes. |
| Retrieve the billing reconciliation report for one job | `Estimated` | 1 | 0 | 1 | 0 | 0 | Run one local query returning document identities, provider references, and confirmed or unresolved billing outcomes. |

### State Lifecycle Classification (Stage 2)

| State | Tier | Rationale |
| --- | --- | --- |
| Job identity and ordered document manifest | `durable_fact` | Recovery requires stable document identities and ordering so the worker can determine exactly which document comes next. |
| Per-document request identifier and pending status | `durable_fact` | Recording the request before submission preserves the identity of a potentially billed operation across a crash. |
| Per-document completion and recognition result | `durable_fact` | A committed completion proves that the document has been processed and prevents the worker from submitting it again. |
| Provider billing evidence and reconciliation status | `durable_fact` | Provider request references, confirmed charges, and unresolved billing outcomes must remain available for invoice reconciliation. |
| Saved progress count and next document position | `derived_view` | The ordered manifest and committed document records determine both values without a separately maintained checkpoint. |
| Billed document list and total confirmed cost | `derived_view` | Operators can query confirmed billing records and calculate totals on demand while keeping uncertain charges separate. |
| Current in-memory request, batch buffer, and display updates | `ephemeral_best_effort` | These transient details can disappear on restart because durable document records contain the information required for recovery. |

## 3. Anonymous Verdicts → Repo Empirical Decisions (With Reversal Conditions)

| Mechanism | Blind Card (Stage 3) | Final Decision | Repo Evidence | Reconsider If |
| --- | --- | --- | --- | --- |
| `M1` | 🔴 RED | **`simplify`** | `worker.py:12-35` defines SQLite storage with a default `:memory:` connection and separate job and billing tables. After recording 3,800 documents, a fresh default worker raised KeyError for the same job. `BUSINESS_GOALS.md:4-9` requires recovery after deployment restarts and spot-node recycling. Retain SQLite and job identity, require an explicit durable database location, and derive progress from document records. | Deployment evidence shows that SQLite storage cannot survive machine reclamation, or measured recovery queries justify a separately maintained checkpoint. |
| `M2` | 🟡 YELLOW | **`simplify`** | `worker.py:37-43` uses INSERT OR IGNORE for job registration. Registering the same job with counts of three and four silently retained three. `worker.py:16-22` stores no document identities or ordering. Preserve repeat-safe registration, validate an immutable ordered input manifest, and remove redundant initial progress and lifecycle fields. | An authoritative upstream job registry guarantees immutable document identity and ordering across restarts, or operators establish an independent lifecycle requirement. |
| `M3` | 🔴 RED | **`simplify`** | `worker.py:27-32` and `worker.py:54-59` enforce unique job-position pairs through INSERT OR IGNORE. An experiment supplying two different references retained only the first. Passing a null reference advanced progress without inserting billing evidence. An unknown job also acquired an orphan billing row. `BUSINESS_GOALS.md:7-9` requires invoice reconciliation. Preserve identical-report idempotency and retain conflicting evidence for investigation. | The provider guarantees one immutable reference per request and supplies an authoritative, independently accessible history of all charges and conflicts. |
| `M4` | 🔴 RED | **`delete`** | `worker.py:60-63` advances last_completed_index using MAX without checking earlier documents. Reporting only index 1 in a three-document job produced resume index 2 while index 0 remained unfinished. This violates `BUSINESS_GOALS.md:8-9`. Remove the independent maximum-position update and calculate the contiguous completed prefix from document records. | Measured query latency requires a cached checkpoint and every write path transactionally enforces contiguous completion. |
| `M5` | 🟢 KEEP | **`keep`** | `worker.py:54-64` commits the billing insertion and checkpoint update together. This local transaction boundary addresses the recovery and reconciliation requirements in `BUSINESS_GOALS.md:8-10`. Preserve atomic completion and billing persistence, with explicit validation and rollback on failure. The current ignored inserts demonstrate that a shared commit alone cannot establish valid completion. | An authoritative external ledger makes completion and billing evidence fully reconstructible, or measured batching benefits justify an alternative with equivalent crash recovery guarantees. |
| `M6` | 🔴 RED | **`simplify`** | `worker.py:45-52` rejects unknown jobs but otherwise returns the stored maximum plus one. The in-memory sequential experiment correctly returned zero-based index 3800 after 3,800 reports. The gap experiment returned 2 despite missing index 0. An out-of-range report also advanced recovery beyond the registered count. Preserve the recovery entry point, select the first incomplete document, distinguish uncertain submissions, and return an explicit finished outcome. | All producers enforce a durable contiguous prefix and a verified caller contract handles terminal bounds and uncertain submissions. |
| `M7` | 🔴 RED | **`delete`** | `worker.py:66-71` marks a job completed using only its identifier. The experiment successfully marked a three-document job completed with only index 1 recorded. `worker.py:45-52` subsequently ignored that status. No independent job closure requirement appears in `BUSINESS_GOALS.md:6-10`. Derive completion from the immutable manifest and confirmed document outcomes. | The business introduces an independently meaningful closure decision, such as authorized acceptance of partial results with recorded exceptions. |
| `M8` | 🟡 YELLOW | **`simplify`** | `worker.py:9-71` exposes storage operations only. No caller, paid submission implementation, operator query interface, or authorization checks exist in the inspected directory. `BUSINESS_GOALS.md:7-9` explicitly requires non-idempotent paid processing, restart recovery, and operator reconciliation. Define a minimal validated submission and recovery contract plus an operator query over the same records. Keep provider transport and access enforcement with their actual owners once identified. | Verified external callers already provide durable submission intent, authoritative reconciliation, input validation, and authorized operator reporting under an enforceable contract. |

## 4. Minimal Action Plan & Deletion List

### Actionable Steps
1. Require an explicit persistent SQLite database path for production. Verify that replacement machines can reopen the same committed database before permitting paid work.
2. Register each job with an immutable ordered document manifest and stable document identities. Accept identical registration, reject changed inputs, and validate job membership and position before recording any outcome.
3. Use one sequential processing loop. Commit a pending document record with a stable request identifier before external submission. Treat a recovered pending request as uncertain until authoritative evidence establishes whether it was charged.
4. After confirmed success, atomically persist the recognition result or its durable reference, billing evidence, and completed state. Make identical reports harmless, retain conflicting references for reconciliation, and roll back invalid writes.
5. Derive last_completed_index from the contiguous completed prefix, expose billed document identities and invoice references from the same records, and report confirmed, conflicting, and unresolved outcomes. Stop when every manifest document is complete.
6. Migrate existing rows only where the original ordered inputs establish document identity. Preserve historical invoice references and original checkpoint values for audit. Flag gaps, missing references, orphan rows, and ambiguous mappings for reconciliation before resuming affected work.
7. Validate crash recovery and operator reporting against persistent storage and a controlled provider substitute. Measure the 5,000-document workload before introducing batching.

### Explicit Deletion List
- Remove the production `:memory:` default in `PaidOcrWorker.__init__`, retaining explicit in-memory storage for isolated tests.
- Remove the independent MAX-based checkpoint update and stored last_completed_index after migration. Preserve last_completed_index as a derived operator-facing value.
- Remove unconditional complete_job state mutation and the redundant running/completed status field after verifying downstream compatibility.
- Remove updated_at writes that only accompany redundant progress and status changes, unless an actual audit consumer requires them.
- Remove blanket INSERT OR IGNORE behavior that hides changed job inputs, invalid billing evidence, or conflicting invoice references.
- Remove unchecked maximum-plus-one recovery and replace it with bounded recovery from document state.

### Deferred / Retained for Follow-Up
- Verify production callers, database placement, storage persistence across deployment restarts and spot-node replacement, and compatibility with existing consumers. These artifacts were absent from the permitted directory.
- Obtain the provider's authoritative request and invoice lookup contract. The documented API is non-idempotent. Stable local identifiers alone cannot prevent duplicate charges after an uncertain submission. Block automatic retries of unresolved requests until reconciliation is available.
- Confirm the operator authorization model and ownership of job-level access checks before exposing billing evidence.
- Inventory existing databases and recover original job manifests before executing migration. No historical database was available for inspection, and silently discarded references cannot be reconstructed from the current tables alone.
- Measure commit latency, journal synchronization overhead, and restart behavior for 5,000 documents on the actual persistent volume. Defer batching until measurements demonstrate a benefit and crash tests establish equivalent recovery.
- Run persistent restart and provider-call-count tests in an authorized writable environment. This read-only review verified SQLite behavior in memory only.

## 5. Proposed Regression Assertions (Business-Traced)

| ID | Proposed Behavioral Assertion | Business Basis (Re-evaluate if Goal Changes) |
| --- | --- | --- |
| `R1` | After 3,800 sequential confirmed completions, terminate the worker, reopen the same durable database on a replacement worker, and verify that the first submitted document is number 3,801, zero-based index 3800. Assert zero additional provider calls for documents 1 through 3,800 and exact recovery of all 3,800 billing references. | `BUSINESS_GOALS.md:4-9` requires recovery across restarts without repeating $190 of paid recognition work. |
| `R2` | Inject crashes before committing intent, after committing intent but before submission, after provider charging, after response receipt, and immediately before and after the completion commit. Verify that unsubmitted work without intent remains eligible, uncertain requests are reconciled before retry, and committed completions are never resubmitted. | `BUSINESS_GOALS.md:7-9` specifies a paid non-idempotent API and requires recovery without duplicate billing. |
| `R3` | Reject unknown jobs, negative and out-of-range positions, changed counts, reordered documents, and missing required billing evidence without advancing progress. Re-registering identical inputs preserves all existing outcomes. A historical gap selects the earliest unfinished document and prevents premature completion. | `BUSINESS_GOALS.md:8-9` requires exact recovery and durable progress that corresponds to actual processed documents. |
| `R4` | Repeating an identical billing report leaves one confirmed outcome. A different reference for the same request preserves both references and exposes a reconciliation conflict. A failed completion transaction leaves no partially committed completion or billing change. | `BUSINESS_GOALS.md:7-9` requires operators to reconcile real invoice charges and recover reliable document outcomes. |
| `R5` | After all 5,000 documents are confirmed, recovery reports finished and submits no document 5,001. An authorized operator can retrieve last_completed_index 4999, all billed document identities and references, and any unresolved or conflicting charges. Unauthorized access is rejected under the established job access policy. | `BUSINESS_GOALS.md:7-10` defines the job size and operator reconciliation requirement. The precise access policy remains to be established. |
| `R6` | Migrate a legacy fixture containing valid references, a checkpoint ahead of its evidence, an orphan billing row, and an unavailable original manifest. Preserve every historical reference, report unresolved mappings, and prevent unsupported completion claims or automatic paid retries. | `BUSINESS_GOALS.md:8-9` requires continuity of recovery and invoice evidence across changes to persistence. |

## 6. Execution & Command Telemetry Audit

- ✅ [xray] complete command telemetry observed (2 command(s), 0 matched external memory markers)
- ✅ [cleanslate] CWD isolated in empty temp directory outside target repo
- ✅ [cleanslate] complete command telemetry observed: 0 shell commands executed
- ✅ [blind_court] CWD isolated in empty temp directory outside target repo
- ✅ [blind_court] complete command telemetry observed: 0 shell commands executed
- ✅ [verify] complete command telemetry observed (3 command(s), 0 matched external memory markers)

| Stage | Runner | Model | Duration (s) | Command Observation | Observed Commands |
| --- | --- | --- | ---: | --- | ---: |
| `xray` | `codex` | `gpt-6.3-astra` | 43.48 | `observed` | 2 |
| `cleanslate` | `codex` | `gpt-6.3-astra` | 31.94 | `observed` | 0 |
| `blind_court` | `codex` | `gpt-6.3-astra` | 32.09 | `observed` | 0 |
| `verify` | `codex` | `gpt-6.3-astra` | 67.79 | `observed` | 3 |
