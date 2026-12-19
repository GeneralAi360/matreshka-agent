# Review checklist and severity guide

## Validate the package

Confirm before substantive review:

- task goal and acceptance criteria are explicit;
- allowed and non-goal scope are known;
- baseline and current state identify the exact diff;
- all task-owned untracked files are included;
- implementer evidence identifies commands, exit codes, counts, and state;
- pre-existing dirty files and failures are separated;
- the review environment is technically read-only or protected by immutable artifacts and integrity checks.

Return `REVIEW_BLOCKED` when missing information could materially change the decision.

## Review by risk, not by checklist volume

### Anthropic PR Review Toolkit

Use these checks in the initial independent review of an implemented change, once the scoped diff and the implementer's evidence are available. A local diff is sufficient. Use the same checks for an explicitly requested review of an existing PR.

| Toolkit profile | When to apply | Evidence to inspect |
| --- | --- | --- |
| `code-reviewer` | Any code change | Trace intended behavior, affected callers and repository rules. Flag concrete regressions with a location and impact. |
| `silent-failure-hunter` | Error handling, fallback, retries, async work or state handoffs change | Follow errors through to the caller and any visible status. Check for false success, stale state, discarded errors and unreported partial writes. |
| `pr-test-analyzer` | Behavior, contracts or tests change | Connect assertions to observable acceptance criteria. Check whether failure, edge and regression cases would fail if the behavior were broken. For a dashboard handoff, check the resulting visible status as well as the state writer. |
| `type-design-analyzer` | Types, schemas or data boundaries change | Check whether types and runtime validation enforce the same invariants, including invalid or missing input and compatibility with existing callers. |
| `comment-analyzer` | Comments, docstrings or API contracts change | Compare the stated guarantees and examples with the current code and observable behavior. |
| `code-simplifier` | The implementation already meets acceptance and contains material complexity in scope | Record a read-only suggestion with a concrete maintenance impact. If a simplification is authorized and implemented, review and verify the resulting diff. |

The assigned Matreshka reviewer can perform every listed check in Codex. When Claude Code exposes an already installed Toolkit reviewer, the controller may route a matching read-only check directly within the existing reviewer budget if the host can enforce the same scope, permissions and isolation. Keep the bundled checklist as the default in other hosts. Record the method actually used and consolidate the evidence into the ordinary review decision. Keep the focused re-review limited to confirmed findings, the fix diff and covering evidence.

[Anthropic PR Review Toolkit documentation](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/pr-review-toolkit)

### Specification and behavior

- Map each acceptance criterion to code and evidence.
- Check boundary inputs, outputs, error states, defaults, and compatibility.
- Look for behavior that passes the focused example but violates the broader contract.
- Confirm non-goals remain untouched.
- For user-facing work, confirm product copy uses the resolved product UI locale/terminology rather than silently inheriting framework/example English.

### Security and isolation

