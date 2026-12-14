"""Reproducible, synthetic project plans and workflow tests. No network or installed plugin."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import project_plan as pp
import sync_run_state as sync


def sample(large=False):
    content = {
        "version": 1, "size": "large" if large else "small",
        "spec": {"id": "catalog-v1" if large else "export-v1", "requirements": []},
        "steps": [],
        "outcome": {"expected": "Покупатель находит товар и сохраняет выбор" if large else "Две строки без потери кириллицы",
                    "proof": "Отчёт сквозной проверки", "accept": "Пройти весь путь с контрольным набором"},
    }
    names = ["Поиск по названию", "Фильтры", "Сортировка", "Страницы", "Карточка товара",
             "Наличие", "Сравнение", "Избранное", "Корзина", "Сохранение выбора"] if large else ["Сохранить заказы в CSV"]
    for i, title in enumerate(names, 1):
        req = f"U-{i:02d}"
        content["spec"]["requirements"].append({"id": req, "title": title})
        unit = {"kind": "ui" if large else "other", "title": title, "work": "Подготовить и проверить раздел «" + title + "»" if large else "Выгрузить заказы в UTF-8",
                "expected": "Показана одна подходящая лампа" if large else "Заголовок и две строки заказов",
                "proof": "Отчёт проверки каталога" if large else "Файл orders.csv",
                "accept": "Сверить с контрольным набором из двух товаров" if large else "Открыть файл и сравнить две записи с входом",
                "demo": {"click": "Ввести «Лампа» и нажать «Найти»", "see": "Осталась лампа, стол скрыт"} if large else
                        {"input": "Лампа, Стол", "action": "Экспортировать CSV", "output": "Два заказа в исходном порядке"}}
        phases = [dict(copy.deepcopy(unit), id=f"P{i}-{n}", requirements=[req], tasks=[f"T{i}-{n}"],
                       title=t) for n, t in enumerate(["Подготовить данные", "Обновить интерфейс", "Проверить результат"]
                                                      if large else ["Экспортировать записи"], 1)]
        content["steps"].append(dict(unit, id=f"S{i}", phases=phases,
            combine="Сопоставить данные и видимый результат" if large else "Одна выгрузка закрывает задачу",
            alternative={"option": "Отдельный сервис", "time": "Текущий модуль не требует развёртывания",
                         "risk": "Меньше точек отказа", "reversal": "Откат одним изменением",
                         "complexity": "Используем готовый интерфейс без второго хранилища"}))
    return content


def initialize(path, project="shop", mode="ASSISTED"):
    path.mkdir(exist_ok=True, parents=True)
    (path / "evidence").mkdir(exist_ok=True)
    (path / sync.HTML_FILE).write_text(sync.TEMPLATE.read_text(encoding="utf8"), encoding="utf8")
    state = dict(planProtocol=1, runId="run1", projectId=project, title="Каталог" if project == "shop" else "Экспорт заказов",
                 mode=mode, locale="ru", progressRevision=0, tasks=[], stageOrder=list(sync.DEFAULT_STAGE_ORDER),
                 stages=[dict(id=i, status="PASS") for i in ("source", "g1", "spec", "g2")])
    (path / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")


def current(root):
    return sync.load_state(root / sync.STATE_FILE)[1]


def ref(state):
    board = state["projectPlan"]
    return dict(projectId=state["projectId"], version=board["plan"]["version"], hash=board["hash"])


def event(root, action=None, **changes):
    s = current(root)
    payload = dict(runId=s["runId"], expectedRevision=s["progressRevision"], **changes)
    if s.get("planProtocol") == 1:
        payload.update(projectId=s["projectId"])
        payload.setdefault("candidateRevision", "a"*40)
    if s.get("projectPlan"):
        payload["planRef"] = ref(s)
    if action:
        payload["planEvent"] = action
    return payload


def send(root, action=None, **changes):
    return sync.sync(root, event(root, action, **changes))[1]


def propose(root, plan):
    return send(root, dict(op="propose", plan=plan, owner="owner", worker="builder"))


def approve(root, message="reply-1"):
    return send(root, dict(op="approve", decision="APPROVE", user="owner", messageId=message))


def outcome(target="P1-1", text="Проверены две строки", file="orders.csv"):
    return dict(op="result", target=target, status="VERIFIED", actual=text, evidence=["evidence/" + file])


def check(root, plan):
    s = current(root)
    return pp.check_dispatch(root, s, dict(runId="run1", planRef=ref(s), plan=plan, task="T1-1"))


def gate(op="comparison", agent="A", revision="a" * 40, **extra):
    return dict(dict(op=op, revision=revision, agent=agent, fresh=True, status="PASS",
                     summary="Synthetic protocol fixture", evidence=["evidence/receipt.txt"]), **extra)


class ProjectPlans(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.new_run("default")

    def new_run(self, name, mode="ASSISTED"):
        self.root = Path(self.tmp.name) / name
        self.plan = sample()
        initialize(self.root, mode=mode)
        (self.root / "evidence/orders.csv").write_text("id,name\n1,Лампа\n2,Стол\n", encoding="utf8")
        (self.root / "evidence/receipt.txt").write_text("Synthetic gate test", encoding="utf8")

    def reject(self, payload):
        before = {p: p.read_bytes() for p in self.root.iterdir() if p.is_file() and "lock" not in p.name}
        with self.assertRaises(ValueError):
            sync.sync(self.root, payload)
        for path, body in before.items():
            self.assertEqual(body, path.read_bytes())

    def test_minimum_and_maximum(self):
        for big, count in ((False, 1), (True, 30)):
            self.assertEqual(len(pp.check_plan(sample(big))[1]), count)
        for kind in ("empty", "extra", "zero", "four", "size", "proof", "link", "duplicate", "reason", "demo"):
            with self.subTest(kind=kind):
                p = sample(True)
                steps = p["steps"]
                first = steps[0]
                if kind == "empty": steps.clear()
                if kind == "extra": steps.append(first)
                if kind == "zero": first["phases"].clear()
                if kind == "four": first["phases"].append(first["phases"][0])
                if kind == "size": p["size"] = "small"
                if kind == "proof": first["proof"] = ""
                if kind == "link": p["spec"]["requirements"].append({"id":"U-extra","title":"New"})
                if kind == "duplicate": first["phases"][0]["id"] = "S1"
                if kind == "reason": first["alternative"]["risk"] = "-"
                if kind == "demo": first["phases"][0]["demo"].pop("see")
                with self.assertRaises(ValueError): pp.check_plan(p)

    def test_all_modes_and_history(self):
        for mode in ("ASSISTED", "INTERVIEW", "FULL_AUTO"):
            with self.subTest(mode=mode):
                root = self.root / mode
                initialize(root, mode=mode)
                with self.assertRaises(ValueError):
                    send(root, stages=[dict(id="implementation", status="ACTIVE")])
                self.assertTrue(propose(root, self.plan)["waitingForUser"])
                with self.assertRaises(ValueError): check(root, self.plan)
                with self.assertRaises(ValueError): send(root, tasks=[dict(id="T1-1", title="Orders", status="ACTIVE")])
                with self.assertRaises(ValueError):
                    send(root, dict(op="approve", decision="APPROVE", user="someone", messageId="x"))
                approve(root)
                check(root, self.plan)
                changed = copy.deepcopy(self.plan)
                changed["outcome"]["expected"] = "Three orders"
                with self.assertRaises(ValueError): check(root, changed)
                with self.assertRaises(ValueError): propose(root, changed)
                changed.update(version=2, changes="Three orders")
                propose(root, changed)
                with self.assertRaises(ValueError): approve(root)
                with self.assertRaises(ValueError): check(root, self.plan)
                approve(root, "reply-2")
                check(root, changed)
                self.assertEqual(json.loads((root / "plan-v1.json").read_text())["plan"], self.plan)

    def test_isolation_retries_and_recovery(self):
        root = self.root
        propose(root, self.plan)
        other = root / "elsewhere"
        initialize(other, "other")
        propose(other, self.plan)
        approve(other)
        approve(root)
        payload = event(root, dict(op="result", status="BLOCKED", target="P1-1", actual="Нет строк"))
        before = (root / sync.STATE_FILE).read_bytes()
        sync.sync(root, payload)
        sync.sync(root, payload)
        self.assertEqual(current(root)["progressRevision"], 3)
        (root / sync.STATE_FILE).write_bytes(before)
        sync.sync(root)
        self.assertEqual(current(root)["projectPlan"]["results"]["P1-1"]["actual"], "Нет строк")
        self.assertEqual(current(other)["projectPlan"]["results"], {})
        self.reject(event(other, outcome()))
        self.reject(dict(payload, expectedRevision=0))
        self.reject(event(root, outcome(file="missing.txt")))
        self.reject(event(root, outcome(file="../secret.txt")))
        self.reject(event(root, outcome("S1")))
        self.reject(event(root, dict(op="result", status="VERIFIED", target="P1-1", actual="empty")))
        self.reject(event(root, tasks=[dict(id="bad", title="bad", status="ACTIVE")]))

    def close(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        self.deliver()

    def deliver(self):
        root = self.root
        for target in ("P1-1", "S1", "project"):
            send(root, outcome(target))
        send(root, stages=[dict(id=k, status="PASS") for k in pp.DELIVERY],
             tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="Two rows")
        self.verify("a"*40)

    def verify(self, revision):
        root = self.root
        state = current(root)
        state.update(verification="PASS", blindAcceptance="PASS", verifiedRevision=revision)
        requirements = state["requirements"]
        for row in requirements["items"]:
            row.update(status="VERIFIED", candidateRevision=revision)
        requirements["verified"] = len(requirements["items"])
        (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
        sync.sync(root)

    def comparison(self):
        results = current(self.root)["projectPlan"]["results"]
        return gate(coverage={k: [e["sha256"] for e in v["evidence"]] for k, v in results.items()})

    def test_required_rows_before_comparison_and_finish(self):
        for boundary in ("comparison", "finish"):
            for case in ("0/1", "false count", "missing", "duplicate", "wrong revision", "wrong ID"):
                with self.subTest(boundary=boundary, case=case):
                    self.new_run(boundary + "-" + case.replace("/", "-"))
                    self.close()
                    root = self.root
                    if boundary == "finish":
                        send(root, self.comparison())
                        send(root, gate("longevity", "B", months=6))
                        payload = event(root, stages=[dict(id="finish", status="COMPLETE")])
                    else:
                        payload = event(root, self.comparison())
                    # Simulate changes to controller-owned rows, keeping the plan and files intact.
                    state = current(root)
                    req = state["requirements"]
                    rows = req["items"]
                    self.assertEqual([r["id"] for r in rows], ["U-01"])
                    if case in ("0/1", "false count"):
                        rows[0].update(status="PENDING")
                        req["verified"] = 0 if case == "0/1" else 1
                    elif case == "missing":
                        rows.clear()
                        req.update(total=0, verified=0)
                    elif case == "duplicate":
                        rows.append(rows[0].copy())
                        req.update(total=2, verified=2)
                    elif case == "wrong revision":
                        rows[0]["candidateRevision"] = "b" * 40
                    else:
                        rows[0]["id"] = "U-02"
                    (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
                    self.reject(payload)

    def security_plan_change(self):
        root = self.root
        for version, key in ((1, "S-01"), (2, "S-02")):
            plan = sample()
            if version == 2:
                plan.update(version=2, changes="Replace S-01 with S-02")
            plan["spec"]["requirements"].append(dict(id=key, title="Local check"))
            plan["steps"][0]["phases"][0]["requirements"].append(key)
            propose(root, plan)
            approve(root, "reply-" + str(version))
            if version == 1:
                self.pass_security(key, "a" * 40)

    def pass_security(self, key, revision):
        send(self.root, candidateRevision=revision, securityChecks=[
            dict(id=key, title="Local check", status="PASS", summary="Synthetic check")])

    def test_old_security_check_cannot_cover_new_plan(self):
        self.security_plan_change()
        # Missing S-02 can already block the delivery gates.
        with self.assertRaises(ValueError):
            self.deliver()
            send(self.root, self.comparison())

    def test_security_check_on_other_revision(self):
        self.security_plan_change()
        self.pass_security("S-02", "b" * 40)
        with self.assertRaises(ValueError):
            self.deliver()
            send(self.root, self.comparison())

    def test_current_security_check_and_loss_before_complete(self):
        self.security_plan_change()
        self.pass_security("S-02", "a" * 40)
        self.deliver()
        root = self.root
        send(root, self.comparison())
        send(root, gate("longevity", "B", months=6))
        state = send(root, stages=[dict(id="finish", status="COMPLETE")])
        state["deliveryStatus"] = "COMPLETE"
        path = root / sync.STATE_FILE
        path.write_text(sync.render_state("", state), encoding="utf8")
        self.assertEqual(sync.sync(root)[1]["deliveryStatus"], "COMPLETE")
        state = current(root)
        checks = state["security"]["checks"]
        self.assertIn("S-02", [r["id"] for r in checks])
        state["security"]["checks"] = [r for r in checks if r["id"] != "S-02"]
        path.write_text(sync.render_state("", state), encoding="utf8")
        with self.assertRaises(ValueError):
            sync.sync(root)

    def test_order_independence_and_missing_evidence(self):
        self.close()
        root = self.root
        for action in (gate("longevity"), gate(agent="builder"), gate(fresh=False)):
            self.reject(event(root, action))
        self.reject(event(root, stages=[dict(id="finish",status="COMPLETE")]))
        send(root, gate(status="GAP"))
        self.reject(event(root, gate("longevity", "B")))
        self.reject(event(root, outcome("project"), candidateRevision="b"*40))
        for target in ("P1-1", "S1", "project"):
            send(root, outcome(target), candidateRevision="b"*40)
        self.verify("b" * 40)
        self.reject(event(root, gate(agent="C", revision="b"*40)))
        send(root, candidateRevision="b"*40, stages=[dict(id=k, status="PASS") for k in pp.DELIVERY],
             tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="Rechecked")
        coverage = {k: [e["sha256"] for e in v["evidence"]] for k,v in current(root)["projectPlan"]["results"].items()}
        self.reject(event(root, gate(revision="b"*40)))
        self.reject(event(root, gate(revision="a"*40, coverage=coverage)))
        self.reject(event(root, gate(revision="b"*40, coverage=coverage)))
        send(root, gate(agent="C", revision="b"*40, coverage=coverage))
        self.reject(event(root, gate("longevity", "C", "b"*40, months=6)))
        self.reject(event(root, gate("longevity", "B", "a"*40)))
        self.reject(event(root, gate("longevity", "B", "b"*40, months=5)))
        send(root, gate("longevity", "B", "b"*40, months=6))
        self.assertEqual(current(root)["projectPlan"]["status"], "AUDITED")
        (root / "evidence/orders.csv").write_text("changed")
        self.reject(event(root, stages=[dict(id="finish",status="COMPLETE")]))

    def test_all_event_identity_and_complete_task_register(self):
        root = self.root
        plan = sample(True)
        wrong = event(root, dict(op="propose", plan=plan, owner="owner", worker="builder"))
        self.reject(dict(wrong, projectId="another"))
        propose(root, plan)
        approve(root)
        security = event(root, securityChecks=[dict(id="S-01", title="Local", status="PASS", summary="Done")])
        self.reject(dict(security, projectId="another"))
        self.reject(dict(security, planRef=dict(security["planRef"], projectId="another")))
        state = send(root, tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="First only")
        self.assertEqual(len(state["tasks"]), 30)
        self.assertEqual(sum(t["status"] in pp.SUCCESS for t in state["tasks"]), 1)
        self.assertIn("3%", sync.render_summary(state))
        for count in (0, 29):
            short = dict(state, tasks=state["tasks"][:count])
            with self.assertRaises(ValueError):
                pp.transition(root,short,None,pp.read(root))

    def test_reopen_quarantines_missing_or_replaced_sources(self):
        root = self.root
        phase = self.plan["steps"][0]["phases"][0]
        phase["tasks"].append("T1-2")
        propose(root, self.plan)
        approve(root)
        send(root, outcome(), tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="CSV")
        path = root / "evidence/orders.csv"
        saved = path.read_bytes()
        sealed = (root / pp.LEDGER).read_bytes()
        request = dict(runId="run1", planRef=ref(current(root)), plan=self.plan, task="T1-2")
        for replacement in (None, saved.replace(b"1,", b"3,")):
            if replacement is None:
                path.unlink()
            else:
                path.write_bytes(replacement)
            with self.assertRaises(ValueError):
                pp.check_dispatch(root, current(root), request)
            self.reject(event(root, tasks=[dict(id="T1-2", status="ACTIVE")]))
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "orders.csv"):
                    sync.sync(root)
                state = current(root)
                self.assertEqual(state["projectPlan"]["results"]["P1-1"]["status"], "BLOCKED")
                self.assertEqual(state["tasks"][0]["status"], "BLOCKED")
                self.assertIn("orders.csv", state["nextAction"])
                self.assertNotIn("1,Лампа", (root / sync.HTML_FILE).read_text())
                self.assertEqual((root / pp.LEDGER).read_bytes(), sealed)
            path.write_bytes(saved)
            # A restored file still needs an explicit refresh before dispatch.
            with self.assertRaises(ValueError):
                pp.check_dispatch(root, current(root), request)
            sync.sync(root)
            self.assertEqual(current(root)["projectPlan"]["results"]["P1-1"]["status"], "VERIFIED")
            pp.check_dispatch(root, current(root), request)

    def test_missing_independent_report_at_reopen(self):
        self.close()
        root = self.root
        send(root, self.comparison())
        report = root / "evidence/receipt.txt"
        original = report.read_bytes()
        report.unlink()
        with self.assertRaisesRegex(ValueError, "receipt.txt"):
            sync.sync(root)
        self.assertEqual(current(root)["projectPlan"]["comparison"]["status"], "BLOCKED")
        report.write_bytes(original)
        sync.sync(root)
        send(root, gate("longevity", "B", months=6))

    def test_mixed_restore_keeps_sources_and_hides_both_projects(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        other = root / "neighbor"
        initialize(other, "foreign-project")
        propose(other, self.plan)
        approve(other)
        for name in (sync.STATE_FILE, pp.LEDGER):
            with self.subTest(source=name):
                source = root / name
                good = source.read_bytes()
                source.write_bytes((other / name).read_bytes())
                pair = [root / sync.STATE_FILE, root / pp.LEDGER]
                before = [p.read_bytes() for p in pair]
                for payload in (event(root, outcome()), None, None):
                    with self.assertRaisesRegex(ValueError, "projectId.*runId"):
                        sync.sync(root, payload)
                    self.assertEqual(before, [p.read_bytes() for p in pair])
                    html = (root / sync.HTML_FILE).read_text(encoding="utf8")
                    for value in ("foreign-project", "Экспорт заказов", "Каталог", "orders.csv"):
                        self.assertNotIn(value, html)
                    self.assertIn("Сверьте", html)
                    self.assertIn('"recoveryConflict":true', html)
                    with self.assertRaises(ValueError):
                        check(root, self.plan)
                source.write_bytes(good)
                with self.assertRaises(ValueError):
                    check(root, self.plan)
                sync.sync(root)
                check(root, self.plan)
                self.assertEqual((root / pp.LEDGER).read_bytes(), good if name == pp.LEDGER else before[1])
                html = (root / sync.HTML_FILE).read_text(encoding="utf8")
                self.assertIn("Каталог", html)
                self.assertNotIn("foreign-project", html)
                self.assertNotIn('"recoveryConflict":true', html)

    def test_missing_ledger_hides_stale_confirmation_until_restored(self):
        self.close()
        root = self.root
        p = root / pp.LEDGER
        old = p.read_bytes()
        p.unlink()
        with self.assertRaises(ValueError):
            sync.sync(root)
        self.assertEqual(current(root)["projectPlan"]["status"], "BLOCKED")
        self.assertFalse(p.exists())
        p.write_bytes(old)
        sync.sync(root)
        self.assertEqual(current(root)["projectPlan"]["results"]["project"]["status"], "VERIFIED")

    def test_same_sha_cannot_reuse_earlier_plan_or_wrong_control(self):
        self.close()
        root = self.root
        v1 = current(root)["requirements"]
        plan = copy.deepcopy(self.plan)
        plan.update(version=2, changes="Verify exact fields")
        phase = plan["steps"][0]["phases"][0]
        phase.update(accept="Each field matches")
        phase["requirements"].append("S-02")
        plan["spec"]["requirements"].append(dict(id="S-02", title="Local check"))
        propose(root, plan)
        approve(root, "yes-v2")
        self.pass_security("S-02", "a" * 40)
        self.deliver()
        state = current(root)
        good = state["requirements"]
        state["requirements"] = v1
        path = root / sync.STATE_FILE
        path.write_text(sync.render_state("", state), encoding="utf8")
        self.reject(event(root, self.comparison()))
        state["requirements"] = good
        path.write_text(sync.render_state("", state), encoding="utf8")
        send(root, securityChecks=[dict(id="S-02", title="Unrelated", status="PASS", summary="Different")])
        self.reject(event(root, self.comparison()))
        self.pass_security("S-02", "a" * 40)
        send(root, self.comparison())

    def test_require_past_verified_receipts_including_compressed(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        path = root / "evidence/first.txt"
        saved = b"original " * 140
        path.write_bytes(saved)
        send(root, outcome(file=path.name))
        send(root, outcome())
        sync.sync(root)
        self.assertIn("zlib64", pp.read(root)["rechecks"][0]["evidence"][0])
        for replacement in (None, b"edited"):
            if replacement:
                path.write_bytes(replacement)
            else:
                path.unlink()
            with self.assertRaises(ValueError):
                check(root, self.plan)
            self.reject(event(root, tasks=[dict(id="T1-1", status="ACTIVE")]))
            with self.assertRaisesRegex(ValueError, "first.txt"):
                sync.sync(root)
            path.write_bytes(saved)
            sync.sync(root)
            check(root, self.plan)

    def test_reverted_ledger_and_missing_source_with_security(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        path = root / pp.LEDGER
        old = path.read_bytes()
        self.pass_security("S-01", "a" * 40)
        self.deliver()
        send(root, self.comparison())
        send(root, gate("longevity", "B", months=6))
        send(root, stages=[dict(id="finish", status="COMPLETE")])
        for file, wrong in ((path, old), (root / "evidence/orders.csv", b"changed")):
            saved = file.read_bytes()
            file.write_bytes(wrong)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    sync.sync(root)
                self.assertEqual(file.read_bytes(), wrong)
                state = current(root)
                self.assertEqual(state["deliveryStatus"], "BLOCKED")
                self.assertEqual(state["security"]["checks"][0]["status"], "BLOCKED")
                self.assertIn(file.name, state["nextAction"])
                self.assertIn("Нужно восстановить файлы", sync.render_summary(state))
            file.write_bytes(saved)
            sync.sync(root)
            self.assertEqual(current(root)["projectPlan"]["status"], "AUDITED")

    def test_retry_after_normalization(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        send(root, stages=[dict(id="implementation", status="PASS")])
        send(root, stages=[dict(id="review", status="ACTIVE")])
        state = current(root)
        next(s for s in state["stages"] if s["id"] == "implementation")["finishedAt"] = None
        (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
        sync.sync(root)
        self.assertTrue(current(root)["stateIntegrity"]["normalizations"])
        path = root / "plan-v1.json"
        before = (root / pp.LEDGER).read_bytes()
        path.write_bytes(before)
        sync.sync(root)
        self.assertFalse(current(root)["stateIntegrity"]["normalizations"])
        self.assertEqual(propose(root, dict(self.plan, version=2, changes="Additional field"))["projectPlan"]["status"], "WAITING")
        self.assertEqual(path.read_bytes(), before)

    def test_blocked_audit_next_action_preserves_prior_report(self):
        self.close()
        root = self.root
        send(root, self.comparison())
        state = send(root, gate("longevity", "B", status="BLOCKED", months=6))
        self.reject(event(root, gate("longevity", "C", months=6)))
        proposal = propose(root, dict(self.plan, version=2, changes="Resolve the audit blocker"))
        self.assertEqual(proposal["projectPlan"]["status"], "WAITING")
        archive = pp.unpack_record((root / "plan-v1.json").read_bytes())
        self.assertEqual(archive["longevity"], state["projectPlan"]["longevity"])
        self.assertIn("новую версию плана", state["nextAction"])
        self.assertIn("new plan version", state["nextActionEn"])

    def test_gap_label_is_distinct_from_blocked_audit(self):
        for verdict, label in [("GAP", "Аудит завершён с замечаниями"), ("BLOCKED", "Аудит приостановлен")]:
            self.new_run(verdict)
            self.close()
            send(self.root, self.comparison())
            state = send(self.root, gate("longevity", "B", status=verdict, months=6))
            self.assertIn(label, sync.render_summary(state))
            self.assertIn("согласуйте" if verdict == "GAP" else "препятствие", state["nextAction"])
            self.assertIn("Есть расхождения" if verdict == "GAP" else "Заблокировано", sync.render_summary(state))
            self.reject(event(self.root, stages=[dict(id="finish", status="COMPLETE")]))

    def test_interrupted_archive_and_history_chain(self):
        self.close()
        root = self.root
        old = pp.read(root)
        path = root / "plan-v1.json"
        path.write_bytes((root / pp.LEDGER).read_bytes())
        before = path.read_bytes()
        sync.sync(root)
        v2 = dict(self.plan, version=2, changes="New format")
        propose(root, v2)
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(current(root)["projectPlan"]["status"], "WAITING")
        approve(root, "v2-yes")
        check(root, v2)
        for bad in (None, before + b" ", before.replace(b"orders", b"alerts")):
            if bad is None:
                path.unlink()
            else:
                path.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "plan-v1.json"):
                sync.sync(root)
            with self.assertRaises(ValueError):
                check(root, v2)
            path.write_bytes(before)
            sync.sync(root)
            check(root, v2)
        other = copy.deepcopy(old)
        other["results"]["project"]["actual"] = "Different result"
        other.pop("seal")
        other["seal"] = pp.digest(other)
        path.write_text(json.dumps(other))
        with self.assertRaisesRegex(ValueError, "plan-v1.json"):
            sync.sync(root)

    def test_history_roundtrip_and_refresh_without_rewriting_facts(self):
        root = self.root
        propose(root, self.plan)
        approve(root)
        for n in range(5):
            name = f"day-{n}.txt"
            text = f"День {n}\n" + ("Лампа,2\n" * 640)
            (root / "evidence" / name).write_text(text, encoding="utf8")
            send(root, dict(op="result", target="P1-1", status="ACTIVE",
                            actual=f"Import {n}", evidence=["evidence/" + name]))
        history = pp.read(root)["rechecks"]
        self.assertEqual(len(history), 4)
        self.assertLess(len(json.dumps(history).encode()), 8192)
        for entry in history:
            item = entry["evidence"][0]
            self.assertEqual(pp.historical_text(item), (root / item["file"]).read_text(encoding="utf8"))
        saved = (root / pp.LEDGER).read_bytes()
        sync.sync(root)
        self.assertEqual((root / pp.LEDGER).read_bytes(), saved)

    def test_legacy_snapshot_is_read_only(self):
        root = self.root
        state = current(root)
        del state["planProtocol"]
        (root / sync.STATE_FILE).write_text(sync.render_state("", state))
        before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
        sync.sync(root)
        self.reject(event(root, stages=[dict(id="implementation", status="ACTIVE")]))
        self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()})

    def test_revoked_approval(self):
        for sid in ("g1", "spec", "g2", "plan"):
            root = self.root / sid
            initialize(root)
            propose(root, self.plan)
            approve(root)
            send(root, stages=[dict(id=sid, status="BLOCKED")])
            with self.assertRaises(ValueError): check(root, self.plan)
            send(root, stages=[dict(id=sid, status="PASS")])
            with self.assertRaises(ValueError): check(root, self.plan)

    def report_tests(self, **tests):
        state = dict(current(self.root), tests=tests)
        (self.root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
        return sync.sync(self.root)[1]

    def test_required_test_before_between_and_after_reviews(self):
        for moment in ("before", "between", "after"):
            with self.subTest(moment=moment):
                self.new_run(moment)
                self.close()
                root = self.root
                self.report_tests(status="PASS", passed=1, failed=0)
                if moment != "before":
                    send(root, self.comparison())
                if moment == "after":
                    send(root, gate("longevity", "B", months=6))
                    send(root, stages=[dict(id="finish", status="COMPLETE")])
                    state = dict(current(root), deliveryStatus="COMPLETE")
                    (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
                    sync.sync(root)
                state = self.report_tests(status="FAIL", passed=0, failed=1)
                self.assertEqual(state["deliveryStatus"], "PARTIALLY_VERIFIED")
                self.assertEqual(state["projectPlan"]["status"], "REWORK")
                self.assertNotIn("verifiedRevision", state)
                self.assertNotIn("project", state["projectPlan"]["results"])
                self.assertFalse({"technical", "g4", "finish"} & {s["id"] for s in state["stages"]})
                self.assertIsNone(state["projectPlan"]["comparison"])
                self.assertIsNone(state["projectPlan"]["longevity"])
                before = (root / pp.LEDGER).read_bytes()
                sync.sync(root)
                self.assertEqual((root / pp.LEDGER).read_bytes(), before)
                self.reject(event(root, self.comparison()))
                self.reject(event(root, outcome("project")))
                self.reject(event(root, gate("longevity", "B2", months=6)))
                self.reject(event(root, stages=[dict(id="finish", status="COMPLETE")]))
                self.report_tests(status="PASS", passed=1, failed=0, candidateRevision="a"*40)
                self.reject(event(root, dict(self.comparison(), agent="A2")))
                send(root, outcome("project"))
                send(root, stages=[dict(id=k, status="PASS") for k in ("technical", "g4")])
                self.verify("a"*40)
                send(root, dict(self.comparison(), agent="A2"))
                send(root, gate("longevity", "B2", months=6))
                send(root, stages=[dict(id="finish", status="COMPLETE")])
                history = pp.read(root)["rechecks"]
                self.assertTrue(any(r.get("tests", {}).get("status") == "FAIL" for r in history))
                if moment == "after":
                    self.assertTrue(any((r.get("longevity") or {}).get("agent") == "B" for r in history))

    def test_late_failure_on_publication_and_recheck_hold(self):
        self.close()
        root = self.root
        state = dict(current(root), tests=dict(status="FAIL", failed=1))
        (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "required tests changed"):
            send(root, self.comparison())
        self.assertNotIn("verifiedRevision", current(root))
        for tests in (dict(status="PENDING"), dict(status="FAIL", failed=1, requiredForRelease=False)):
            self.report_tests(**tests)
            self.reject(event(root, outcome("project")))
            self.reject(event(root, self.comparison()))

    def test_required_failure_survives_missing_file_and_new_plan(self):
        self.close()
        root = self.root
        self.report_tests(status="PASS", passed=1, failed=0, requiredForRelease=True)
        send(root, self.comparison())
        send(root, gate("longevity", "B", months=6))
        path = root / "evidence/orders.csv"
        original = path.read_bytes()
        path.write_text("partial", encoding="utf8")
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.report_tests(status="FAIL", failed=1)
            self.assertEqual(current(root)["tests"]["status"], "FAIL")
        path.write_bytes(original)
        state = sync.sync(root)[1]
        self.assertEqual(state["projectPlan"]["status"], "REWORK")
        self.assertNotIn("verifiedRevision", state)
        self.assertIsNone(state["projectPlan"]["comparison"])
        propose(root, dict(self.plan, version=2, changes="Revised acceptance"))
        approve(root, "approval-v2")
        for target in ("P1-1", "S1"):
            send(root, outcome(target))
        self.reject(event(root, outcome("project")))
        self.reject(event(root, self.comparison()))
        self.report_tests(status="PASS", passed=1, failed=0, candidateRevision="a"*40)
        self.deliver()
        send(root, dict(self.comparison(), agent="A-new"))

    def test_mandatory_tests_cannot_be_demoted(self):
        self.close()
        self.report_tests(status="PASS", passed=1, requiredForRelease=True)
        send(self.root, self.comparison())
        for report in (dict(status="FAIL", failed=1, requiredForRelease=False),
                       dict(status="COMPLETE", passed=1), dict(status="PENDING"), {}):
            state = self.report_tests(**report)
            self.assertEqual(state["projectPlan"]["status"], "REWORK")
            self.assertTrue(pp.read(self.root)["testRecheck"])
            self.reject(event(self.root, outcome("project")))

    def test_optional_tests_and_contradictory_counts(self):
        self.close()
        self.report_tests(status="FAIL", passed=0, failed=1, requiredForRelease=False)
        send(self.root, self.comparison())
        for i, report in enumerate([dict(status="PASS", passed=1, failed=1), dict(status="FAIL"),
                                    dict(status="PASS", passed=1, candidateRevision="b"*40),
                                    dict(status="PASS", passed=1, planHash="c"*64)]):
            self.new_run("bad-test-" + str(i))
            self.close()
            state = self.report_tests(**report)
            self.assertEqual(state["verification"], "PARTIALLY_VERIFIED")
            self.reject(event(self.root, self.comparison()))

    def test_post_delivery_failure(self):
        self.close()
        root = self.root
        coverage = {k: [e["sha256"] for e in v["evidence"]] for k,v in current(root)["projectPlan"]["results"].items()}
        send(root, gate(coverage=coverage))
        send(root, gate("longevity", "B", months=6))
        send(root, stages=[dict(id="finish", status="COMPLETE")])
        state = dict(current(root), deliveryStatus="COMPLETE")
        (root / sync.STATE_FILE).write_text(sync.render_state("",state), encoding="utf8")
        sync.sync(root)
        state = send(root, securityChecks=[dict(id="S-01",title="Check",status="FAIL",summary="Reopened",
                                               findings=[dict(title="Mismatch")])])
        self.assertEqual(state["deliveryStatus"], "PARTIALLY_VERIFIED")
        self.assertEqual(state["security"]["checks"][0]["status"], "FAIL")
        self.assertIsNone(state["projectPlan"]["comparison"])
        self.assertIsNone(state["projectPlan"]["longevity"])
        self.assertNotIn("finish", [r["id"] for r in state["stages"]])

    def test_same_second_stage_transition(self):
        from datetime import datetime, timezone
        from unittest.mock import patch

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 14, 11, 34, 9, 690112, tzinfo=timezone.utc).astimezone(tz)

        root = self.root
        s = current(root)
        s["stages"] = [dict(id="source", status="PASS", finishedAt="2026-12-14T11:34:09.362961Z"),
                       dict(id="g1", status="ACTIVE", startedAt="2026-12-14T11:34:09.362963Z")]
        (root / sync.STATE_FILE).write_text(sync.render_state("", s), encoding="utf8")
        with patch.object(sync, "datetime", Clock):
            self.reject(event(root, stages=[dict(id="g1", status="PASS", finishedAt="2026-12-14T11:34:09Z")]))
            s = send(root, stages=[dict(id="g1", status="PASS"), dict(id="spec", status="ACTIVE")])
        self.assertEqual(s["stages"][1]["finishedAt"], "2026-12-14T11:34:09.690112Z")
        self.assertEqual(s["stages"][2]["startedAt"], s["stages"][1]["finishedAt"])

    def test_publish_blocked_result_and_question_together(self):
        for mode in ("ASSISTED", "INTERVIEW", "FULL_AUTO"):
            self.new_run(mode, mode=mode)
            root = self.root
            propose(root, self.plan)
            approve(root)
            send(root, tasks=[dict(id="T1-1", status="ACTIVE")],
                 stages=[dict(id="implementation", status="ACTIVE")])
            question = dict(question="Какой срок доставки на Юг?")
            blocked = dict(op="result", target="P1-1", status="BLOCKED", actual="Не указан срок")
            update = event(root, blocked, tasks=[dict(id="T1-1", status="BLOCKED")],
                           stages=[dict(id="implementation", status="BLOCKED")], waitingForUser=question)
            self.reject(dict(update, tasks=[dict(id="T1-1", status="ACTIVE")]))
            sync.sync(root, update)
            sync.sync(root, update)
            state = sync.sync(root)[1]
            self.assertEqual(state["progressRevision"], update["expectedRevision"] + 1)
            self.assertEqual(state["projectPlan"]["results"]["P1-1"]["status"], "BLOCKED")
            self.assertEqual(state["waitingForUser"], question)
            self.assertIn(question["question"], sync.render_summary(state))
            with self.assertRaises(ValueError):
                check(root, self.plan)
            self.reject(event(root, outcome()))
            self.reject(event(root, tasks=[dict(id="T1-1", status="ACTIVE")]))
            send(root, dict(blocked, status="ACTIVE", actual="Срок получен"), waitingForUser=None,
                 tasks=[dict(id="T1-1", status="PENDING")])
            check(root, self.plan)

    def test_original_waiting_regression(self):
        s = current(self.root)
        del s["planProtocol"]
        s.update(waitingForUser=dict(question="Согласовать план v1?"))
        (self.root / sync.STATE_FILE).write_text(sync.render_state("",s), encoding="utf8")
        self.reject(event(self.root,tasks=[{"id":"T1","status":"ACTIVE","title":"Filter"}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
