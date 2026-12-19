"""Run one approved, bounded browser observation. No answer or target on argv."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import secrets
import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import browser_runtime as runtime
import project_plan as pp
import sync_run_state as sync

QUESTION = "Как подключиться: Proxys.io (какой сохранённый профиль) или напрямую?"
DIRECT = "Напрямую"
PROFILE = "Proxys.io"


def parse_reply(text, case, nonce):
    """The owner chooses once. The controller supplies fresh, non-secret metadata."""
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict) or data.get("attempt") != nonce:
        raise ValueError
    required = {"attempt", "decision", "choice", "url", "expected", "authorized", "synthetic"}
    if case != "mobile":
        required.add("control")
    if data.get("choice") == PROFILE:
        required.add("alias")
        if not re.fullmatch(r"P-[0-9]{2,4}", data.get("alias", "")):
            raise ValueError
    elif data.get("choice") != DIRECT:
        raise ValueError
    if set(data) != required or data["synthetic"] is not True or data["authorized"] is not True:
        raise ValueError
    pp.ident(data["decision"])
    for key in ("expected", "control"):
        if key in data and not re.fullmatch(r"[a-zA-Z][\w-]{0,62}", data[key], re.ASCII):
            raise ValueError
    runtime.origin(data["url"])
    return data


class ChangedCriterion(ValueError):
    pass


class Attempt:
    def __init__(self, args):
        self.args = args
        self.key = args.task + "." + args.case
        self.nonce = secrets.token_hex(16)
        self.received = None
        self.stats = dict(stage="CHOICE", requests=0)

    def update(self, action, *, validate=False):
        a = self.args

        def change(state, record):
            pp.require(record and record["approval"] and record["status"] in ("APPROVED", "REWORK")
                       and record["approval"]["hash"] == record["hash"] == a.plan
                       and record["projectId"] == a.project and record["runId"] == a.run
                       and pp.SHA.fullmatch(a.revision) and pp.ready(state), "browser scope unavailable")
            found = [(step["id"], phase["id"]) for step in record["plan"]["steps"]
                     for phase in step["phases"] if a.task in phase["tasks"]]
            pp.require(len(found) == 1, "unbound phase")
            step, phase = found[0]
            rows = record.setdefault("visual", {})
            old = rows.get(self.key, {})
            waiting = state.get("waitingForUser") or {}
            owns = (waiting.get("browserAttempt") == old.get("attempt") and old.get("reason") == "CHOICE")
            if owns:
                state["waitingForUser"] = None
            if action == "begin" or validate:
                pp.require(not waiting or owns, "another decision pending")
                pp.check_dispatch(a.directory, state, dict(runId=a.run, task=a.task, plan=record["plan"],
                    planRef=dict(projectId=a.project, version=record["plan"]["version"], hash=a.plan)))
                pp.require(not any(record["results"].get(k, {}).get("status") in ("BLOCKED", "CANCELLED")
                                   for k in (phase, step, "project")), "phase blocked")
            if action == "begin":
                state["waitingForUser"] = dict(question=QUESTION,
                    questionEn="How should I connect: Proxys.io (which saved profile) or directly?",
                    browserAttempt=self.nonce)
                required = old.get("required", False) or not a.optional
                pp.update_visual_revision(record, state, a.revision)
                pp.archive_observation(record, old)
                if required:
                    pp.reopen_visual(record, state, phase, step)
                rows[self.key] = dict(projectId=a.project, runId=a.run, planHash=a.plan,
                    version=record["plan"]["version"], step=step, phase=phase, task=a.task,
                    revision=a.revision, scenario=a.case, required=required, attempt=self.nonce,
                    route="NONE", status="NOT_RUN", reason="CHOICE", stage="CHOICE", at=sync.now_iso())
            else:
                row = rows[self.key]
                pp.require(row["attempt"] == self.nonce and row["revision"] == a.revision
                           and record["visualRevision"] == a.revision and row["status"] == "NOT_RUN"
                           and row["reason"] in ("CHOICE", "RUNNING"), "superseded browser attempt")
                if validate and row["reason"] == "CHOICE":
                    pp.require(owns, "answer superseded")
                action(record, row)
            state.update(progressRevision=state["progressRevision"] + 1, updatedAt=sync.now_iso())
            state.pop("lastProgressDigest", None)

        sync.sync(a.directory, browser_update=change)

    def choose(self, reply):
        def claim(record, row):
            key = hashlib.sha256(reply["decision"].encode()).hexdigest()
            seen = record.setdefault("visualDecisions", [])
            pp.require(key not in seen and reply["decision"] not in record["decisions"], "old decision")
            intent = pp.digest([row["scenario"], reply["url"], reply.get("control"), reply["expected"]])
            bindings = record.setdefault("visualBindings", {})
            if bindings.setdefault(self.key, intent) != intent:
                raise ChangedCriterion
            seen.append(key)
            row.update(route=reply.get("alias", "DIRECT"), reason="RUNNING", stage="TARGET")
        self.update(claim, validate=True)

    def finish(self, result):
        def complete(record, row):
            status, reason, count = result
            if status == "PASS":
                pp.require(row["reason"] == "RUNNING" and count > 0 and reason == "OBSERVED",
                           "missing browser observation")
                if self.args.case in ("mobile", "navigation"):
                    pp.require(self.stats.get("completedRequests") == count, "incomplete browser observation")
                    row["completedRequests"] = count
            if self.received:
                used = record.setdefault("visualDecisions", [])
                if self.received not in used:
                    used.append(self.received)
            stage = self.stats.get("fault", self.stats["stage"])
            row.update(status=status, reason=reason, stage=stage, requests=count, at=sync.now_iso())
            receipt = json.dumps(row, ensure_ascii=False, sort_keys=True, indent=2)
            name = "evidence/browser-" + self.nonce + ".json"
            dest = self.args.directory / name
            pp.require(not dest.parent.is_symlink() and not dest.exists(), "unsafe receipt")
            dest.parent.mkdir(mode=0o700, exist_ok=True)
            sync.atomic_write(dest, receipt)
            row["evidence"] = pp.proof(self.args.directory, [name])
        self.update(complete, validate=result[0] in ("PASS", "FAIL"))


def check(args, input_stream):
    attempt = Attempt(args)
    attempt.update("begin")
    print(QUESTION, flush=True)
    print(json.dumps({"attempt": attempt.nonce}), flush=True)
    result = ("NOT_RUN", "NO_ANSWER", 0)
    try:
        line = input_stream.readline(4097)
        if line.strip():
            attempt.stats["stage"] = "CONSENT"
            result = ("NOT_RUN", "INVALID", 0)
            if len(line) <= 4096:
                raw = json.loads(line)
                if isinstance(raw, dict) and isinstance(raw.get("decision"), str):
                    attempt.received = hashlib.sha256(raw["decision"].encode()).hexdigest()
                reply = parse_reply(line, args.case, attempt.nonce)
                attempt.choose(reply)
                result = runtime.run(reply, args.case, attempt.nonce, attempt.stats)
    except ChangedCriterion:
        result = ("NOT_RUN", "CHANGED", 0)
    except KeyboardInterrupt:
        result = ("NOT_RUN", "CANCELLED", attempt.stats["requests"])
    except (ValueError, TypeError, RecursionError, UnicodeError):
        pass
    except Exception:
        result = ("NOT_RUN", "UNAVAILABLE", attempt.stats["requests"])
    try:
        attempt.finish(result)
    except (ValueError, sync.StateError):
        attempt.stats.update(stage="SCOPE", fault="SCOPE")
        result = ("NOT_RUN", "SCOPE", result[2])
        attempt.finish(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for field in ("project", "run", "plan", "task", "revision"):
        parser.add_argument(field)
    parser.add_argument("case", choices=("form", "navigation", "mobile"))
    parser.add_argument("--optional", action="store_true", help="Supplementary observation only")
    args = parser.parse_args()
    try:
        pp.require((args.directory / pp.LEDGER).is_file(), "no run")
        with closing(sqlite3.connect(args.directory / ".browser.lock", timeout=0)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            status, reason, count = check(args, sys.stdin)
    except (Exception, KeyboardInterrupt):
        status, reason, count = "NOT_RUN", "SCOPE", 0
    print(json.dumps(dict(status=status, reason=reason, requests=count)), flush=True)
    return {"PASS": 0, "FAIL": 1, "NOT_RUN": 2}[status]


if __name__ == "__main__":
    # Background shells can leave SIGINT ignored. A controller's explicit cancel
    # must still reach this one-shot process and preserve its local measurements.
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    sys.exit(main())