Cross-check the [mandatory security baseline](../../checking-release-security/SKILL.md#mandatory-baseline) against all affected components in the scoped diff. Identify missed controls, silently skipped checks and tests that would still pass if access were wrongly allowed. Keep approval of the scoped review separate from the verifier's current release evidence.

- Verify authentication and authorization at the authoritative boundary.
- Reconcile the [component selection table](../../checking-release-security/references/stack-profiles.md#select-the-relevant-guides) with actual callers, runtime roles, services and artifacts. Check the relevant guide rows against assertions for both allowed behavior and denied effects. Report uncovered consumers and mismatched evidence.
- Verify tenant or organization identity cannot be selected by untrusted input when a trusted source should control it.
- Trace sensitive values through logs, errors, reports, caches, and provider payloads.
- Check validation before side effects.
- For [WordPress comments](../../checking-release-security/references/wordpress-comments.md), check server enforcement on both old and new content, moderation, guest visibility across channels and preservation of permitted reviews. Hiding the form cannot establish closure.
- Check least privilege, deny-by-default behavior, and failure paths.
- Inspect secret references without requesting or reproducing secret values.
- For every selected `S-xx`, inspect the implementation boundary **and** the planned negative proof; functional green alone cannot satisfy a security row.

### Five automatic hardening families

When the specification marks one of these families `REQUIRED`, treat the corresponding invariant as a first-class security review concern. If the trigger is visibly present but the specification marked the family `N/A` without a valid reason, raise a specification/security finding rather than silently accepting the omission.

#### `S-AUTH-HARDENING`

For password login/recovery or privileged/admin access, check:

- abuse controls cover both attacker source/network and target account/identity dimensions;
- login/recovery errors do not enumerate whether an account exists;
- application-owned password policy follows the accepted minimum/strength/provider policy;
- privileged/admin MFA or explicitly justified stronger equivalent is enforced at the authoritative identity boundary;
- lockout/backoff/recovery does not create an obvious permanent account-denial primitive.

A frontend-only disabled button/countdown is not rate limiting or MFA enforcement.

#### `S-FILE-EXECUTION`

For stored uploads, check:

- actual content/type + size validation occurs at the trusted boundary;
- storage names/keys are generated server-side rather than trusted from user path/filename;
- uploaded content cannot land in an executable application/code directory or equivalent execution surface;
- serving headers/disposition make untrusted active content inert unless an explicit sandboxed active-content design exists;
- path traversal and tenant/storage ownership are enforced.

A `.png` suffix or browser MIME value is not sufficient evidence.

#### `S-ATOMIC-EFFECT`

For balances, credits, promo redemption, inventory, withdrawals, one-time grants, entitlements and similar race-sensitive effects, check:

- an actual datastore-appropriate atomicity primitive exists (transaction/lock/CAS/unique constraint/idempotency or equivalent);
- the operation has authoritative identity/uniqueness semantics;
- duplicate/replay **and concurrent** attempts are covered;
- partial failure/retry cannot multiply the protected effect.

Sequential-only tests are insufficient for a concurrency invariant.

Ordinary local CRUD/settings persistence is not automatically `S-ATOMIC-EFFECT`. Use ordinary correctness/transaction testing unless concurrent/replayed execution can multiply money/value, consume a one-time right, oversell inventory, duplicate a grant/payment/redemption, or create another materially irreversible/multiplicative effect.

#### `S-BAAS-AUTHZ`

For browser/mobile-addressable Supabase/Firebase/Appwrite/equivalent data/storage:

- frontend filtering/hiding is not treated as authorization;
- every touched browser-accessible table/collection/bucket has provider-side deny-by-default ownership policy;
- privileged/service-role credentials remain server-only;
- Supabase/Postgres surfaces have appropriate RLS/policies (or explicitly justified protected equivalent); Firebase surfaces have explicit rules; equivalent providers have equivalent policies;
- unauthenticated, wrong-user and cross-tenant read **and write** negative cases exist.

A public/anon provider key may be intentionally public; the security question is whether the provider-side policies protect the data.

#### `S-PAID-API-BUDGET`

For metered external providers, check:

- per-user and relevant tenant/account quota is enforced server-side;
- a global emergency usage/spend ceiling or equivalent fail-closed circuit breaker exists where application-side metering is possible;
- cost/usage attribution uses authoritative identity, not client-submitted cost/quota state;
- budget reservation/accounting is concurrency-safe;
- exhausted quota/circuit breaker fails safely and emits appropriate operator-visible signal;
- exact money is not fabricated when only usage units are knowable.

Provider billing alerts alone are not an application abuse boundary.

### State and distributed behavior

- Check transaction boundaries and partial failures.
- Check retry safety, idempotency keys, duplicate execution, timeout behavior, and concurrency.
- Check migration ordering, compatibility window, rollback assumptions, and existing data.
- Check persistence ownership and cross-tenant uniqueness.

### Design, anti-slop, and interaction craft

For UI work, review the frozen design identity, task-local `DESIGN_CONTEXT_SET`, and applicable rules from `designing-product-experience/references/anti-slop.md`.

- Confirm the UI keeps a product-specific signature and has not collapsed into a reusable generic AI dashboard/editorial/component-kit template.
- Challenge generic cream/beige editorial, cool blue-charcoal SaaS dark, UI-kit gray/purple, blue-purple/candy gradients, repeated rounded stat cards, pill-everything, kicker + oversized headline stacks, trendy-font swaps, generic all-around shadows/glows, or other familiar defaults when no product-specific rationale exists.
- "Clean", "modern", or "premium" is not proof of a distinct direction.
- Check content-visible-by-default: no text/control can remain missing because an entrance animation/observer/JS reveal failed.
- Check clipping, edge gutters, centering, contrast, mobile overflow, comparison alignment, focus visibility, and controls that look interactive but are dead.

#### Select / dropdown / menu / popover open-state review

Closed trigger state is not enough. For every affected layered primitive that matters to the task, inspect the open/expanded state:

- select/dropdown/menu/combobox/date picker/popover/tooltip/context menu/dialog/sheet;
- trigger-to-surface visual coherence;
- intended width/min-width and wrapping;
- viewport collision/flip behavior;
- portal/z-index layering and clipping;
- scrolling for long content;
- selected/hover/focus/active states;
- keyboard arrows/typeahead/tab/enter/escape as applicable;
- focus return after close;
- touch/mobile behavior;
- theme/reduced-motion behavior.

A native `<select>` is acceptable when native platform appearance is a deliberate product choice. If the surrounding interface is custom-art-directed and the open system popup visibly breaks the design language, raise a design consistency finding rather than approving from the closed field alone.

A control that looks interactive but does not work is a blocking craft/correctness defect, not a style preference.

### Tests and evidence

- Confirm RED failed for the intended missing behavior.
- Confirm GREEN and nearby regressions match the current state.
- Check that tests would fail for plausible broken implementations.
- Reject assertions tied only to private implementation details unless required.
- Identify skipped acceptance criteria and contradictory evidence.
- For selected security families, confirm the negative proof actually attacks the invariant: enumeration/abuse, active upload/path, concurrent duplicate effect, cross-tenant BaaS read/write, or quota/global-budget bypass as applicable.
- For layered UI controls, closed-state screenshots alone cannot prove the component; require open-state browser/interaction evidence when appearance/behavior is acceptance-relevant.

### Maintainability and user impact

- Check repository patterns, public naming, error messages, accessibility, and observability only where relevant.
- Raise complexity only when it creates a concrete correctness, security, design, or support risk.

## Assign severity consistently

### Critical

Use when progression could cause unauthorized access, cross-tenant exposure, secret disclosure, executable untrusted upload, destructive data loss, duplicated money/value effect, payment or production harm, uncontrolled metered-provider spend, or another readily exploitable security failure. State the exploit or failure path and affected asset.

### Important

Use when the task fails an acceptance criterion, introduces a likely regression, violates a public/frozen design contract, lacks necessary error handling, leaves a material security/test gap, materially violates applicable anti-slop/craft invariants, or ships a broken layered/open-state control. State the user-visible or operational consequence.

### Minor

Use for a concrete improvement that is safe to defer and does not violate acceptance/security/design criteria. Do not block approval for Minor-only findings; list them separately.

## Require finding quality

Reject a proposed finding when it lacks a demonstrable location, impact, or relation to the task. Before keeping a finding, ask:

1. What exact behavior or invariant is wrong?
2. What evidence proves it in the reviewed state?
3. What realistic impact follows?
4. Does existing code or evidence contradict the claim?
5. Is the issue task-owned or adjacent?
6. What minimum condition would resolve it without prescribing unnecessary implementation?

## Re-review narrowly

For each confirmed finding, inspect the original location, fix diff, covering test/evidence, and one nearest regression when relevant. Preserve the original severity unless new evidence changes the impact. For UI/open-state findings, re-check the exact rendered state that failed. Do not turn re-review into a fresh whole-diff review.
