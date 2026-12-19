#!/usr/bin/env python3
"""Validate and atomically synchronize a Matreshka dashboard projection.

This helper is intentionally narrower than a runtime/dashboard server:

- it never opens a browser;
- it never starts/stops/kills a process;
- it never binds a port or uses the network;
- it never changes product code, DESIGN.md, Git, or remote state.

For versioned runs it also persists controller events and recovery state in
private plan-ledger.json and archives earlier versions in plan-vN.json.
The --check-plan command only reads the run.

It validates ``dashboard-state.js``, enforces deterministic projection
invariants, atomically rewrites the normalized state, and embeds the same
current snapshot into ``dashboard.html``. Invalid events cannot replace the
last usable dashboard. On a plain refresh, a missing source instead publishes
a blocked view while preserving the original sealed record.

Usage from a resolved Matreshka package path::

    python3 -B <plugin-root>/scripts/sync_run_state.py \
      .matreshka/runs/<run-id>

The command itself still requires the run-state write/local-command authority
already granted to the controller.  It grants no authority of its own.
"""

from __future__ import annotations

from contextlib import closing
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

import project_plan

STATE_FILE = "dashboard-state.js"
HTML_FILE = "dashboard.html"
SNAPSHOT_START = "/*MATRESHKA_SNAPSHOT_START*/"
SNAPSHOT_END = "/*MATRESHKA_SNAPSHOT_END*/"
SUMMARY_START = "<!--MATRESHKA_SUMMARY_START-->"
SUMMARY_END = "<!--MATRESHKA_SUMMARY_END-->"
ASSIGNMENT = "window.MATRESHKA_RUN_STATE"
SNAPSHOT_ASSIGNMENT = "window.MATRESHKA_RUN_STATE_SNAPSHOT"

TEMPLATE = (Path(__file__).resolve().parent.parent / "skills" / "building-end-to-end"
            / "assets" / "dashboard-template.html")
# Fingerprints of the unmodified legacy templates outside the two generated blocks.
LEGACY_LAYOUTS = {
    "314894a89783f8ca8aaff44ff5e86ce8fb8cc6e61ef92f9438885728f8babc2b",
    "ac60bfd2780a1a32f16ed61140b8d67c5d05a47906abfbe587c1ab2dc4514ba8",
    "53ad12d921ac79fdf1090a5bc36a2377e7d9872f48d84282c9d486771175a64f",
    "ad36bb6ee299145e0f7e8d8a62e288270b1d7de913a88a4779484687f442b508",
    "3c1c75058be7440bdb0b3570d859bd1a820dff40c252a3130975641482056eaa",
    "30b23c465c6a1565e816b38006638c2cbf4c212e63ed09fb5c83f68c3db66df2",
    "e5f1ac6e344d28dc9163e4e121ac64780979376449e3a9b7af475dc5e6630eef",
    "c0b17c400a9de16741b766949259fcf2c4d3a92840f82969448597218193d376",
    "7b0d4b5ff0c857616e389c34b3c51e37a1c6c2467a65c5a878e3effe6b8d41de",
    "42af85770df266ba5a3946b8f6f727e39d29fd6efe74e479b2f881438cd59b1c",
    "c713d6c01c8cbb35ee461b9273a71890816f983c27891ca123d5f17e04208fce",
    "ebf1b9e4ece6ce9bd484a73527d9bb9541a4c57c0b9a2efa5c09922555490764",
    "1690a7025fcec526c1f19d000a2a74ddffef687fc68584f193ef3811be310eeb",
}

DEFAULT_STAGE_ORDER = [
    "source",
    "g1",
    "spec",
    "g2",
    "plan",
    "implementation",
    "review",
    "technical",
    "g4",
    "finish",
]

ACTIVE = {"ACTIVE", "IN_PROGRESS"}
PENDING = {"PENDING", "NOT_STARTED"}
TERMINAL = {
    "PASS",
    "COMPLETE",
    "VERIFIED",
    "APPROVED",
    "PARTIAL",
    "PARTIALLY_VERIFIED",
    "FAILED",
    "FAIL",
    "BLOCKED",
    "HANDOFF_REQUIRED",
    "NOT_RUN",
    "NOT_APPLICABLE",
    "SKIPPED",
}
KNOWN = ACTIVE | PENDING | TERMINAL


