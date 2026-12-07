# Stage usage and invoked skills

At the initial capability audit identify the native usage source, its unit and scope. On each stage entry, model-call completion and stage exit, actively request/read the available usage metadata through the host's authorized surface. Associate it with the stage which issued the work, including after a resume or parallel delegation. The HTML never queries an account. Do not start a new model request to measure a previous one.

Use the same existing run directory as the synchronizer. The controller can record a final usage object or an actual skill invocation before synchronization:

    python3 -B <plugin>/scripts/stage_activity.py <run-dir> --stage spec --event-id <stable-call-id> --usage openai
    python3 -B <plugin>/scripts/stage_activity.py <run-dir> --stage spec --event-id <stable-invocation-id> --skill planning-software-work
    python3 -B <plugin>/scripts/sync_run_state.py <run-dir>

For --usage, pass **only usage metadata** on standard input. For OpenAI pass the final response usage object's total_tokens, for example {"total_tokens":1200}. For the Anthropic Messages API pass final input_tokens and output_tokens plus cache_read_input_tokens and cache_creation_input_tokens when present. Omit intermediate streaming updates. The count includes cached input exactly once. Do not re-add reasoning tokens to a total.

On a Codex App Server integration that exposes thread/tokenUsage/updated, pair two cumulative total.totalTokens observations from the same thread/counter epoch at entry and exit of an exclusively attributable interval. Use --usage codex with {"counterId":"thread-and-epoch","start":1200,"end":1450} and a stable interval ID. Never treat a thread total as a call total. Do not pair across a reset, compaction that resets the counter, concurrent stages or unrelated turns. For parallel work, prefer individually attributable responses or separate threads. Capture a single accounting source for each underlying call (including parent/worker rollups). Ambiguous intervals can contribute only to the independent run-level total. Derive EXACT run totals only from complete compatible host evidence.

Use one stable invocation ID for each actually used skill, tied to its stage. Available tools, suggested specialists and planned skills are not invocations. Keep only short canonical skill identifiers. The recorder discards prompts and responses; do not send them. It hashes event identifiers and rejects conflicting duplicates or overlapping positive counter spans. The local SQLite sidecar holds numeric observations and invocation identifiers; never distribute it with an exported panel. A dashboard sync exports only stage totals, source kinds and skill counts. All per-stage bars denote the **observed subset**. Zero is a reported zero; missing stages have no numeric measurement. Never distribute a total across stages using percentages, files, time or guessed tokens.

For a host without local Python but with equivalent projection authority, write the same aggregates to stageActivity in dashboard-state.js from the controller ledger. Example: [{"stageId":"spec","observedTokens":1200,"sources":["openai"],"skills":[{"name":"planning-software-work","uses":1}]}]. With no reported reading set observedTokens to null. If the host has only a run-level total, show it in usage, keep stage costs unassigned and retry at the next stage boundary. Never ask the user for API keys or usage logs to populate the dashboard.

For the optional requirements.items view, project only safe short descriptions from the U-requirement ledger and their actual statuses as {"title":"Register for an event","status":"VERIFIED"}. A count alone cannot supply a requirement description. Security counts track applicable checks with evidence. Permissions and pass/fail findings are separate.

Sources: [Codex App Server notifications](https://developers.openai.com/codex/app-server), [Anthropic cache accounting](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).
