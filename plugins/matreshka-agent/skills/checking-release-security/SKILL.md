---
name: checking-release-security
description: Run a read-only defensive security check of a repository or supplied local site copy. Use when the user asks for a release security scan, leaked-secret or dependency checks, or an offline check for malware or unexpected file changes. Offer this check at the Matreshka release handoff. Use the normal code-review workflow for ordinary pull request review.
---

# Check release security

## Release handoff

Offer this skill after implementation, independent review and required verification for the release scope are complete, before merge or deployment. Offer it for a completed change with relevant source, dependency, permission, runtime configuration or release artifact changes. Use the planned release diff or artifact as the scope. Present the same offer in the final local handoff when no merge, pull request or deployment has been requested.

Offer once per reviewed release state. Preserve the decision and reviewed state in the existing handoff or session checkpoint when writable. Suppress a repeated offer on resume for that state and reconsider it if the release scope changes materially. Run immediately if the user requested this check or the accepted plan already authorizes it. Apply the required security verification from the original plan throughout development. An optional offer alone leaves the approved workflow free to continue.

## Confirm scope and available tools

1. Identify the repository and commit/diff, or the exact local copy supplied by the user. Note the stack and files included. Use an approved base/head range for change checks. Review older Git history only when that scope was requested or already authorized.
2. Use the applicable existing repository checks, installed tools with trusted configuration, or fresh evidence from the approved CI job for the same state. Confirm that the tool covers the target language and files. Choose only necessary checks.
3. Read source and artifacts passively. Use offline analysis or a separately authorized advisory/signature data source. Keep source, dependencies and work data local unless the user explicitly authorized the destination. Open a local site copy as data. Do not start the application, load its runtime, run project scripts, install scanners or dependencies, test exploits, probe live services, modify files being reviewed, or publish reports remotely.
4. Check the trusted configuration and capabilities before running analysis. Prefer a scanner that needs no build or imports from the project. For CodeQL, use matching results from an authorized workflow or an available trusted analysis path that does not require executing project code. A missing tool, current local advisory or signature data, or access yields `NOT_RUN` with the specific reason.

## Choose checks for the target

| Check | When it applies | Tool or evidence |
| --- | --- | --- |
| Vulnerabilities in source | Application code or public/privileged interfaces changed | [CodeQL](https://github.com/github/codeql) for its supported languages or [Semgrep](https://github.com/semgrep/semgrep) with trusted local rules. For PHP use [Psalm security analysis](https://psalm.dev/docs/security_analysis/). Use relevant [WordPress Coding Standards](https://github.com/WordPress/WordPress-Coding-Standards) for custom themes and plugins. |
| Exposed secrets | Code, configuration or an approved Git range could contain credentials | [Gitleaks](https://github.com/gitleaks/gitleaks) with redacted output. Record paths and finding types. Never display values or verify credentials by trying them. |
| Dependencies | Manifests, lockfiles or a release dependency inventory are in scope | [OSV-Scanner](https://github.com/google/osv-scanner) for known advisories against observed versions. Use [OpenSSF Malicious Packages](https://github.com/ossf/malicious-packages) when checking known malicious packages. Record the advisory source and its freshness. |
| Unexpected file changes | An existing WordPress site copy or release bundle is in scope | Compare files to trusted release versions or published [WordPress checksums](https://github.com/wp-cli/checksum-command). Use a verified baseline for custom and commercial code. A difference calls for review of that file. |
| Signs of malware | The user supplied a local site copy or release artifact for this purpose | [Wordfence CLI](https://github.com/wordfence/wordfence-cli) for WordPress/PHP or [YARA-X](https://github.com/VirusTotal/yara-x) with vetted signatures. Scan the copy as data. Report signatures and paths without deleting or quarantining files. |

## Report and hand off

Record the exact state, scope, method, tool/signature/advisory versions or dates, and status for each check. Use `PASS` for a completed check with no outstanding findings or matches in its scope, `FINDINGS` for confirmed issues, `REVIEW_NEEDED` for unconfirmed matches that still require assessment, and `NOT_RUN` with a reason when evidence is missing or the check failed to run. For each confirmed issue give a redacted location, impact, severity and recommended remediation. Scope any clearance to the evidence collected.

Give the controller the redacted results in the run's ledger or inline. With run-state write authority it can project selected checks to the existing `security.checks` section of the [dashboard](../building-end-to-end/references/run-observability.md#security-results-in-the-dashboard). Reuse existing check IDs. Map `FINDINGS` to `FAIL` with confirmed findings, and `NOT_RUN` or `REVIEW_NEEDED` to `BLOCKED` with a reason. An offered check waiting for authorization remains pending if recorded. Report uncertainty explicitly and never substitute a green result for unconfirmed or unavailable evidence. Confirmed release blockers follow the existing fix and verification workflow.
