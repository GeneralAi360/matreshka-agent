# Publish security results

Only the controller publishes to the [current run](../../building-end-to-end/references/run-observability.md#security-results-in-the-dashboard) using existing run-state authority. Keep evidence provenance, applicable policy, verdicts and history in the ledger. If the dashboard is unavailable, give the same redacted results inline and state what could not be saved.

1. At selection create one `PENDING` row per applicable proof. Reuse the same `id` across changes and rechecks for that component and control. Keep the reason for a scope exclusion in the ledger. Never count an unaccepted offer as a required check.
2. From the trusted package run `python3 -B <plugin>/scripts/sync_run_state.py <run-dir> --progress-stdin` with a JSON event. Use the current `runId` and `progressRevision` as `expectedRevision`, defaulting the revision to zero. Send `securityChecks` independently or with a [task transition](../../building-end-to-end/references/task-progress.md). Use complete rows. Other IDs persist. On legacy runs with only totals, reconstruct the full inventory from evidence before replacing the totals.
3. Reread the same run's revision and affected `security.checks` before claiming publication. Reconcile stale revisions with the ledger. Do not invent task or stage transitions. Invalidate stale proof with `PENDING` when inputs change. Keep unresolved findings in view until a recheck. Never infer success from refreshing the page.
4. Use short human titles and summaries in the project language, plus `titleEn` and `summaryEn` when available. For a gap or issue explain its effect on release and the next step. Only `FINDINGS` carries an array of confirmed findings with `title` and optionally `titleEn`. Keep raw logs, paths containing personal data, tokens, cookies and internal IDs out of visible copy.
5. Keep a confirmed issue on its original row until fresh proof resolves it. If a recheck cannot run, report the remaining issue and the new limitation in its summary. Record the failed attempt in the ledger. Do not clear findings with `PENDING` or `NOT_RUN`.

| Report status | Dashboard | Required detail |
| --- | --- | --- |
| `PENDING` | `PENDING` | Selected and awaiting proof |
| `PASS` | `PASS` | What the evidence demonstrated |
| `FINDINGS` | `FAIL` | Scope and one redacted entry per confirmed issue |
| `REVIEW_NEEDED` | `BLOCKED` | What needs confirmation and why |
| `NOT_RUN` | `BLOCKED` | Missing capability, failed check or absent current evidence |

`requiredForRelease` defaults to true for a new row. Use false only for explicitly supplementary coverage or a non-blocking observation outside required controls. A confirmed release blocker must be marked required. Required checks cannot be downgraded by a progress update. An incomplete required row withdraws stale success. Only the controller can restore readiness after verification.

Example of the original security fields. For versioned projects, add the current `projectId` and, after proposal, `planRef` at the event root. For PASS use the exact plan ID and title and include the verified `candidateRevision` at the event root per the [project protocol](../../orchestrating-subagent-work/references/approved-project-plan.md).

```json
{"runId":"catalog","expectedRevision":4,"securityChecks":[
  {"id":"S-01","title":"Права доступа в Node.js","titleEn":"Access controls in Node.js","status":"PASS","summary":"Проверка подтвердила, что гость не получает закрытые записи.","summaryEn":"The check confirmed that guests cannot read private records."},
  {"id":"S-02","title":"Зависимости Python","titleEn":"Python dependencies","status":"NOT_RUN","summary":"Нет отчёта по текущим версиям библиотек. Нужна повторная проверка в CI.","summaryEn":"No report covers the current library versions. Rerun the dependency check in CI."}
]}
```

## WordPress comment example

Use the [sample security event](../assets/wordpress-comments-example.json) as a format reference only. Substitute the actual run, current revision, allocated IDs, policy and matching evidence. Here, closed intake coexists with a public legacy item. The search report is supplementary. Keep the finding until current guest evidence confirms removal.

## Mixed project example

The [six-row example](../assets/mixed-project-example.json) is synthetic. Use the actual run ID, revision, project language, stable IDs and verified results. Never publish the example as evidence.

| Row | Ledger scope in this example | Decision |
| --- | --- | --- |
| S-01 | Browser 3 and API 3 for the same rendered profile fields | One scoped pass for the shared proof. |
| S-02 | Python 3 and API 1 on the orders endpoint | The cross-owner read is one confirmed finding. Fix access at the producer and recheck the legitimate and denied cases. |
| S-03 | BaaS 4 and databases 4 under the application role | Administrator evidence cannot establish tenant isolation. Obtain the missing role-specific report. |
| S-04 | AI applications 6 and 12 for one delegated send | Conflicting current records need reconciliation. A model response alone cannot prove the execution outcome. |
| S-05 | Node 14 for worker dependencies | The worker inventory is independent of the Python service. |
| S-06 | Infrastructure 14, supplementary for this release | The missing optional report alone cannot prevent release. |

On a successful S-02 recheck send a complete replacement for S-02 with fresh summaries and no findings. S-03 and S-04 still require evidence. Preserve their distinct reasons in both languages even though the dashboard maps both to `BLOCKED`. Resolving all required rows allows the controller to reconsider readiness. It never completes the project on its own.
