# Business Goals — Local AI Assistant Tool Activity Display

## Deployment Premise
- Single-machine deployment, single service instance, local database.
- Restarts may briefly pause active requests; rare crashes are acceptable if durable results remain intact after restart.

## User-Visible Requirements
1. While waiting for an answer, the user continuously sees what the assistant is doing (running tools, progress status, final answer).
2. Each tool call appears as a single row that updates in place across start, progress, and completion; parallel tools keep their original order.
3. Each tool shows its title, live status text, and elapsed duration (frozen once finished).
4. Before a tool runs, its full invocation input must be durably saved; once it finishes, its final result/error must be durably saved independently of sibling tools.
5. In-flight progress messages (e.g. "Searching document 3 of 10...") exist solely so the user knows work is moving; they do not enter model history and do not need historical replay after completion.
6. After page refresh or reconnect, durable messages, tool calls, and final tool results must be restored accurately; transient in-flight progress may disappear or show only the latest state.