class StateError(ValueError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def atomic_write(path: Path, text: str) -> None:
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def load_state(path: Path) -> tuple[str, dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc

    marker = re.search(r"window\.MATRESHKA_RUN_STATE\s*=", text)
    if not marker:
        raise StateError(f"{path}: missing {ASSIGNMENT} assignment")
    prefix = text[: marker.start()]
    body = text[marker.end() :].strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise StateError(
            f"{path}: invalid state JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    if not isinstance(payload, dict):
        raise StateError(f"{path}: state must be a JSON object")
    return prefix, payload


def allowed_pairs(state: dict[str, Any]) -> set[frozenset[str]]:
    integrity = state.get("stateIntegrity")
    raw = integrity.get("allowedConcurrentStagePairs", []) if isinstance(integrity, dict) else []
    pairs: set[frozenset[str]] = set()
    if not isinstance(raw, list):
        raise StateError("stateIntegrity.allowedConcurrentStagePairs must be a list")
    for item in raw:
        if not isinstance(item, list) or len(item) != 2 or not all(isinstance(v, str) for v in item):
            raise StateError("every allowedConcurrentStagePairs entry must be [stageA, stageB]")
        pairs.add(frozenset(item))
    return pairs


def nearest_later_started(
    stage_id: str,
    stages_by_id: dict[str, dict[str, Any]],
    order: list[str],
) -> str | None:
    try:
        start = order.index(stage_id)
    except ValueError:
        return None
    candidates: list[tuple[datetime, str]] = []
    for later_id in order[start + 1 :]:
        later = stages_by_id.get(later_id)
        if not later:
            continue
        value = later.get("startedAt")
        parsed = parse_iso(value)
        if parsed:
            candidates.append((parsed, value))
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1] if candidates else None


SECURITY_OUTCOMES = {
    "PASS": ("Замечаний нет", "status-good"),
    "FAIL": ("Есть замечания", "status-bad"),
    "BLOCKED": ("Не удалось проверить", "status-warn"),
    "PENDING": ("Ожидает проверки", "status-warn"),
}


def validate_result_text(record: dict[str, Any], key: str) -> None:
    fields = [key, key + "En"] if key + "En" in record else [key]
    for field in fields:
        text = record.get(field)
        if not isinstance(text, str) or not text.strip() or len(text) > 500 or text.splitlines() != [text]:
            raise StateError(f"security {field} requires a short single-line description")


def normalize_security(security: dict[str, Any]) -> None:
    if not isinstance(security, dict):
        raise StateError("security must be an object")
    checks = security.get("checks", [])
    if not isinstance(checks, list):
        raise StateError("security.checks must be a list")
    if not checks:
        for key in ("required", "proved", "blocked"):
            value = security.get(key, 0)
            if type(value) is not int or not 0 <= value < 2**53:
                raise StateError(f"invalid security count {key}")
        return  # Older runs may only have aggregate proof counts.
    seen = set()
    for check in checks:
        if not isinstance(check, dict):
            raise StateError("invalid security check")
        check_id = check.get("id")
        if not isinstance(check_id, str) or not check_id.strip() or check_id in seen:
            raise StateError("security check requires a unique ID")
        seen.add(check_id)
        status = check.get("status")
        if not isinstance(status, str) or status not in SECURITY_OUTCOMES:
            raise StateError("unknown security check status")
        findings = check.get("findings", [])
        if not isinstance(findings, list) or bool(findings) != (status == "FAIL"):
            raise StateError("only a failed check can have findings and must list them")
        if check.keys() - {"id", "title", "titleEn", "status", "summary", "summaryEn", "findings", "requiredForRelease"}:
            raise StateError("unrecognized fields in security check")
        if not isinstance(check.get("requiredForRelease", True), bool):
            raise StateError("requiredForRelease must be a boolean")
        validate_result_text(check, "title")
        if status != "PENDING" or "summary" in check or "summaryEn" in check:
            validate_result_text(check, "summary")
        for finding in findings:
            if not isinstance(finding, dict) or finding.keys() - {"title", "titleEn"}:
                raise StateError("invalid security finding")
            validate_result_text(finding, "title")
    if security.get("status") == "NOT_APPLICABLE":
        raise StateError("applicable security checks conflict with NOT_APPLICABLE")
    security.update(required=len(checks), proved=sum(c["status"] == "PASS" for c in checks),
                    blocked=sum(c["status"] == "BLOCKED" for c in checks))


def incomplete_security(state: dict[str, Any]) -> bool:
    return any(row.get("requiredForRelease", True) and row["status"] != "PASS"
               for row in (state.get("security") or {}).get("checks", []))


def apply_security_checks(state: dict[str, Any], changes: Any) -> None:
    """Replace complete redacted rows by ID. Do not inherit stale findings or proof."""
    if not isinstance(changes, list) or not changes or not all(isinstance(row, dict) for row in changes):
        raise StateError("securityChecks requires a nonempty list of check records")
    security = state.setdefault("security", {})
    normalize_security(security)
    existing = {row["id"]: row for row in security.get("checks", [])}
    if not existing and security.get("required", 0) > len(changes):
        raise StateError("reconcile the full legacy security inventory before publishing details")
    outcomes = {"FINDINGS": "FAIL", "NOT_RUN": "BLOCKED", "REVIEW_NEEDED": "BLOCKED"}
    rows = []
    for change in changes:
        status = change.get("status")
        if not isinstance(status, str):
            raise StateError("missing security check status")
        rows.append({**change, "status": outcomes.get(status, status)})
    normalize_security({"checks": rows})
    for row in rows:
        previous = existing.get(row["id"])
        if previous:
            if previous["status"] == "FAIL" and row["status"] in {"PENDING", "BLOCKED"}:
                raise StateError("retain confirmed findings until a completed recheck")
            required = previous.get("requiredForRelease", True)
            if required and not row.get("requiredForRelease", True):
                raise StateError("cannot silently downgrade a required security check")
            row.setdefault("requiredForRelease", required)
        existing[row["id"]] = row
    if security.get("status") == "NOT_APPLICABLE":
        security.pop("status")
    security["checks"] = list(existing.values())
    normalize_security(security)
    if incomplete_security(state):
        # Withdraw stale success. Only the controller can affirm readiness again.
        for field in ("deliveryStatus", "verification"):
            if state.get(field) in ("COMPLETE", "PASS", "VERIFIED", "APPROVED"):
                state[field] = "PARTIALLY_VERIFIED"


def normalize_and_validate(state: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return normalized projection or raise without mutating caller state.

    The helper may derive only *mechanical* facts.  It can fill a missing
    ``finishedAt`` for a stage that is already semantically terminal, using the
    next stage's exact ``startedAt`` (or the run's exact finished timestamp).
    It never upgrades ACTIVE/PARTIAL/BLOCKED/etc. to PASS.
    """

    data = json.loads(json.dumps(state))
    warnings: list[str] = []

    order = data.get("stageOrder", DEFAULT_STAGE_ORDER)
    if not isinstance(order, list) or not order or not all(isinstance(v, str) and v for v in order):
        raise StateError("stageOrder must be a non-empty list of stage IDs")
    if len(order) != len(set(order)):
        raise StateError("stageOrder contains duplicate stage IDs")

    stages = data.get("stages", [])
    if not isinstance(stages, list):
        raise StateError("stages must be a list")

    by_id: dict[str, dict[str, Any]] = {}
    for index, stage in enumerate(stages):
        if not isinstance(stage, dict):
            raise StateError(f"stages[{index}] must be an object")
        stage_id = stage.get("id")
        if not isinstance(stage_id, str) or not stage_id:
            raise StateError(f"stages[{index}] is missing a string id")
        if stage_id in by_id:
            raise StateError(f"duplicate stage id: {stage_id}")
        by_id[stage_id] = stage
        status = str(stage.get("status", "PENDING")).upper()
        if status not in KNOWN:
            raise StateError(f"stage {stage_id}: unknown status {status!r}")
        stage["status"] = status
        if stage_id not in order:
            warnings.append(f"stage {stage_id} is not declared in stageOrder")

    clarification = data.get("clarifications")
    if clarification is not None:
        if not isinstance(clarification, dict):
            raise StateError("clarifications must be a count pair")
        answered, total = clarification.get("answered"), clarification.get("total")
        if type(answered) is not int or type(total) is not int or not 0 <= answered <= total <= 2**53-1:
            raise StateError("clarifications require 0 <= answered <= total")

    version = data.get("skillUpdate")
    if version is not None:
        if not isinstance(version, dict) or version.get("status") not in {"UNKNOWN", "CURRENT", "AVAILABLE"}:
            raise StateError("invalid skill update status")
        if version["status"] != "UNKNOWN":
            installed, upstream = version.get("installedRevision"), version.get("upstreamRevision")
            valid_refs = all(isinstance(ref, str) and re.fullmatch(r"[0-9a-f]{40}", ref) for ref in (installed, upstream))
            if not valid_refs or not parse_iso(version.get("checkedAt")):
                raise StateError("skill update requires verified revision metadata")
            if version["status"] == "CURRENT" and installed != upstream:
                raise StateError("CURRENT requires matching revisions")
            if version["status"] == "AVAILABLE" and (installed == upstream or version.get("relation") != "behind"):
                raise StateError("AVAILABLE requires confirmed upstream ancestry")

    activity = data.get("stageActivity", [])
    if not isinstance(activity, list):
        raise StateError("stageActivity requires a list")
    seen = set()
    for row in activity:
        if not isinstance(row, dict) or not isinstance(row.get("stageId"), str):
            raise StateError("stageActivity requires a stage ID")
        sid = row["stageId"]
        if sid in seen or sid not in set(order) | set(by_id):
            raise StateError("unknown or duplicate activity stage")
        seen.add(sid)
        value = row.get("observedTokens")
        if value is not None and (type(value) is not int or not 0 <= value < 2**53):
            raise StateError("invalid observed token count")
        skills = row.get("skills", [])
        if not isinstance(skills, list) or any(not isinstance(v, dict) or not isinstance(v.get("name"), str)
                or not v["name"].strip() or type(v.get("uses")) is not int or v["uses"] < 1 for v in skills):
            raise StateError("invalid recorded skill")
        row.update(observedTokens=value, skills=skills)
        for skill in skills:
            label = SKILL_TITLES.get(skill["name"].split(":")[-1])
            if label:
                skill["title"] = label
    requirements = data.get("requirements") or {}
    if not isinstance(requirements, dict) or not isinstance(requirements.get("items", []), list):
        raise StateError("requirements must contain a list of items")
    for item in requirements.get("items", []):
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("title", "status")):
            raise StateError("invalid requirement item")

    if data.get("security") is not None:
        normalize_security(data["security"])
        if incomplete_security(data) and (data.get("deliveryStatus") == "COMPLETE"
                                         or data.get("verification") in ("COMPLETE", "PASS", "VERIFIED", "APPROVED")):
            raise StateError("delivery and verification require all mandatory security checks to pass")

    waiting = data.get("waitingForUser")
    if waiting is not None and (not isinstance(waiting, dict) or not isinstance(waiting.get("question"), str)
                                or not waiting["question"].strip()):
        raise StateError("waitingForUser requires a question")
    # Catch contradictory completion claims before replacing the last valid view.
    # The controller still owns the evidence and decides whether to close the run.
    if data.get("deliveryStatus") == "COMPLETE":
        if waiting:
            raise StateError("COMPLETE conflicts with a pending user decision")
        passed = {"PASS", "VERIFIED", "APPROVED", "COMPLETE"}
        for key in ("verification", "blindAcceptance"):
            if not isinstance(data.get(key), str) or data[key] not in passed:
                raise StateError(f"COMPLETE requires successful {key}")
        for gate in ("g1", "g2", "g4"):
            if by_id.get(gate, {}).get("status") not in passed:
                raise StateError(f"COMPLETE requires successful {gate}")
        if not any(by_id.get(gate, {}).get("status") in passed for gate in ("plan", "g3")):
            raise StateError("COMPLETE requires successful plan/G3")
        for stage in stages:
            if stage["id"] != "finish" and stage["status"] not in passed | {"SKIPPED", "NOT_APPLICABLE"}:
                raise StateError("COMPLETE conflicts with an unfinished stage")
        tasks = data.get("tasks", [])
        if not isinstance(tasks, list) or any(
            not isinstance(t, dict) or not isinstance(t.get("status"), str)
            or t["status"] not in passed | {"SKIPPED", "NOT_APPLICABLE"}
            for t in tasks
        ):
            raise StateError("COMPLETE conflicts with unfinished tasks")

    concurrency = allowed_pairs(data)
    active = [stage for stage in stages if stage.get("status") in ACTIVE]
    if len(active) > 1:
        active_ids = [str(stage["id"]) for stage in active]
        for i, left in enumerate(active_ids):
            for right in active_ids[i + 1 :]:
                if frozenset((left, right)) not in concurrency:
                    raise StateError(
                        "concurrent active stages are not allowed: " + ", ".join(active_ids)
                    )

    rank = {stage_id: index for index, stage_id in enumerate(order)}
    progressed = {
        stage_id
        for stage_id, stage in by_id.items()
        if stage.get("status") not in PENDING or stage.get("startedAt")
    }
    for stage in active:
        stage_id = str(stage["id"])
        if not parse_iso(stage.get("startedAt")):
            raise StateError(f"active stage {stage_id} has no valid startedAt")
        if stage_id not in rank:
            continue
        later = [sid for sid in progressed if sid in rank and rank[sid] > rank[stage_id]]
        for later_id in later:
            if frozenset((stage_id, later_id)) not in concurrency:
                raise StateError(
                    f"stage invariant violated: {stage_id} is still active after {later_id} started"
                )

    run_finished = None
    timing = data.get("timing")
    if isinstance(timing, dict):
        run_finished = timing.get("finishedAt")

    for stage_id in order:
        stage = by_id.get(stage_id)
        if not stage or stage.get("status") not in TERMINAL:
            continue
        started = parse_iso(stage.get("startedAt"))
        finished_value = stage.get("finishedAt")
        finished = parse_iso(finished_value)
        if finished_value and not finished:
            raise StateError(f"stage {stage_id}: invalid finishedAt")
        if not finished:
            inferred = nearest_later_started(stage_id, by_id, order) or run_finished
            if inferred and parse_iso(inferred):
                stage["finishedAt"] = inferred
                finished = parse_iso(inferred)
                warnings.append(f"filled {stage_id}.finishedAt from exact later transition")
        if started and finished and finished < started:
            raise StateError(f"stage {stage_id}: finishedAt precedes startedAt")

    integrity = data.get("stateIntegrity")
    if not isinstance(integrity, dict):
        integrity = {}
        data["stateIntegrity"] = integrity
    integrity.setdefault("allowedConcurrentStagePairs", [])
    stamp = now_iso()
    integrity["status"] = "PARTIAL" if warnings else "PASS"
    integrity["findingsCount"] = len(warnings)
    integrity["lastSyncedAt"] = stamp
    integrity["snapshotUpdatedAt"] = stamp
    integrity["normalizations"] = warnings[:8]
    integrity["source"] = "sync_run_state.py"
    return data, warnings


def render_state(prefix: str, state: dict[str, Any]) -> str:
    clean_prefix = prefix.rstrip() + "\n" if prefix.strip() else ""
    return clean_prefix + f"{ASSIGNMENT} = " + json.dumps(
        state, ensure_ascii=False, indent=2, sort_keys=False
    ) + ";\n"


SKILL_TITLES = {
    "checking-release-security": "Проверка безопасности",
    "building-end-to-end": "Ведение проекта", "debugging-systematically": "Поиск причины ошибки",
    "designing-product-experience": "Проектирование интерфейса", "finishing-development-work": "Передача результата",
    "implementing-with-tests": "Разработка с тестами", "orchestrating-subagent-work": "Координация исполнителей",
    "planning-software-work": "Планирование разработки", "reviewing-agent-work": "Проверка реализации",
    "specifying-software-work": "Подготовка спецификации", "verifying-development-work": "Проверка результата",
    "writing-portable-agent-prompt": "Инструкции для агента",
}

STAGE_NAMES = {"source": "Задача", "g1": "Уточнения", "spec": "Описание", "g2": "Сверка",
               "plan": "План", "g3": "План", "implementation": "Разработка", "review": "Ревью",
               "technical": "Тестирование", "g4": "Приёмка", "finish": "Передача"}


def phase(status):
    if status in ACTIVE:
        return "doing", "В работе"
    if status in {"PASS", "COMPLETE", "APPROVED", "VERIFIED"}:
        return "done", "Готово"
    if status in {"SKIPPED", "NOT_APPLICABLE"}:
        return "skipped", "Пропущено" if status == "SKIPPED" else "Не требуется"
    if status in {"PARTIAL", "PARTIALLY_VERIFIED"}:
        return "some", "Частично"
    if status in {"FAILED", "FAIL", "BLOCKED", "HANDOFF_REQUIRED"}:
        return "stopped", {"FAILED": "Ошибка", "FAIL": "Ошибка", "BLOCKED": "Заблокировано",
                            "HANDOFF_REQUIRED": "Нужна передача"}[status]
    return "ahead", "Не запускалось" if status == "NOT_RUN" else "Впереди"


def bilingual(ru, en):
    if ru == en:
        return escape(str(ru))
    return (f'<span class="ru-copy" lang="ru">{escape(str(ru))}</span>'
            f'<span class="en-copy" lang="en">{escape(str(en))}</span>')


def render_summary(state: dict[str, Any]) -> str:
    """Render an offline, script-independent dashboard using the same UI catalog."""
    from urllib.parse import quote
    source = TEMPLATE.read_text(encoding="utf-8")
    marker = '<script type="application/json" id="dashboard-en">'
    catalog = json.loads(source.split(marker, 1)[1].split("</script>", 1)[0])

    diagnostics = json.loads(source.split('<script type="application/json" id="visual-diagnostics">', 1)[1].split("</script>", 1)[0])

    def label(key):
        return bilingual(key, catalog.get(key, key))

    def field(row, key, fallback=""):
        value = row.get(key)
        if not value:
            return label(fallback)
        return bilingual(value, row.get(key + "En") or value)

    view = state.get("projectPlan") or {}
    audit_state = ("Аудит завершён с замечаниями" if (view.get("longevity") or {}).get("status") == "GAP"
                   else "Аудит приостановлен")

    def saved_plan(view):
        if not view:
            return ""
        plan = view["plan"]
        status_names = {"STALE": "Нужен новый план", "WAITING": "Ждём согласования", "APPROVED": "План согласован",
                        "REWORK": "Нужны исправления", "MATCHED": "Сверка пройдена", "AUDITED": "Аудит выполнен",
                        "AUDIT_BLOCKED": audit_state, "BLOCKED": "Нужно восстановить файлы", "CANCELLED": "Отменено"}

        def artifacts(row):
            return "".join('<details class="evidence"><summary>' + label("Открыть доказательство") +
                           ' · ' + escape(file["file"]) + '</summary><pre>' + escape(file["text"]) +
                           '</pre></details>' for file in row.get("evidence", []))

        def entry(unit, index, name):
            actual = view["results"].get(unit.get("id", "project"), {})
            status = actual.get("status", "PENDING")
            detail = status_names.get(status, phase(status)[1])
            title = field(unit, "title") if index else ""
            demo = unit.get("demo", {})
            path = ("click", "see") if unit.get("kind") == "ui" else ("input", "action", "output")
            directions = " → ".join(escape(demo[k]) for k in path if k in demo)
            rows = [("План", field(unit, "expected")), ("Факт", field(actual, "actual", "Ещё нет результата")),
                    ("Как принять", field(unit, "accept")), ("Чем подтвердить", field(unit, "proof"))]
            if directions:
                rows += [("Что сделать", field(unit, "work")), ("Как повторить", directions)]
            items = "".join('<p><span class="plan-key">' + label(k) + '</span>' + value + '</p>' for k, value in rows)
            observations = ""
            for check in view.get("visual", []):
                if check["phase"] != unit.get("id"):
                    continue
                route = check["route"]
                scenario = {"form": "Форма", "navigation": "Навигация", "mobile": "Мобильный вид"}[check["scenario"]]
                path_label = (label("Напрямую") if route == "DIRECT" else
                              label("Подключение не выбрано") if route == "NONE" else "Proxys.io · " + escape(route))
                result = {"PASS": "Пройдено", "FAIL": "Не пройдено"}.get(check["status"], "Не проверено")
                stage = diagnostics["stages"].get(check.get("stage"))
                reason = diagnostics["reasons"].get(check["reason"])
                diagnosis = [path_label]
                if stage:
                    diagnosis.append(label(stage))
                if reason and label(reason) != path_label:
                    diagnosis.append(label(reason))
                if "requests" in check:
                    diagnosis.append(label("Запросы к стенду") + " " + escape(str(check["requests"])))
                observations += ('<article class="browser-observation"><strong>' + label("Проверка интерфейса") +
                    ' · ' + label(scenario) + ' · ' + label(result) + '</strong><p>' + " · ".join(diagnosis) + ' · ' +
                    escape(check["revision"][:10]) + '</p>' + artifacts(check) +
                    '<details><summary>' + label("Повторить") + '</summary><p>' +
                    label("Как подключиться: Proxys.io (какой сохранённый профиль) или напрямую?") + '</p><p>' +
                    label("Передайте агенту команду «Проверь интерфейс в браузере» и новый выбор для этой попытки. До ответа браузер не запускается.") +
                    '</p></details></article>')
            phases = "".join(entry(p, n, "Фаза") for n, p in enumerate(unit.get("phases", []), 1))
            return (f'<details open class="card"><summary>{label(name)} {index} <strong>{title}</strong>'
                    f'{label(detail)}</summary><div class="plan-fields">{items}</div>'
                    + artifacts(actual) + observations + phases + '</details>')

        head = label("Версия плана") + ' v' + str(plan["version"]) + ' · ' + label(status_names[view["status"]])
        body = "".join(entry(step, n, "Шаг") for n, step in enumerate(plan["steps"], 1))
        checks = ""
        for k, name in (("comparison", "Сверка с планом"), ("longevity", "Аудит 5+ месяцев")):
            item = view.get(k) or {}
            verdict = {"PASS": "Пройдено", "GAP": "Есть расхождения", "BLOCKED": "Заблокировано"}
            checks += ('<p>' + label(name) + ' · ' + label(verdict.get(item.get("status"), "Ожидает")) +
                       ' ' + field(item, "summary") + '</p>' + artifacts(item))
        return '<section class="project-plan"><strong>' + head + '</strong>' + body + entry(plan["outcome"], "", "Итог проекта") + checks + '</section>'

    def task_heading(task):
        title = field(task, "title")
        ident = task.get("id")
        if not ident:
            return title
        return f'<a href="#task-{quote(str(ident), safe="")}">{title}</a>'

    stages = {x["id"]: x for x in state.get("stages", [])}
    order = list(dict.fromkeys([*state.get("stageOrder", []), *stages]))
    titles, steps, active, blocked = {}, [], [], []
    complete = applicable = 0
    for sid in order:
        stage = stages.get(sid, {})
        title = field(stage, "title", STAGE_NAMES.get(sid, sid))
        titles[sid] = title
        kind, status = phase(stage.get("status")) if stage else ("ahead", "Нет отметки")
        complete += kind == "done"
        applicable += kind != "skipped"
        if kind == "doing":
            active.append(title)
        if kind == "stopped":
            blocked.append(title)
        current = ' aria-current="step"' if kind == "doing" else ""
        duration = stage.get("durationSeconds")
        if duration is None:
            start, end = parse_iso(stage.get("startedAt")), parse_iso(stage.get("finishedAt"))
            if start and end and start.utcoffset() is not None and end.utcoffset() is not None and end >= start:
                duration = (end-start).total_seconds()
        time = f' · {int(duration)} {label("с")}' if isinstance(duration, (float, int)) else ""
        steps.append(f'<li class="{kind}"{current}><i class="node" aria-hidden="true"></i><strong>{title}</strong>'
                     f'<small>{label(status)}{time}</small></li>')
    current = " · ".join(active or blocked)
    if not current:
        current = label("Этап ещё не указан" if not stages or not applicable else
                        "Этапы пройдены" if complete == applicable else "Ожидаем следующий этап")
    pct = int(100 * complete / applicable + .5) if applicable else None
    waiting = state.get("waitingForUser") or {}
    action = field(waiting, "question") if waiting else field(state, "nextAction", "Пока не определён")
    checkpoint = field(state, "lastVerifiedCheckpoint", "Актуального подтверждения пока нет.")
    progress_note = bilingual(f"Пройдено этапов: {complete} из {applicable}", f"Stages complete: {complete} of {applicable}")
    tasks = state.get("tasks", [])
    applicable_tasks = [task for task in tasks if phase(task.get("status"))[0] != "skipped"]
    if applicable_tasks:
        completed_tasks = sum(phase(task.get("status"))[0] == "done" for task in applicable_tasks)
        count = len(applicable_tasks)
        pct = int(100 * completed_tasks / count + .5)
        progress_note = f'{label("Завершено задач")} · {completed_tasks} {label("из")} {count}'
        active_tasks = [task for task in tasks if phase(task.get("status"))[0] in {"doing", "some"}]
        blocked_tasks = [task for task in tasks if phase(task.get("status"))[0] == "stopped"]
        if active_tasks or blocked_tasks:
            current = " · ".join(task_heading(task) for task in active_tasks or blocked_tasks)
        elif completed_tasks == count:
            current = label("Задачи плана завершены")
        elif not active and not blocked:
            current = label("Ожидаем следующую задачу")
    elif not stages or not applicable:
        pct, progress_note = None, label("Ход работы ещё не записан.")
    if state.get("recoveryIssue"):
        current = label("Нужно восстановить файлы")
    elif view.get("status") == "AUDIT_BLOCKED":
        current = label(audit_state)
    clarification = state.get("clarifications") or {}
    show_questions = waiting or any(key in stages and stages[key].get("status") in ACTIVE for key in ("source", "g1"))
    question_progress = ""
    if clarification.get("total") and show_questions:
        answered, total = clarification["answered"], clarification["total"]
        question_progress = (f'<div class="question-progress">{label("Уточнения")} · {answered} {label("из")} {total}'
                             f'<progress value="{answered}" max="{total}"></progress></div>')
    instrument = (f'<div class="console" id="overview"><section class="instrument"><div class="instrument-top">'
                  f'<div class="dial" style="--angle:{(pct or 0)*3.6:.1f}deg"><div class="progress-num">'
                  f'{str(pct)+"%" if pct is not None else "—"}</div></div><div><div class="eyebrow">{label("Сейчас в проекте")}</div>'
                  f'<h2>{current}</h2><div class="metric-note">{progress_note}</div></div></div><div class="action-line">'
                  f'<div class="metric-label">{label("Нужен ваш ответ" if waiting else "Следующий шаг")}</div><p class="next">{action}</p></div>'
                  f'<div class="checkline"><div class="metric-label">{label("Уже подтверждено")}</div><p class="checkpoint">{checkpoint}</p></div>{question_progress}</section>'
                  f'<section class="itinerary" id="stages"><h2>{label("Маршрут проекта")}</h2><ol class="route">{"".join(steps)}</ol></section></div>')
    req, sec = state.get("requirements") or {}, state.get("security") or {}
    confirmed = (f'{req.get("verified",0)} {label("из")} {req["total"]} · {int(req.get("verified",0)*100/req["total"]+.5)}%'
                 if req.get("total") else label("Ещё не записаны"))
    checks = (f'{sec.get("proved",0)} {label("из")} {sec["required"]}' if sec.get("required") else
              label("Не требуются" if sec.get("status") == "NOT_APPLICABLE" else "Ещё не назначены"))
    check_rows = sec.get("checks", [])
    issues = sum(len(row.get("findings", [])) for row in check_rows)
    security_note = label("Результаты отдельных проверок пока не записаны.")
    if check_rows:
        completed = sum(row["status"] in {"PASS", "FAIL"} for row in check_rows)
        checks = f'{completed} {label("из")} {len(check_rows)}'
        security_note = (f'{label("Замечаний по завершённым проверкам")} · {issues}' if completed
                         else label("Пока нет завершённых проверок."))
    elif sec.get("required"):
        security_note = f'{label("Пройдены проверки, для которых сохранён результат. Заблокировано:")} {sec.get("blocked", 0)}.'
    elif sec.get("status") == "NOT_APPLICABLE":
        security_note = label("Для этой задачи проверки безопасности не требуются.")

    security_rows = []
    for check in check_rows:
        outcome, style = SECURITY_OUTCOMES[check["status"]]
        summary_text = f'<p>{field(check, "summary")}</p>' if check.get("summary") else ""
        findings = "".join(f'<li>{field(item, "title")}</li>' for item in check.get("findings", []))
        security_rows.append(f'<div class="row"><div><strong>{field(check, "title")}</strong>{summary_text}'
                             f'{("<ul>"+findings+"</ul>") if findings else ""}</div>'
                             f'<span class="pill {style}">{label(outcome)}</span></div>')
    empty = "Для этой задачи проверки безопасности не требуются." if sec.get("status") == "NOT_APPLICABLE" else "Результаты отдельных проверок пока не записаны."
    security_report = (f'<section id="security-results"><h3>{label("Безопасность")}</h3>'
                       + ("".join(security_rows) or f'<p class="metric-note">{label(empty)}</p>') + '</section>')
    def metric(name, value, note, security_link=False):
        heading = label(name)
        if security_link:
            heading = f'<a href="#security-results">{heading}</a>'
        return f'<section class="card"><div class="metric-label">{heading}</div><div class="metric-value compact">{value}</div><div class="metric-note">{note}</div></section>'
    task_count = sum(phase(row.get("status"))[0] == "done" for row in tasks)
    cards = ('<div class="dash-cards">'+metric("Подтверждённые требования", confirmed,
             label("Требования — то, что вы попросили сделать. Подтверждаем каждое после проверки результата."))
             +metric("Проверки безопасности", checks, security_note, security_link=True)
             +metric("Задачи разработки", f'{task_count} {label("из")} {len(tasks)}' if tasks else label("Ждём согласования" if (state.get("projectPlan") or {}).get("status")=="WAITING" else "План составляется"),
                     label("Завершённые задачи из текущего плана."))+'</div>')
    statuses = {"VERIFIED":"Проверено", "IMPLEMENTED":"Реализовано", "DEFERRED":"Отложено", "DROPPED":"Снято", "PENDING":"Ожидает"}
    requests = "".join(f'<div class="row"><span>{field(item,"title")}</span><span>{label(statuses.get(item["status"], phase(item["status"])[1]))}</span></div>' for item in req.get("items", []))
    board = {}
    for task in tasks:
        kind, status = phase(task.get("status"))
        kind = "doing" if kind == "some" else kind
        target = f' id="task-{escape(str(task["id"]))}" tabindex="-1"' if task.get("id") else ""
        board.setdefault(kind, []).append(f'<div class="work-item"{target}>'
                                         f'<strong>{field(task,"title")}</strong><p>{label(status)}</p></div>')
    lanes = "".join(f'<section class="board-lane"><h3>{label(name)}<small>{len(board[kind])}</small></h3>{"".join(board[kind])}</section>'
                    for kind, name in [("doing","В работе"),("stopped","Требуют внимания"),("ahead","В очереди"),("done","Готово"),("skipped","Пропущено")] if kind in board)
    board_html = f'<div class="task-board">{lanes}</div>' if lanes else f'<p class="card">{label("Задачи появятся после согласования плана.")}</p>'
    activity = state.get("stageActivity", [])
    measured = [row for row in activity if row["observedTokens"] is not None]
    peak = max([1] + [row["observedTokens"] for row in measured])
    spent, skills = [], {}
    for row in sorted(activity, key=lambda x: order.index(x["stageId"])):
        title, tokens = titles[row["stageId"]], row["observedTokens"]
        if tokens is not None:
            amount = f"{tokens:,}".replace(",", " ")
            spent.append(f'<div class="chart-row"><span>{title}</span><b>{amount}</b><div class="meter"><i style="width:{tokens*100/peak:.3f}%"></i></div></div>')
        for skill in row["skills"]:
            name = skill.get("title") or re.sub(r"[-_]+", " ", skill["name"].split(":")[-1])
            skills.setdefault((skill["name"], name), []).append(title + (f' × {skill["uses"]}' if skill["uses"] > 1 else ""))
    listed = "".join(f'<div class="skill-item"><b>{label(name)}</b><span class="metric-note">{" · ".join(places)}</span></div>'
                     for (_,name),places in skills.items())
    usage = state.get("usage") or {}
    total_key = {"EXACT":"totalTokens","PARTIAL":"observedTokens"}.get(usage.get("status"))
    total = usage.get(total_key)
    note = (label("Всего за запуск:" if total_key=="totalTokens" else "Учтено за запуск:")+f" {total}. ") if type(total) is int else ""
    note += (label("По этапам учтено")+f' {sum(row["observedTokens"] for row in measured)} '+label("токенов. Показаны этапы с замерами.")) if measured else label("Расход по этапам пока не измерен.")
    panels = (f'<div class="activity-grid" id="activity"><section class="card"><h2>{label("Токены по этапам")}</h2>'
              f'<p class="metric-note">{note}</p>{"".join(spent)}</section><section class="card">'
              f'<h2>{label("Задействованные навыки")}</h2>{listed or label("Пока нет записанных вызовов навыков.")}</section></div>')
    def row_item(name, value):
        return f'<div class="row"><span>{label(name)}</span><span>{value}</span></div>'
    auth = state.get("authority") or {}
    auth_labels = {"localWrites":"Локальные изменения:", "designDocWrite":"Правила дизайна", "prototypeWrite":"Прототипы:",
                   "gitHistory":"История изменений","gitRemote":"Отправка изменений","network":"Сеть:","secrets":"Секреты:",
                   "deploy":"Публикация проекта","browserInteraction":"Браузер:","localProcess":"Запуск процессов:"}
    perm = "".join(row_item(name,label("Разрешено" if auth.get(key) else "Нет")) for key,name in auth_labels.items())
    tests = state.get("tests") or {}
    checks_rows = [row_item("Тесты",label("Ещё не запускались") if tests.get("status","PENDING")=="PENDING" and not (tests.get("passed") or tests.get("failed")) else f'{tests.get("passed",0)} {label("пройдено")} · {label("Ошибок:")} {tests.get("failed",0)}')]
    for key,name in [("deliveryStatus","Готовность результата"),("verification","Техническая проверка"),("blindAcceptance","Независимая приёмка")]:
        status=state.get(key) or "PENDING"
        checks_rows.append(row_item(name,label(statuses.get(status,phase(status)[1]))))
    stamp = parse_iso(state.get("updatedAt")) or parse_iso(state["stateIntegrity"].get("snapshotUpdatedAt"))
    time_note = ""
    if stamp:
        utc = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
        date = bilingual(utc.strftime("%d.%m.%Y"), utc.strftime("%Y-%m-%d"))
        time_note = f'<span class="updated">{label("Данные на")} <time datetime="{utc.isoformat()}">{date} · {utc:%H:%M} UTC</time></span>'
    version = ('<a href="https://github.com/GeneralAi360/matreshka-agent/commits/main/">'+label("Доступно обновление навыка")+'</a>') if (state.get("skillUpdate") or {}).get("status")=="AVAILABLE" else ""
    return (f'<div class="header"><h1>{field(state,"title","Прогресс проекта")}</h1><div class="metadata">{time_note}{version}</div></div>'
            + instrument + cards + (f'<section class="card"><h2>{label("Что вы попросили сделать")}</h2>{requests}</section>' if requests else '')
            + f'<h2 id="build-flow" class="section-title">{label("Текущий план")}</h2>'+saved_plan(state.get('projectPlan'))+(board_html if tasks or not state.get('projectPlan') else '')+panels
            + f'<section class="check-group" id="engineering"><h2>{label("Проверки и разрешения")}</h2>{security_report}{"".join(checks_rows)}<h3>{label("Разрешения")}</h3>{perm}</section>')


def embed_snapshot(html: str, state: dict[str, Any]) -> str:
    # Upgrade the exact loading slot in runs created with the previous template.
    legacy = '<div id="app">Загрузка состояния Matreshka…</div>'
    html = html.replace(legacy, f'<div id="app">{SUMMARY_START}{SUMMARY_END}</div>', 1)
    before, opening, rest = html.partition(SUMMARY_START)
    if opening:
        _, closing, rest = rest.partition(SUMMARY_END)
        if not closing:
            raise StateError(f"{HTML_FILE}: incomplete summary block")
        before += opening + "\n" + render_summary(state) + "\n" + closing
    else:
        # Older/custom templates with only a JS snapshot still synchronize.
        before, rest = "", html
    start = rest.find(SNAPSHOT_START)
    script_end = rest.lower().find("</script", start)
    end = rest.rfind(SNAPSHOT_END, start, script_end if script_end >= 0 else len(rest))
    if start < 0 or end <= start:
        raise StateError(
            f"{HTML_FILE}: missing ordered {SNAPSHOT_START}/{SNAPSHOT_END} markers"
        )
    payload = json.dumps(state, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    replacement = (
        SNAPSHOT_START
        + "\n"
        + f"{SNAPSHOT_ASSIGNMENT}={payload};\n"
        + SNAPSHOT_END
    )
    return before + rest[:start] + replacement + rest[end + len(SNAPSHOT_END) :]


def apply_progress(state: dict[str, Any], event: dict[str, Any]) -> None:
    """Apply one controller handoff, preserving unrelated task and stage records."""
    if not isinstance(event, dict) or not event.get("runId") or event["runId"] != state.get("runId"):
        raise StateError("progress belongs to a different or unidentified run")
    if state.get("planProtocol") == 1 and event.get("projectId") != state.get("projectId"):
        raise StateError("progress belongs to a different project")
    text_fields = {"nextAction", "lastVerifiedCheckpoint"}
    allowed = {"runId", "expectedRevision", "tasks", "stages", "waitingForUser", "securityChecks", "planEvent", "planRef", "projectId", "candidateRevision"}
    allowed.update(text_fields | {key + "En" for key in text_fields})
    if event.keys() - allowed or not (event.get("tasks") or event.get("stages") or event.get("securityChecks") or event.get("planEvent")):
        raise StateError("progress requires a task, stage or security update and known fields")
    revision = state.get("progressRevision", 0)
    expected = event.get("expectedRevision")
    if type(expected) is not int or expected < 0 or type(revision) is not int:
        raise StateError("expectedRevision must be the current numeric progress revision")
    digest = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
    if revision == expected + 1 and state.get("lastProgressDigest") == digest:
        return  # Safe retry, including after an interrupted HTML write.
    if expected != revision:
        raise StateError("stale progress revision; reread the current run before retrying")
    if "securityChecks" in event:
        apply_security_checks(state, event["securityChecks"])
    stamp = now_iso()
    for group in ("tasks", "stages"):
        if group not in event:
            continue
        changes = event.get(group, [])
        if not isinstance(changes, list):
            raise StateError(f"{group} changes must be an array")
        rows = state.setdefault(group, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise StateError(f"invalid existing {group}")
        indexed = {row["id"]: row for row in rows if isinstance(row.get("id"), str)}
        if len(indexed) != sum(isinstance(row.get("id"), str) for row in rows):
            raise StateError(f"ambiguous existing {group} IDs")
        seen = set()
        for change in changes:
            if not isinstance(change, dict) or change.keys() - {"id", "title", "titleEn", "status", "startedAt", "finishedAt"}:
                raise StateError(f"invalid {group} transition")
            ident, status = change.get("id"), change.get("status")
            if not isinstance(ident, str) or not ident.strip() or ident in seen:
                raise StateError(f"{group} transition requires a unique ID")
            if not isinstance(status, str) or status not in KNOWN:
                raise StateError(f"unknown {group} status")
            seen.add(ident)
            if group == "stages" and ident not in state.get("stageOrder", DEFAULT_STAGE_ORDER) and ident not in indexed:
                raise StateError("stage is not on this run's route")
            row = indexed.get(ident)
            if row is None:
                row = {"id": ident}
                rows.append(row)
            for name in ("title", "titleEn"):
                if name in change and (not isinstance(change[name], str) or not change[name].strip()):
                    raise StateError(f"invalid {group} title")
            # A task can be reopened while its parent phase stays ACTIVE.
            # Older snapshots lack task bindings, so discard an ambiguous claim.
            if (group == "tasks" and row.get("status") in project_plan.SUCCESS
                    and status not in project_plan.SUCCESS
                    and (not state.get("checkpointTasks") or ident in state["checkpointTasks"])):
                project_plan.clear_checkpoint(state)
            if group == "tasks" and status in {"VERIFIED", "PASS"} and row.get("status") != status:
                proof = event.get("lastVerifiedCheckpoint")
                if not isinstance(proof, str) or not proof.strip():
                    raise StateError("verified task transitions require a checked result in lastVerifiedCheckpoint")
            for key in ("startedAt", "finishedAt"):
                if key in change and change[key] is not None:
                    timestamp = parse_iso(change[key])
                    if timestamp is None or timestamp.utcoffset() is None:
                        raise StateError(f"invalid {group} timestamp")
            if "title" in change and change["title"] != row.get("title") and "titleEn" not in change:
                row.pop("titleEn", None)
            if status in ACTIVE and row.get("status") not in ACTIVE:
                row.update(startedAt=stamp, finishedAt=None)
                row.pop("durationSeconds", None)
            if status in TERMINAL and row.get("status") in ACTIVE:
                row["finishedAt"] = stamp
            if status in PENDING and row.get("status") not in PENDING:
                row.pop("startedAt", None)
                row.pop("finishedAt", None)
                row.pop("durationSeconds", None)
            row.update(change)
            if group == "tasks" and (not isinstance(row.get("title"), str) or not row["title"].strip()):
                raise StateError("a new task needs a readable title")
    if "lastVerifiedCheckpoint" in event:
        state["checkpointTasks"] = [item["id"] for item in event.get("tasks", [])
                                    if item["status"] in project_plan.SUCCESS]
    for key in text_fields:
        if key in event:
            if not isinstance(event[key], str) or not event[key].strip():
                raise StateError(f"{key} needs text")
            if event[key] != state.get(key):
                state.pop(key + "En", None)
            state[key] = event[key]
        if key + "En" in event:
            if not isinstance(event[key + "En"], str) or not event[key + "En"].strip():
                raise StateError(f"invalid {key} translation")
            state[key + "En"] = event[key + "En"]
    if "waitingForUser" in event:
        state["waitingForUser"] = event["waitingForUser"]
    state.update(progressRevision=revision + 1, lastProgressDigest=digest, updatedAt=stamp)


def sync(run_dir: Path, event: dict[str, Any] | None = None, *, browser_update=None) -> tuple[list[str], dict[str, Any]]:
    # Unversioned snapshots are archived. Even opening them must not create a lock file.
    if not (run_dir / project_plan.LEDGER).exists():
        _, snapshot = load_state(run_dir / STATE_FILE)
        if "planProtocol" not in snapshot and "projectPlan" not in snapshot:
            if event is not None:
                raise StateError("legacy run is read-only; migrate and approve a new run")
            normalized, warnings = normalize_and_validate(snapshot)
            return [*warnings, "legacy snapshot is read-only"], normalized
    import sqlite3
    # SQLite supplies an OS-released, cross-platform writer lock for both entry points.
    try:
        with closing(sqlite3.connect(run_dir / ".dashboard-sync.lock", timeout=10)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            return sync_locked(run_dir, event, browser_update)
    except sqlite3.Error as exc:
        raise StateError("could not acquire the dashboard writer lock") from exc


def render_panel(html_path, normalized):
    try:
        html = html_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StateError(f"cannot read {html_path}: {exc}") from exc
    layout = re.sub(
        rf"{re.escape(SUMMARY_START)}.*?{re.escape(SUMMARY_END)}|"
        rf"{re.escape(SNAPSHOT_START)}.*?{re.escape(SNAPSHOT_END)}",
        "", html, flags=re.DOTALL,
    )
    if hashlib.sha256(layout.encode("utf-8")).hexdigest() in LEGACY_LAYOUTS and TEMPLATE.is_file():
        html = TEMPLATE.read_text(encoding="utf-8")
    return embed_snapshot(html, normalized)


def publish_view(run_dir, prefix, state):
    normalized, warnings = normalize_and_validate(state)
    html = render_panel(run_dir / HTML_FILE, normalized)
    atomic_write(run_dir / STATE_FILE, render_state(prefix, normalized))
    atomic_write(run_dir / HTML_FILE, html)
    return warnings, normalized


def sync_locked(run_dir: Path, event: dict[str, Any] | None, browser_update=None) -> tuple[list[str], dict[str, Any]]:
    import sqlite3
    from stage_activity import project as project_activity
    state_path = run_dir / STATE_FILE
    html_path = run_dir / HTML_FILE
    prefix, original = load_state(state_path)
    plan = None
    try:
        plan = project_plan.prepare(run_dir, original, event)
        if plan:
            project_plan.check_sources(run_dir, plan)
    except project_plan.MissingSource as exc:
        if event is None:
            snapshot = plan["recovery"] if plan else original
            publish_view(run_dir, prefix, project_plan.blocked_snapshot(snapshot, str(exc)))
        raise StateError(f"missing or changed {exc}; restore original file and sync") from exc
    prior = original.get("progressRevision", 0)
    if event is not None:
        if original.get("waitingForUser") and any(
            r.get("status") in ACTIVE for r in event.get("tasks", []) if isinstance(r, dict)
        ):
            raise StateError("task dispatch blocked while waiting for a user decision")
        apply_progress(original, event)
    updated = project_plan.transition(run_dir, original, event, plan,
                                      event is not None and original["progressRevision"] == prior)
    if browser_update is not None:
        # Only the local runner may publish an observation. No PASS input on progress-stdin.
        if event or not updated:
            raise StateError("browser check requires a separate approved transaction")
        browser_update(original, updated)
        original["projectPlan"] = project_plan.project(updated)
    try:
        activity = project_activity(run_dir, original.get("runId"))
    except (sqlite3.Error, OSError, ValueError) as exc:
        raise StateError("cannot read stage activity") from exc
    if activity is not None:
        original["stageActivity"] = activity
    normalized, warnings = normalize_and_validate(original)
    next_html = render_panel(html_path, normalized)

    # Both prospective contents are built before either replace. Validation
    # failure therefore leaves the previous pair untouched.
    project_plan.persist(run_dir, normalized, updated, plan, atomic_write)
    atomic_write(state_path, render_state(prefix, normalized))
    atomic_write(html_path, next_html)
    return warnings, normalized


def self_test() -> int:
    from stage_activity import project as project_activity
    from tempfile import TemporaryDirectory

    def base_state() -> dict[str, Any]:
        return {
            "runId": "self-test",
            "stageOrder": ["source", "spec", "plan"],
            "stateIntegrity": {"allowedConcurrentStagePairs": []},
            "timing": {"finishedAt": None},
            "stages": [
                {
                    "id": "source",
                    "status": "PASS",
                    "startedAt": "2026-08-21T10:00:00Z",
                    "finishedAt": None,
                },
                {
                    "id": "spec",
                    "status": "ACTIVE",
                    "startedAt": "2026-08-21T10:01:00Z",
                    "finishedAt": None,
                },
                {"id": "plan", "status": "PENDING", "startedAt": None, "finishedAt": None},
            ],
        }

    def exercise_handoff(work, event):
        # Test the event reducer and rendering independently of the legacy migration gate.
        prefix, values = load_state(work / STATE_FILE)
        apply_progress(values, event)
        return publish_view(work, prefix, values)

    html_template = (
        "<html><script>\n"
        + SNAPSHOT_START
        + "\nwindow.MATRESHKA_RUN_STATE_SNAPSHOT=null;\n"
        + SNAPSHOT_END
        + "\n</script></html>"
    )

    checks: list[tuple[str, bool]] = []
    template = TEMPLATE.read_text(encoding="utf-8")
    with TemporaryDirectory() as tmp:
        run = Path(tmp)
        state_path = run / STATE_FILE
        html_path = run / HTML_FILE
        state_path.write_text(
            f"{ASSIGNMENT} = " + json.dumps(dict(base_state(), planProtocol=1, projectId="self"), ensure_ascii=False) + ";\n",
            encoding="utf-8",
        )
        html_path.write_text(html_template, encoding="utf-8")
        warnings, normalized = sync(run)
        checks.append(("terminal timestamp normalized", normalized["stages"][0]["finishedAt"] == "2026-08-21T10:01:00Z"))
        checks.append(("integrity recorded", normalized["stateIntegrity"]["status"] == "PARTIAL"))
        checks.append(("snapshot embedded", "self-test" in html_path.read_text(encoding="utf-8")))
        _, reparsed = load_state(state_path)
        checks.append(("state remains parseable", reparsed["runId"] == "self-test"))
        checks.append(("normalization warning present", bool(warnings)))

        # Render a current template and an existing run from the prior release.
        normalized["title"] = "Клуб <друзей> & команда"
        normalized["nextAction"] = "Уточнить аудиторию"
        legacy_slot = '<div id="app">Загрузка состояния Matreshka…</div>'
        legacy_template = html_template.replace("<script>", legacy_slot + "<script>")
        for layout, source in (("current", template), ("legacy", legacy_template)):
            first = embed_snapshot(source, normalized)
            summary = first.split(SUMMARY_START, 1)[1].split(SUMMARY_END, 1)[0]
            checks.append((f"{layout} plain HTML progress", "Пройдено этапов: 1 из 3" in summary))
            checks.append((f"{layout} readable next action", "Уточнить аудиторию" in summary))
            checks.append((f"{layout} escaped title", "Клуб &lt;друзей&gt; &amp; команда" in summary))
            checks.append((f"{layout} repeatable snapshot", embed_snapshot(first, normalized) == first))

        with TemporaryDirectory() as task_dir:
            work = Path(task_dir)
            state_file, panel = work / STATE_FILE, work / HTML_FILE
            blank = {**base_state(), "stages": [], "tasks": [], "nextAction": "Next deployment"}
            state_file.write_text(render_state("", blank), encoding="utf-8")
            panel.write_text(template, encoding="utf-8")
            _, empty = sync(work)
            checks.append(("untouched route has no measured percentage", "Progress has not been recorded"
                           in render_summary(empty) and 'class="progress-num">—<' in render_summary(empty)))
            plan = {"runId": blank["runId"], "expectedRevision": 0, "tasks": [
                {"id": "staff", "title": "Employee workspace", "status": "ACTIVE"},
                {"id": "admin", "title": "Admin workspace", "status": "PENDING"}]}
            exercise_handoff(work, plan)
            handoff = {"runId": blank["runId"], "expectedRevision": 1, "tasks": [
                {"id": "staff", "status": "VERIFIED"}, {"id": "admin", "status": "ACTIVE"}],
                "lastVerifiedCheckpoint": "Verified the employee view", "nextAction": "Check the admin view"}
            _, transitioned = exercise_handoff(work, handoff)
            offline = render_summary(transitioned)
            checks.extend([
                ("task handoff advances progress", 'class="progress-num">50%<' in offline
                 and 'href="#task-admin">Admin workspace</a>' in offline and "Verified the employee view" in offline),
                ("task completion does not pass stages", transitioned["stages"] == []),
                ("retries do not duplicate tasks or progress", exercise_handoff(work, handoff)[1]["progressRevision"] == 2
                 and len(load_state(state_file)[1]["tasks"]) == 2),
            ])
            for name, patch in [
                ("stale handoff", {**handoff, "nextAction": "Superseded"}),
                ("different run", {**handoff, "expectedRevision": 2, "runId": "another"}),
                ("same task twice", {**plan, "expectedRevision": 2, "tasks": [plan["tasks"][0]] * 2}),
                ("verified without proof", {**plan, "expectedRevision": 2, "tasks": [{"id":"admin", "status":"PASS"}]}),
            ]:
                before = (state_file.read_bytes(), panel.read_bytes())
                try:
                    exercise_handoff(work, patch)
                except StateError:
                    checks.append((name, before == (state_file.read_bytes(), panel.read_bytes())))
                else:
                    checks.append((name, False))

        done = {**base_state(), "deliveryStatus": "COMPLETE", "verification": "VERIFIED",
                "blindAcceptance": "PASS", "tasks": [{"status": "COMPLETE"}],
                "stageOrder": ["g1", "g2", "plan", "g4"],
                "stages": [{"id": g, "status": "PASS"} for g in ("g1", "g2", "plan", "g4")]}
        for label, update in (
            ("missing acceptance", {"blindAcceptance": None}),
            ("failed verification", {"verification": "FAIL"}),
            ("unfinished task", {"tasks": [{"status": "IN_PROGRESS"}]}),
            ("missing gates", {"stages": []}),
            ("pending user decision", {"waitingForUser": {"question": "Дата?"}}),
            ("failed G2", {"stages": [{**g, "status": "FAIL"} if g["id"] == "g2" else g for g in done["stages"]]}),
        ):
            try:
                normalize_and_validate({**done, **update})
            except StateError:
                checks.append((label, True))
            else:
                checks.append((label, False))
        checks.append(("delivery allowed without Git", normalize_and_validate(done)[0]["deliveryStatus"] == "COMPLETE"))

        from stage_activity import record
        with TemporaryDirectory() as journal:
            directory = Path(journal)
            def capture(stage, event, source, value=None):
                record(directory, "self-test", stage, event, source, value)
            capture("source", "r1", "openai", {"total_tokens": 0})
            for _ in range(2):
                capture("spec", "r2", "anthropic", {"input_tokens": 2, "output_tokens": 3,
                        "cache_creation_input_tokens": 5, "cache_read_input_tokens": 7})
                capture("plan", "span1", "codex", {"start": 100, "end": 180, "counterId": "thread"})
                capture("spec", "skill1", "specifying-software-work")
            observed = {row["stageId"]: row for row in project_activity(directory, "self-test")}
            checks.append(("measured zero", observed["source"]["observedTokens"] == 0))
            checks.append(("cache and repeated callback counted once", observed["spec"]["observedTokens"] == 17))
            checks.append(("exclusive counter difference", observed["plan"]["observedTokens"] == 80))
            checks.append(("skill replay counted once", observed["spec"]["skills"][0]["uses"] == 1))
            checks.append(("different run isolated", not project_activity(directory, "different-run")))
            for label, args in [
                ("overlap rejected", ("spec", "span2", "codex", {"start":150,"end":190,"counterId":"thread"})),
                ("reset rejected", ("spec", "span3", "codex", {"start":150,"end":5,"counterId":"thread"})),
                ("same event cannot move", ("plan", "r2", "openai", {"total_tokens":12})),
                ("unknown is not zero", ("spec", "bad", "openai", {"total_tokens":None})),
            ]:
                try:
                    capture(*args)
                except ValueError:
                    checks.append((label, True))
                else:
                    checks.append((label, False))
            with_activity = {**normalized, "stageActivity": list(observed.values())}
            summary = render_summary(normalize_and_validate(with_activity)[0])
            checks.append(("graphic offline stage and usage", 'class="chart-row"' in summary and 'aria-current="step"' in summary))
            checks.append(("human readable skill", "Подготовка спецификации" in summary))
            checks.append(("no event IDs in export", "span1" not in summary))
        for label, change in [
            ("clarification count rejected", {"clarifications":{"answered":4,"total":3}}),
            ("unverified release notice rejected", {"skillUpdate":{"status":"AVAILABLE"}}),
            ("diverged revision rejected", {"skillUpdate":{"status":"AVAILABLE","relation":"diverged",
              "installedRevision":"1"*40,"upstreamRevision":"2"*40,"checkedAt":"2026-12-07T12:00:00Z"}}),
        ]:
            try:
                normalize_and_validate({**base_state(), **change})
            except StateError:
                checks.append((label, True))
            else:
                checks.append((label, False))
        passed_check = {"id": "S-01", "title": "Access", "status": "PASS", "summary": "Guest access checked."}
        failed_check = {"id": "S-02", "title": "Response", "status": "FAIL", "summary": "Reviewed fields.",
                        "findings": [{"title": "Unexpected <field>", "titleEn": "Extra <field>"},
                                     {"title": "Unexpected note"}]}
        pending_check = {"id": "S-03", "title": "Session", "status": "PENDING"}
        blocked_check = {"id": "S-04", "title": "Roles", "status": "BLOCKED", "summary": "Test role unavailable."}
        detailed = {"checks": [passed_check, failed_check, pending_check, blocked_check]}
        report, _ = normalize_and_validate({**base_state(), "security": detailed})
        security = report["security"]
        checks.append(("security aggregates derived from distinct outcomes",
                       (security["required"], security["proved"], security["blocked"]) == (4, 1, 1)))
        summary = render_summary(report)
        checks.append(("offline security findings escaped and translated",
                       "Unexpected &lt;field&gt;" in summary and "Extra &lt;field&gt;" in summary))
        checks.append(("pending and blocked separate from results",
                       all(label in summary for label in ("Pending verification", "Could not verify",
                                                          "No issues found", "Issues found", "Test role unavailable."))))
        counts = {"required": 7, "proved": 2, "blocked": 1}
        legacy, _ = normalize_and_validate({**base_state(), "security": counts})
        checks.append(("legacy security totals preserved without invented details", legacy["security"] == counts
                       and "Individual check results have not been recorded" in render_summary(legacy)))
        with TemporaryDirectory() as sec_dir:
            work = Path(sec_dir)
            state_file, panel = work / STATE_FILE, work / HTML_FILE
            state_file.write_text(render_state("", done), encoding="utf-8")
            panel.write_text(template, encoding="utf-8")
            first = {"runId": done["runId"], "expectedRevision": 0, "securityChecks": [
                passed_check, {**blocked_check, "status": "NOT_RUN", "requiredForRelease": False}]}
            _, optional = exercise_handoff(work, first)
            checks.append(("optional coverage gap keeps the verified scope",
                           optional["deliveryStatus"] == "COMPLETE" and optional["security"]["blocked"] == 1))
            second = {"runId": done["runId"], "expectedRevision": 1, "securityChecks": [
                {**failed_check, "status": "FINDINGS"}, {**pending_check, "status": "REVIEW_NEEDED",
                 "summary": "Awaiting confirmation."}]}
            _, reopened = exercise_handoff(work, second)
            checks.append(("required findings reopen delivery and preserve unrelated checks",
                           reopened["deliveryStatus"] == reopened["verification"] == "PARTIALLY_VERIFIED"
                           and reopened["security"]["required"] == 4 and reopened["security"]["blocked"] == 2
                           and reopened["tasks"] == done["tasks"] and reopened["stages"] == done["stages"]
                           and "Unexpected &lt;field&gt;" in panel.read_text(encoding="utf-8")))
            checks.append(("replaying a security event is idempotent",
                           exercise_handoff(work, second)[1]["progressRevision"] == 2))
            for name, change in [
                ("stale result", first),
                ("duplicate IDs", {"securityChecks": [passed_check, passed_check]}),
                ("no evidence", {"securityChecks": [{**pending_check, "status": "PASS"}]}),
                ("invalid gate type", {"securityChecks": [{**passed_check, "requiredForRelease": "no"}]}),
                ("silent downgrade", {"securityChecks": [{**failed_check, "requiredForRelease": False}]}),
                ("missing recheck", {"securityChecks": [{**blocked_check, "id": "S-02", "status": "NOT_RUN"}]}),
                ("pending over confirmed issue", {"securityChecks": [{**pending_check, "id": "S-02"}]}),
                ("raw data", {"securityChecks": [{**passed_check, "rawLog": "hidden"}]}),
                ("invalid result", {"securityChecks": [{**passed_check, "status": "UNKNOWN"}]}),
            ]:
                before = state_file.read_bytes(), panel.read_bytes()
                try:
                    exercise_handoff(work, {"runId": done["runId"], "expectedRevision": 2, **change})
                except StateError:
                    checks.append(("rejected " + name, before == (state_file.read_bytes(), panel.read_bytes())))
                else:
                    checks.append(("rejected " + name, False))
            _, rechecked = exercise_handoff(work, {"runId": done["runId"], "expectedRevision": 2,
                                       "securityChecks": [{**passed_check, "id": "S-02", "title": "Response"},
                                                          {**passed_check, "id": "S-03", "title": "Session"}]})
            checks.append(("fresh results replace old findings without approving delivery",
                           rechecked["deliveryStatus"] == "PARTIALLY_VERIFIED"
                           and rechecked["security"]["proved"] == 3 and rechecked["security"]["blocked"] == 1
                           and "Unexpected" not in render_summary(rechecked)))
        for row in [pending_check, blocked_check, failed_check]:
            try:
                normalize_and_validate({**done, "security": {"checks": [row]}})
            except StateError:
                checks.append(("incomplete required check prevents COMPLETE " + row["status"], True))
            else:
                checks.append(("incomplete required check prevents COMPLETE " + row["status"], False))
        for description, rows in [
            ("duplicate security checks", [passed_check, passed_check]),
            ("success without evidence", [{**pending_check, "status": "PASS"}]),
            ("findings on a pass", [{**passed_check, "findings": failed_check["findings"]}]),
            ("failure without findings", [{**failed_check, "findings": []}]),
            ("blocked without reason", [{**pending_check, "status": "BLOCKED"}]),
            ("raw finding data", [{**failed_check, "findings": [{"title": "Issue", "rawLog": "raw"}]}]),
        ]:
            try:
                normalize_and_validate({**base_state(), "security": {"checks": rows}})
            except StateError:
                checks.append((description, True))
            else:
                checks.append((description, False))
        offline = render_summary(normalized)
        checks.append(("always visible checks", 'id="engineering"' in offline and "<details" not in offline))
        checks.append(("dated public summary", "Данные на" in offline and "As of" in offline))
        checks.append(("no snapshot labels in the summary", not any(
            label in offline for label in ("Сохранённый снимок", "Saved snapshot"))))
        checks.append(("offline English timeline", "Project timeline" in offline and "Текущий план" in offline))
        broken = base_state()
        broken["stages"][2] = {
            "id": "plan",
            "status": "ACTIVE",
            "startedAt": "2026-08-21T10:02:00Z",
            "finishedAt": None,
        }
        state_path.write_text(
            f"{ASSIGNMENT} = " + json.dumps(broken) + ";\n", encoding="utf-8"
        )
        before_html = html_path.read_text(encoding="utf-8")
        failed = False
        try:
            sync(run)
        except StateError:
            failed = True
        checks.append(("conflicting active stages rejected", failed))
        checks.append(("bad sync preserves last dashboard", html_path.read_text(encoding="utf-8") == before_html))

    failed_checks = [name for name, ok in checks if not ok]
    if failed_checks:
        print(f"sync_run_state self-test: FAIL ({len(failed_checks)})")
        for name in failed_checks:
            print(f"- {name}")
        return 1
    print(f"sync_run_state self-test: PASS ({len(checks)} checks)")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Synchronize Matreshka local dashboard state safely.")
    parser.add_argument("run_dir", nargs="?", help=".matreshka/runs/<run-id> directory")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--check-plan", action="store_true", help="check the exact approved task from stdin before dispatch")
    parser.add_argument("--progress-stdin", action="store_true", help="publish task, stage or security results from JSON on stdin")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        return self_test()
    if not args.run_dir:
        print("run_dir is required unless --self-test is used", file=sys.stderr)
        return 2
    run_dir = Path(args.run_dir).expanduser().resolve()
    try:
        if args.check_plan:
            if args.progress_stdin:
                raise StateError("choose check or publication")
            _, state = load_state(run_dir / STATE_FILE)
            print("DISPATCH CHECK PASS", project_plan.check_dispatch(run_dir, state, json.load(sys.stdin)))
            return 0
        event = json.load(sys.stdin) if args.progress_stdin else None
        if args.progress_stdin and not isinstance(event, dict):
            raise StateError("expected a progress object")
        warnings, state = sync(run_dir, event)
    except (StateError, ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        print(f"Matreshka run-state sync: BLOCKED — {exc}", file=sys.stderr)
        return 1
    status = state.get("stateIntegrity", {}).get("status", "PASS")
    print(f"Matreshka run-state sync: {status}")
    print(f"- run: {state.get('runId', run_dir.name)}")
    if args.progress_stdin:
        print(f"- progress revision: {state['progressRevision']}")
    print(f"- snapshot: embedded in {run_dir / HTML_FILE}")
    print(f"- local browser link: [Открыть прогресс проекта]({(run_dir / HTML_FILE).as_uri()})")
    if os.environ.get("TERM_PROGRAM") == "vscode":
        print("- VS Code: dashboard.html → Open in Integrated Browser (или Show Preview).")
    if warnings:
        for warning in warnings:
            print(f"- note: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
