"""Versioned, controller-owned project plan. A dashboard never grants consent."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

LEDGER = "plan-ledger.json"
RECONCILE = "dashboard-recovery.js"
CLEAR = "window.MATRESHKA_RECOVERY_CONFLICT=false;\n"
HOLD = "window.MATRESHKA_RECOVERY_CONFLICT=true;\n"
SUCCESS = {"PASS", "APPROVED", "COMPLETE", "VERIFIED"}
DELIVERY = ("implementation", "review", "technical", "g4")
POST = {"comparison", "longevity"}
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
FILE = re.compile(r"evidence/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,95}\.(?:txt|csv|json|md)")


def require(test, reason):
    if not test:
        raise ValueError("project plan: " + reason)


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def schema(row, fields, optional=""):
    keys = set(fields.split())
    require(isinstance(row, dict) and keys <= row.keys() <= keys | set(optional.split()),
            "expected " + fields + (" (optional " + optional + ")" if optional else ""))


def words(row, keys):
    for key in keys.split():
        val = row.get(key)
        require(isinstance(val, str) and 0 < len(val.strip()) <= 1600 and
                val.strip().lower() not in ("todo", "tbd", "-", "..."), "missing or invalid " + key)


def ident(value):
    require(isinstance(value, str) and IDENT.fullmatch(value), "expected a stable ID")
    return value


def sequence(value, limit=1000):
    require(isinstance(value, list) and 1 <= len(value) <= limit, f"expected 1–{limit} items")
    return value


def check_plan(plan):
    """Return a target -> prerequisites map. Task count is independent of user steps."""
    schema(plan, "version size spec steps outcome", "changes")
    require(type(plan["version"]) is int and plan["version"] >= 1, "positive version required")
    if plan["version"] > 1:
        words(plan, "changes")
    require(plan["size"] in ("small", "standard", "large"), "unknown size")
    spec = plan["spec"]
    schema(spec, "id requirements")
    ident(spec["id"])
    live = set()
    for row in sequence(spec["requirements"]):
        schema(row, "id title")
        words(row, "title")
        key = ident(row["id"])
        require(key not in live, "duplicate requirement")
        live.add(key)
    schema(plan["outcome"], "expected proof accept")
    words(plan["outcome"], "expected proof accept")
    needs = {"project": []}
    covered, tasks = set(), set()

    def target(row, extra):
        common = "id title work expected proof accept kind demo"
        schema(row, common + " " + extra)
        words(row, "title work expected proof accept")
        require(row["kind"] in ("ui", "other"), "unknown demo kind")
        fields = "click see" if row["kind"] == "ui" else "input action output"
        schema(row["demo"], fields)
        words(row["demo"], fields)
        key = ident(row["id"])
        require(key not in needs, "duplicate target ID")
        needs[key] = []
        return key

    for step in sequence(plan["steps"], 10 if plan["size"] == "large" else 9):
        sid = target(step, "combine alternative phases")
        words(step, "combine")
        fields = "option time risk reversal complexity"
        schema(step["alternative"], fields)
        words(step["alternative"], fields)
        needs["project"].append(sid)
        for phase in sequence(step["phases"], 3):
            pid = target(phase, "requirements tasks")
            needs[sid].append(pid)
            for req in sequence(phase["requirements"]):
                require(ident(req) in live, "unknown requirement")
                covered.add(req)
            for task in sequence(phase["tasks"]):
                require(ident(task) not in tasks, "ambiguous task ownership")
                tasks.add(task)
    require(covered == live, "uncovered specification requirement")
    return needs, tasks


def proof(root, names):
    """Only explicitly public short UTF-8 artifacts can travel with an offline export."""
    rows = []
    for name in sequence(names, 4):
        require(isinstance(name, str) and FILE.fullmatch(name), "use evidence/<safe-name>.txt, .csv, .md or .json")
        path = root / name
        require(not path.is_symlink() and not path.parent.is_symlink() and path.is_file()
                and path.stat().st_size <= 16384, "absent, linked or oversized evidence")
        raw = path.read_bytes()
        body = raw.decode("utf-8")
        require(body.strip() and "\x00" not in body, "empty or binary proof")
        rows.append({"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "text": body})
    return rows


def read(root):
    file = root / LEDGER
    require(not file.is_symlink(), "unsupported ledger link")
    if not file.exists():
        return None
    return unpack_record(file.read_bytes())


def unpack_record(raw):
    data = json.loads(raw.decode("utf-8"))
    require(isinstance(data, dict) and data.get("schema") == 1, "unknown ledger format")
    require(data["seal"] == digest({k: v for k, v in data.items() if k != "seal"}), "ledger changed")
    require(data["hash"] == digest(data["plan"]), "plan content changed")
    check_plan(data["plan"])
    return data


class IdentityConflict(ValueError):
    """Neither side of a mixed restore can be assumed to be the right one."""


class MissingSource(ValueError):
    """A restorable file problem, distinct from an invalid proposed update."""


def check_sources(root, record):
    """Validate accepted evidence and the chain of approved versions before reuse."""
    checked = {}
    while True:
        def verify(item):
            name = item["file"]
            try:
                if name not in checked:
                    checked[name] = proof(root, [name])[0]
                actual = checked[name]
                require(actual["sha256"] == item["sha256"] and
                        actual["text"] == (item["text"] if "text" in item else historical_text(item)),
                        "proof changed")
            except (ValueError, OSError) as exc:
                raise MissingSource(name) from exc

        for row in (*record["results"].values(), *record["rechecks"]):
            if row.get("status") == "VERIFIED":
                for item in row["evidence"]:
                    verify(item)
        for decision in [record, *record["rechecks"]]:
            for key in POST:
                if decision.get(key):
                    for item in decision[key]["evidence"]:
                        verify(item)

        version = record["plan"]["version"]
        if version == 1:
            return
        name = f"plan-v{version - 1}.json"
        path = root / name
        try:
            require(not path.is_symlink(), "linked archive")
            raw = path.read_bytes()
            if "archiveSha256" in record:
                require(hashlib.sha256(raw).hexdigest() == record["archiveSha256"], "archive changed")
            earlier = unpack_record(raw)
            assert_identity(earlier, record)
            require(earlier["plan"]["version"] == version - 1 and record["previous"] == earlier["hash"]
                    and earlier["owner"] == record["owner"] and earlier["worker"] == record["worker"]
                    and record["decisions"][:len(earlier["decisions"])] == earlier["decisions"],
                    "archive chain mismatch")
        except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
            raise MissingSource(name) from exc
        record = earlier


def archive_content(record):
    """Compare transactions without refresh times, never ignoring decisions or facts."""
    stable = {k: v for k, v in record.items() if k != "seal"}
    snap = dict(stable["recovery"])
    integrity = dict(snap.get("stateIntegrity") or {})
    # Derived sync diagnostics also clear on a no-op refresh after a normalization.
    for key in ("lastSyncedAt", "snapshotUpdatedAt", "status", "findingsCount", "normalizations"):
        integrity.pop(key, None)
    snap["stateIntegrity"] = integrity
    stable["recovery"] = snap
    return stable


def blocked_snapshot(snapshot, name):
    """Invalidate the live projection, never edit the sealed facts to reflect a temporary loss."""
    state = copy.deepcopy(snapshot)
    state.update(recoveryIssue=name, deliveryStatus="BLOCKED", verification="BLOCKED",
                 blindAcceptance="BLOCKED", waitingForUser=None, lastVerifiedCheckpoint=None,
                 nextAction=f"Восстановите исходный файл {name} из резервной копии проекта и повторите синхронизацию.",
                 nextActionEn=f"Restore the original {name} from this project's backup and sync again.")
    state.pop("lastVerifiedCheckpointEn", None)
    state.pop("verifiedRevision", None)
    board = state["projectPlan"]
    board["status"] = "BLOCKED"
    for row in board["results"].values():
        row.update(status="BLOCKED", actual="Нужна проверка файлов", actualEn="Files require verification", evidence=[])
    for key in POST:
        if board.get(key):
            board[key].update(status="BLOCKED", summary="Нужна проверка файлов", summaryEn="Files require verification", evidence=[])
    for task in state["tasks"]:
        if task["status"] in SUCCESS | {"ACTIVE", "IN_PROGRESS"}:
            task["status"] = "BLOCKED"
    for row in state["stages"]:
        if row["id"] in DELIVERY + ("finish",) and row["status"] in SUCCESS | {"ACTIVE", "IN_PROGRESS"}:
            row["status"] = "BLOCKED"
    for row in (state.get("security") or {}).get("checks", []):
        if row["status"] == "PASS":
            row.update(status="BLOCKED", summary="Нужна проверка файлов", summaryEn="Files require verification")
    req = state.get("requirements") or {}
    req["verified"] = 0
    for row in req.get("items", []):
        if row["status"] in SUCCESS:
            row["status"] = "BLOCKED"
    return state


def project(record):
    if not record:
        return None
    return {k: copy.deepcopy(record[k]) for k in
            ("plan", "hash", "results", "comparison", "longevity", "revision", "status")}


def recovery_pending(root):
    marker = root / RECONCILE
    return marker.is_symlink() or (marker.exists() and marker.read_bytes() != CLEAR.encode())


def assert_identity(record, state):
    if (record["projectId"], record["runId"]) != (state.get("projectId"), state.get("runId")):
        raise IdentityConflict("compare projectId and runId in dashboard-state.js and plan-ledger.json "
                               "with the project checkpoint; restore a matching backup and sync")


def reference(record, ref):
    require(isinstance(ref, dict) and ref == {"projectId": record["projectId"],
            "version": record["plan"]["version"], "hash": record["hash"]}
            and type(ref["version"]) is int, "stale plan reference")


def check_dispatch(root, state, request):
    schema(request, "runId planRef plan task")
    record = read(root)
    require(record, "missing private ledger")
    assert_identity(record, state)
    require(not recovery_pending(root), "sync the reconciled project before dispatch")
    check_sources(root, record)
    reference(record, request["planRef"])
    require(request["runId"] == record["runId"] and record["hash"] == digest(request["plan"]),
            "wrong run or changed specification/plan")
    require(record["status"] in ("APPROVED", "REWORK") and record["approval"] and
            not state.get("waitingForUser") and state.get("projectPlan") == project(record)
            and not any(row.get("status") in ("BLOCKED", "CANCELLED") for row in record["results"].values())
            and state.get("progressRevision") == record["progressRevision"], "not approved or stale projection")
    _, tasks = check_plan(record["plan"])
    require(ident(request["task"]) in tasks, "task outside approved scope")
    require(state.get("planProtocol") == 1 and ready(state), "approved stages required")
    require(any(t["id"] == request["task"] and t["status"] in ("ACTIVE", "IN_PROGRESS", "PENDING", "NOT_STARTED")
                for t in state.get("tasks", [])), "task blocked, closed or missing")
    return record["hash"]


def task_rows(plan):
    for step in plan["steps"]:
        for phase in step["phases"]:
            tasks = phase["tasks"]
            for i, key in enumerate(tasks, 1):
                suffix = f" ({i}/{len(tasks)})" if len(tasks) > 1 else ""
                yield {"id": key, "status": "PENDING", "title": phase["title"] + suffix}


def propose(old, state, change, now):
    schema(change, "op plan owner worker")
    plan = change["plan"]
    check_plan(plan)
    expected = old["plan"]["version"] + 1 if old else 1
    require(plan["version"] == expected, "new scope requires the next version")
    if old:
        require(old["owner"] == change["owner"], "different owner")
        require(ident(change["worker"]) == old["worker"], "different implementer, reconcile run first")
    return {"schema": 1, "runId": ident(state["runId"]), "projectId": ident(state["projectId"]),
            "owner": ident(change["owner"]), "worker": ident(change["worker"]),
            "plan": plan, "hash": digest(plan), "proposedAt": now, "approval": None,
            "status": "WAITING", "results": {}, "comparison": None, "longevity": None,
            "revision": None, "previous": old["hash"] if old else None,
            "decisions": list(old["decisions"]) if old else [], "rechecks": [],
            "agents": list(old["agents"]) if old else [],
            **({"testRecheck": True} if old and old.get("testRecheck") else {})}


def ready(state):
    gates = {s["id"]: s["status"] for s in state.get("stages", [])}
    return all(gates.get(k) in SUCCESS for k in ("g1", "spec", "g2", "plan"))


def revision(event):
    sha = event.get("candidateRevision")
    require(isinstance(sha, str) and SHA.fullmatch(sha), "verified facts need candidateRevision")
    return sha


def stamp_checks(state, event):
    for group in ("tasks", "stages"):
        supplied = {r["id"] for r in event.get(group, [])}
        for row in state.get(group, []):
            if row["id"] not in supplied or (group == "stages" and row["id"] not in DELIVERY):
                continue
            if row["status"] in SUCCESS:
                row["candidateRevision"] = revision(event)
            else:
                row.pop("candidateRevision", None)


def result(root, record, action, now, event):
    schema(action, "op target status actual", "evidence")
    key, status = ident(action["target"]), action["status"]
    needs, _ = check_plan(record["plan"])
    require(key in needs and status in ("ACTIVE", "BLOCKED", "VERIFIED", "CANCELLED"),
            "unknown result target or state")
    words(action, "actual")
    rows = record["results"]
    sha = revision(event) if status == "VERIFIED" else None
    if status == "VERIFIED":
        require(all(rows.get(i, {}).get("status") == "VERIFIED" and rows[i]["revision"] == sha for i in needs[key]),
                "verify each constituent and the combined outcome")
        require("evidence" in action, "verified outcome requires evidence")
    evidence = proof(root, action["evidence"]) if "evidence" in action else []
    if key in rows:
        record["rechecks"].append({"target": key, **rows[key]})
    rows[key] = {"actual": action["actual"], "status": status, "evidence": evidence, "at": now, "revision": sha}
    for parent in needs:
        if key in needs[parent] or (parent == "project" and key != "project"):
            if parent in rows:
                record["rechecks"].append({"target": parent, **rows.pop(parent)})
    if record["comparison"]:
        record["rechecks"].append({"comparison": record["comparison"], "longevity": record["longevity"]})
        record.update(comparison=None, longevity=None, revision=None)
    if status == "CANCELLED":
        record["status"] = "CANCELLED"


def require_results(root, record, sha):
    needs, _ = check_plan(record["plan"])
    require(needs.keys() == record["results"].keys(), "incomplete result map")
    for row in record["results"].values():
        require(row["status"] == "VERIFIED" and row.get("revision") == sha and
                proof(root, [e["file"] for e in row["evidence"]]) == row["evidence"],
                "incomplete or changed evidence")


def bind_checks(record, state, event):
    """Remember the revision of each new attestation. A later summary cannot re-stamp it."""
    previous = (record.get("recovery", {}).get("requirements") or {}).get("items", [])
    prior = {r["id"]: r for r in previous if "id" in r}
    sha = state.get("verifiedRevision")
    rows = (state.get("requirements") or {}).get("items", [])
    for row in rows:
        require(isinstance(row, dict), "invalid requirement row")
        old = prior.get(row.get("id"), {})
        if record["plan"]["version"] == 1 and "planHash" not in old:
            # Runs created before per-row version binding cannot have a predecessor at v1.
            row.setdefault("planHash", record["hash"])
        if row.get("status") == "VERIFIED" and "candidateRevision" not in row:
            # Accept the existing full-sync contract only at the transition to VERIFIED.
            if old.get("status") != "VERIFIED" and sha and not event:
                row["candidateRevision"] = sha
    if event.get("securityChecks"):
        current = {r["id"]: r for r in state["security"]["checks"]}
        bindings = record.setdefault("securityBindings", {})
        for change in event["securityChecks"]:
            key = change["id"]
            bindings.pop(key, None)
            if current[key]["status"] == "PASS":
                bindings[key] = [revision(event), digest(current[key])]


def check_requirements(record, state, sha):
    """Join mandatory IDs to their exact rows, covered by require_results on this SHA."""
    expected = {r["id"]: r["title"] for r in record["plan"]["spec"]["requirements"]}
    users = {k for k in expected if not k.startswith("S-")}
    req = state.get("requirements") or {}
    items = req.get("items", [])
    observed = {}
    for row in items:
        key = ident(row.get("id"))
        require(key in users and key not in observed, f"unknown or duplicate requirement {key}")
        observed[key] = row
    checks = {r["id"]: r for r in state.get("security", {}).get("checks", [])}
    for key, title in expected.items():
        if key in users:
            row = observed.get(key, {})
            require(row.get("title") == title and row.get("status") == "VERIFIED"
                    and row.get("candidateRevision") == sha and row.get("planHash") == record["hash"],
                    f"missing or stale requirement {key}")
        else:
            row = checks.get(key, {})
            require(row.get("title") == title and row.get("status") == "PASS" and row.get("requiredForRelease", True)
                    and record.get("securityBindings", {}).get(key) == [sha, digest(row)],
                    f"missing or stale check {key}")
    require(all(type(req.get(k)) is int and req[k] == len(users) for k in ("total", "verified")),
            "inconsistent requirement counts")


def required_tests(tests):
    pending = tests.get("status", "PENDING") in ("PENDING", "NOT_APPLICABLE") and not any(
        tests.get(k) for k in ("passed", "failed", "skipped"))
    return tests.get("requiredForRelease", not pending)


def tests_blocked(state, record=None):
    """An empty legacy counter is not a run. A failed required suite needs an actual rerun."""
    tests = state.get("tests", {})
    require(isinstance(tests, dict) and type(tests.get("requiredForRelease", True)) is bool,
            "invalid test report")
    require(all(type(tests.get(k, 0)) is int and 0 <= tests.get(k, 0) < 2**53
                for k in ("passed", "failed", "skipped")), "invalid test counts")
    status = tests.get("status", "PENDING")
    if not required_tests(tests):
        return bool(record and (record.get("testRecheck") or record.get("testsRequired")
                    or required_tests(record.get("recovery", {}).get("tests", {}))))
    board = state.get("projectPlan") or {}
    sha = state.get("verifiedRevision")
    return (status != "PASS" or bool(tests.get("failed")) or not tests.get("passed")
            or tests.get("planHash", board.get("hash")) != board.get("hash")
            or bool(sha and tests.get("candidateRevision", sha) != sha))


def bind_tests(record, state):
    """Bind first observations only. Do not re-stamp a prior pass after a revision change."""
    tests = state.get("tests", {})
    previous = record.get("recovery", {}).get("tests", {})
    blocked = tests_blocked(state, record)
    if blocked or required_tests(tests):
        record["testsRequired"] = True
    if required_tests(tests):
        tests.setdefault("planHash", record["hash"])
        sha = state.get("verifiedRevision")
        if sha:
            tests.setdefault("candidateRevision", sha)
    if previous != tests and previous:
        record["rechecks"].append({"tests": previous})
    if blocked:
        record["testRecheck"] = True
    else:
        record.pop("testRecheck", None)
    return blocked


def check_stages(state):
    require(not tests_blocked(state), "mandatory tests require a passing recheck")
    sha = state.get("verifiedRevision")
    require(sha and all(r.get("candidateRevision") == sha for r in state["stages"] if r["id"] in DELIVERY)
            and all(r.get("candidateRevision") == sha for r in state.get("tasks", [])), "stale task or gate revision")
    stages = {s["id"]: s["status"] for s in state["stages"]}
    require(all(stages.get(s) in SUCCESS for s in ("g1", "spec", "g2", "plan", *DELIVERY))
            and all(state.get(s) in SUCCESS for s in ("verification", "blindAcceptance"))
            and all(row["status"] in SUCCESS for row in state.get("tasks", []))
            and not state.get("waitingForUser"), "existing review, verification or blind acceptance incomplete")


def check_reports(root, record):
    for key in POST:
        report = record.get(key)
        if report:
            require(proof(root, [item["file"] for item in report["evidence"]]) == report["evidence"],
                    "independent report missing or changed")


def gate(root, record, state, action, now):
    schema(action, "op revision agent fresh status summary evidence", "coverage months")
    op = action["op"]
    words(action, "summary")
    require(isinstance(action["revision"], str) and SHA.fullmatch(action["revision"]), "expected full candidate SHA")
    require(action["fresh"] is True and ident(action["agent"]) not in (record["worker"], record["owner"]), "fresh agent required")
    require(action["status"] in ("PASS", "GAP", "BLOCKED"), "invalid decision")
    require(action["agent"] not in record["agents"], "new independent agent required")
    check_stages(state)
    require(state.get("verifiedRevision") == action["revision"], "verification belongs to a different candidate")
    if op == "comparison":
        require(record["status"] in ("APPROVED", "REWORK") and not record["comparison"],
                "comparison already recorded, reconcile findings first")
        record["revision"] = action["revision"]
    else:
        require(record["status"] == "MATCHED" and record["comparison"]["agent"] != action["agent"]
                and record["revision"] == action["revision"], "audit requires separate agent and matched revision")
    if action["status"] == "PASS":
        check_requirements(record, state, action["revision"])
        require_results(root, record, action["revision"])
        check_reports(root, record)
        if op == "comparison":
            expected = {key: [e["sha256"] for e in row["evidence"]] for key, row in record["results"].items()}
            require(action.get("coverage") == expected, "comparison must cover each result and its exact evidence")
        else:
            require(type(action.get("months")) is int and action["months"] >= 6, "need over five months of synthetic usage")
    record["agents"].append(action["agent"])
    record[op] = {"status": action["status"], "summary": action["summary"], "at": now,
                  "agent": action["agent"], "revision": action["revision"], "evidence": proof(root, action["evidence"])}
    if op == "comparison" and action.get("coverage"):
        record[op]["coverage"] = action["coverage"]
    if op == "longevity" and action.get("months"):
        record[op]["months"] = action["months"]
    if op == "comparison":
        record["status"] = "MATCHED" if action["status"] == "PASS" else "REWORK"
    else:
        record["status"] = "AUDITED" if action["status"] == "PASS" else "AUDIT_BLOCKED"


def prepare(root, original, event):
    """Restore an interrupted publish or reject a substituted projection before applying anything."""
    try:
        data = read(root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        if original.get("projectPlan"):
            raise MissingSource(LEDGER) from exc
        raise
    if not data:
        if "projectPlan" in original:
            raise MissingSource(LEDGER)
        return None
    assert_identity(data, original)
    require(not event or not recovery_pending(root), "sync the reconciled project before work")
    if original.get("recoveryIssue"):
        require(not event, "restore original files, then sync before work")
        if original.get("progressRevision") != data["progressRevision"] or original["projectPlan"]["hash"] != data["hash"]:
            raise MissingSource(LEDGER)
        # Repairing a file must never roll back a later required test failure.
        failure = copy.deepcopy(original.get("tests", {})) if tests_blocked(original, data) else None
        original.clear()
        original.update(copy.deepcopy(data["recovery"]))
        if failure is not None:
            original["tests"] = failure
    if data["progressRevision"] == original.get("progressRevision", 0) + 1:
        original.clear()
        original.update(copy.deepcopy(data["recovery"]))
    if original.get("progressRevision") != data["progressRevision"] or original.get("projectPlan") != project(data):
        if original.get("projectPlan"):
            raise MissingSource(LEDGER)
        raise ValueError("unreconciled dashboard, restore this run")
    return data


def transition(root, state, event, old, retry=False):
    """Apply a trusted controller decision, never infer one from projection text."""
    data = copy.deepcopy(old)
    event = {} if retry else event or {}
    action = event.get("planEvent", {})
    require(isinstance(action, dict), "invalid plan event")
    op = action.get("op")
    if event and state.get("planProtocol") == 1:
        require(ident(state["projectId"]) == event.get("projectId"), "foreign project")
    now = datetime.now(timezone.utc).isoformat()
    statuses = {s["id"]: s["status"] for s in state.get("stages", [])}
    start = any(r["status"] not in ("PENDING", "NOT_STARTED", "NOT_RUN", "BLOCKED")
                for group in ("tasks", "stages") for r in event.get(group, [])
                if group == "tasks" or r["id"] in DELIVERY + ("finish",))
    if op and op != "propose":
        require(old, "propose a plan first")
    if not data and not op:
        require(not event or "planProtocol" in state, "legacy run is read-only")
        require("planRef" not in event and "planEvent" not in event, "no matching plan")
        require(not (start and state.get("waitingForUser")), "pending user decision")
        if "planProtocol" in state:
            require(state["planProtocol"] == 1 and not start and state.get("deliveryStatus") != "COMPLETE"
                    and all(row.get("status") in ("PENDING", "NOT_STARTED", "BLOCKED", "NOT_RUN")
                            for row in state.get("tasks", []))
                    and all(statuses.get(k, "PENDING") in ("PENDING", "NOT_STARTED", "NOT_RUN", "BLOCKED")
                            for k in DELIVERY + ("finish",)), "approval required before execution")
        return None
    require(state.get("planProtocol") == 1 and ident(state.get("projectId")), "initialize this project's plan protocol")
    if data:
        assert_identity(data, state)
        if event:
            reference(data, event.get("planRef"))
    stamp_checks(state, event)
    test_regression = False
    if data and data["approval"] and op != "propose":
        bind_checks(data, state, event)
        test_regression = bind_tests(data, state)
        if test_regression:
            require(op not in POST and not (op == "result" and action.get("target") == "project"
                    and action.get("status") == "VERIFIED")
                    and not any(s["id"] in ("technical", "g4", "finish")
                    and s["status"] in SUCCESS | {"ACTIVE", "IN_PROGRESS"} for s in event.get("stages", [])),
                    "rerun mandatory tests before acceptance")
    if op == "propose":
        require(not start and not event.get("tasks") and all(statuses.get(k) in SUCCESS for k in ("g1", "spec", "g2")),
                "complete specification and G2 before proposing a plan")
        data = propose(old, state, action, now)
        state.update(tasks=[], verification="PENDING", blindAcceptance="PENDING", deliveryStatus="PENDING",
                     nextAction="Согласовать план", nextActionEn="Approve the plan", lastVerifiedCheckpoint=None)
        required = [dict(row, status="PENDING", planHash=data["hash"]) for row in data["plan"]["spec"]["requirements"]
                    if not row["id"].startswith("S-")]
        if old or not (state.get("requirements") or {}).get("total"):
            state["requirements"] = dict(total=len(required), verified=0, items=required)
        if old:
            # Keep unresolved findings. A previously successful check is history, not proof for vNext.
            security = state.get("security") or {}
            remaining = [row for row in security.get("checks", []) if row["status"] != "PASS"]
            state["security"] = dict(required=0, proved=0, blocked=0, checks=remaining)
            state["tests"] = dict(status="PENDING", passed=0, failed=0, skipped=0)
        state.pop("lastVerifiedCheckpointEn", None)
        state.pop("verifiedRevision", None)
        state["stages"] = [s for s in state["stages"] if s["id"] not in DELIVERY + ("finish", "plan")]
        state["stages"].append({"id": "plan", "status": "ACTIVE", "startedAt": now})
        version = data["plan"]["version"]
        state["waitingForUser"] = {"question": f"Согласовать план v{version} и начать работу?",
                                   "questionEn": f"Approve plan v{version} and start work?"}
    elif op == "approve":
        schema(action, "op user decision messageId")
        require(all(statuses.get(k) in SUCCESS for k in ("g1", "spec", "g2"))
                and statuses.get("plan") == "ACTIVE", "upstream gate changed before approval")
        require(data and data["status"] == "WAITING" and action["decision"] == "APPROVE"
                and action["user"] == data["owner"] and ident(action["messageId"]) not in data["decisions"]
                and not start, "explicit, unused user decision required for this version")
        data["decisions"].append(action["messageId"])
        data.update(approval={**action, "at": now, "hash": data["hash"]}, status="APPROVED")
        state.update(waitingForUser=None, tasks=list(task_rows(data["plan"])))
        for row in state["stages"]:
            if row["id"] == "plan":
                row.update(status="APPROVED", finishedAt=now)
        if "nextAction" not in event:
            state.update(nextAction="Начать первую фазу", nextActionEn="Start the first phase")
    elif op == "result":
        # A newly blocked phase and its question are one publication, never a dispatch.
        stopping = action.get("status") == "BLOCKED" and not start
        require(data and data["status"] in ("APPROVED", "REWORK") and
                (not state.get("waitingForUser") or stopping), "no approved work in this state")
        if data["comparison"]:
            state.update(verification="PENDING", blindAcceptance="PENDING")
            state.pop("verifiedRevision", None)
        result(root, data, action, now, event)
    elif op in POST:
        require(data and data["approval"], "approval required")
        gate(root, data, state, action, now)
        if op == "longevity" and "nextAction" not in event:
            if action["status"] == "GAP":
                state.update(nextAction="Рассмотрите замечания и согласуйте дальнейшую работу.",
                             nextActionEn="Review the findings and agree on the next work.")
            elif action["status"] == "BLOCKED":
                state.update(nextAction="Устраните препятствие из заключения и предложите новую версию плана для согласования.",
                             nextActionEn="Resolve the blocker in the report and propose a new plan version for approval.")
    else:
        require(not action and "planEvent" not in event, "unsupported plan action")
    require(data, "propose a plan first")
    security_regression = any(r.get("requiredForRelease", True) and r["status"] != "PASS"
                              for r in (state.get("security") or {}).get("checks", []))
    if data["approval"] and not ready(state):
        require(not start and op is None, "reconcile upstream gates before execution")
        data["status"] = "STALE"
    withdraw_tests = test_regression and data["status"] not in ("CANCELLED", "WAITING")
    if (data["status"] == "STALE" or withdraw_tests
            or (security_regression and data["status"] in ("MATCHED", "AUDITED", "AUDIT_BLOCKED"))):
        if data["comparison"]:
            data["rechecks"].append({"comparison": data["comparison"], "longevity": data["longevity"]})
            data.update(comparison=None, longevity=None, revision=None)
        if data["status"] != "STALE":
            data["status"] = "REWORK"
        state.update(verification="PARTIALLY_VERIFIED", deliveryStatus="PARTIALLY_VERIFIED", blindAcceptance="PENDING")
        state.pop("verifiedRevision", None)
        state["stages"] = [s for s in state["stages"] if s["id"] not in ("technical", "g4", "finish")]
        statuses = {s["id"]: s["status"] for s in state["stages"]}
        if withdraw_tests:
            if "project" in data["results"]:
                data["rechecks"].append({"target": "project", **data["results"].pop("project")})
            state.update(nextAction="Проверьте сбой обязательных тестов. Повторите тесты и приёмку текущей версии.",
                         nextActionEn="Review the required test failure. Rerun tests and acceptance on this revision.")
        else:
            state.update(nextAction="Повторно проверить условия приёмки", nextActionEn="Recheck acceptance conditions")
    _, tasks = check_plan(data["plan"])
    if data["approval"]:
        owned = [row.get("id") for row in state.get("tasks", [])]
        require(len(owned) == len(tasks) and set(owned) == tasks, "tasks differ from approved plan")
    if op != "propose" and statuses.get("finish") in ("ACTIVE", "IN_PROGRESS"):
        require(data["status"] == "AUDITED", "finish requires both project checks")
    if start:
        require(data["approval"] and ready(state) and not state.get("waitingForUser") and
                data["status"] in ("APPROVED", "REWORK", "AUDITED"), "execution blocked")
    if data["status"] in ("WAITING", "CANCELLED", "STALE"):
        require(not start, "execution before approval or after cancellation")
        if data["status"] == "WAITING" and op != "propose":
            require(all(statuses.get(k, "PENDING") in ("PENDING", "NOT_STARTED", "NOT_RUN", "BLOCKED")
                        for k in DELIVERY + ("finish",)), "execution before approval")
        if data["status"] == "WAITING":
            require(state.get("waitingForUser") and not state["tasks"] and
                    (op == "propose" or "waitingForUser" not in event), "consent is pending")
    if data["status"] in ("MATCHED", "AUDITED", "AUDIT_BLOCKED"):
        require(state.get("verifiedRevision") == data["revision"], "candidate changed after comparison")
        if data["status"] in ("MATCHED", "AUDITED"):
            check_requirements(data, state, data["revision"])
        require(not event.get("tasks") and all(s["id"] == "finish" for s in event.get("stages", [])),
                "frozen candidate, propose a new version for new work")
    if state.get("deliveryStatus") == "COMPLETE" or (op != "propose" and statuses.get("finish") in SUCCESS):
        require(data["status"] == "AUDITED", "both independent project checks required")
        check_stages(state)
        require_results(root, data, data["revision"])
        check_reports(root, data)
    state["projectPlan"] = project(data)
    return data


def historical_text(item):
    """Decode a superseded receipt for inspection, never in place of a live file."""
    if "text" in item:
        raw = item["text"].encode("utf-8")
    else:
        import base64
        import zlib
        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(item["zlib64"], validate=True), 16385)
        require(decoder.eof and not decoder.unused_data and len(raw) <= 16384, "invalid archived receipt")
    require(hashlib.sha256(raw).hexdigest() == item["sha256"], "archived receipt changed")
    return raw.decode("utf-8")


def compact_history(record):
    """Keep the name, original SHA and a lossless private copy. Live evidence stays plain."""
    for row in record["rechecks"]:
        for item in row.get("evidence", []):
            if len(item.get("text", "")) < 512:
                continue
            import base64
            import zlib
            raw = item["text"].encode("utf-8")
            encoded = base64.b64encode(zlib.compress(raw, 1)).decode("ascii")
            if len(encoded) < len(raw):
                item["zlib64"] = encoded
                del item["text"]


def persist(root, state, new, old, atomic_write):
    if not new:
        return
    if old and new["hash"] != old["hash"]:
        archive = root / ("plan-v%d.json" % old["plan"]["version"])
        require(not archive.is_symlink(), "linked archive")
        if archive.exists():
            raw = archive.read_bytes()
            require(archive_content(unpack_record(raw)) == archive_content(old), "history conflict")
        else:
            content = json.dumps(old, ensure_ascii=False, indent=2)
            atomic_write(archive, content)
            raw = content.encode("utf-8")
        new["archiveSha256"] = hashlib.sha256(raw).hexdigest()
    if state["progressRevision"] != new.get("progressRevision"):
        compact_history(new)
    new["progressRevision"] = state["progressRevision"]
    new["recovery"] = state
    # Ignore refresh-only diagnostics. Keep the sealed file byte-stable.
    if old and archive_content(new) == archive_content(old):
        return
    new.pop("seal", None)
    new["seal"] = digest(new)
    atomic_write(root / LEDGER, json.dumps(new, ensure_ascii=False, separators=(",", ":")))
