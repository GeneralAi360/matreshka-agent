# Publishing a task transition

Use the controller ledger and the actual run directory stored in the session checkpoint. When adopting an existing project, reconcile known tasks with the current workspace and evidence before reporting what is ready. Register the whole agreed task list, including pending tasks, once with stable IDs. At dispatch, immediately record the task in progress. At return, publish its outcome and the start of the next task together if that work actually began. Include the real stage transitions and the updated next action or waiting question in that same publication. A blocked publication must be surfaced before reporting the work as reflected on the dashboard.

Run `python3 -B <plugin>/scripts/sync_run_state.py <run-dir> --progress-stdin` with a JSON object on standard input. For `planProtocol: 1`, include `projectId`, the current `planRef` after proposal and `candidateRevision` for verified work. Replace the illustrative IDs, plan hash and revision with actual values. The example assumes approved tasks and a checked result.

```json
{"runId":"catalog","projectId":"demo","expectedRevision":2,"planRef":{"projectId":"demo","version":1,"hash":"<current-plan-sha256>"},"candidateRevision":"<verified-revision>","tasks":[{"id":"T-01","status":"VERIFIED"},{"id":"T-02","status":"ACTIVE"}],"stages":[{"id":"implementation","status":"ACTIVE"}],"lastVerifiedCheckpoint":"Guest and organizer views showed the expected catalog entries.","nextAction":"Check the organizer filter.","waitingForUser":null}
```

Read `runId` and `progressRevision` from this run's sibling state (revision defaults to zero). Include a human title for each new task. Use current evidence for VERIFIED/PASS, including a short confirmed result; opening a file, editing code or sending a chat message cannot verify a task. Continuations and older runs reuse IDs; published changes update only the supplied rows. Completed tasks do not automatically close their stage or other gates. Supply observed offset-aware timestamps when available for backfills. The command validates and publishes the new state and standalone HTML, under one writer lock in the run directory. Identical retries are safe. On a stale revision, reread and reconcile before retrying. The hidden lock file is local coordination; only the two dashboard files belong in an export.

Before the chat handoff, compare the emitted run ID and revision and reread the affected task IDs, statuses, checkpoint and next action from this directory. For another host, use an equivalent validated publication or report the dashboard as stale. For a specific stale panel compare the browser's exact directory, the sibling state's run ID, task/stage records and checkpoint against the ledger. Do not infer completed stages from prose. Reload the HTML once after upgrading an already open template. Ordinary task updates appear on the next poll or manual refresh.

## Versioned plans

For project runs use the [controller plan protocol](../../orchestrating-subagent-work/references/approved-project-plan.md). Include the exact `planRef` in task and stage handoffs once proposed. Plan facts use `planEvent`. Publish each change and read it back, including during approval wait, after a blocker and on resume. Archive private state separately from dashboard exports.
