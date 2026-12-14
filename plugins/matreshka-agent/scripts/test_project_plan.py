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
        self.root = Path(self.tmp.name)
        self.plan = sample()
        initialize(self.root)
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
        for target in ("P1-1", "S1", "project"):
            send(root, outcome(target))
        send(root, stages=[dict(id=k, status="PASS") for k in pp.DELIVERY],
             tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="Two rows")
        self.verify("a"*40)

    def verify(self, revision):
        root = self.root
        state = current(root)
        state.update(verification="PASS", blindAcceptance="PASS", verifiedRevision=revision)
        (root / sync.STATE_FILE).write_text(sync.render_state("", state), encoding="utf8")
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

    def test_original_waiting_regression(self):
        s = current(self.root)
        del s["planProtocol"]
        s.update(waitingForUser=dict(question="Согласовать план v1?"))
        (self.root / sync.STATE_FILE).write_text(sync.render_state("",s), encoding="utf8")
        self.reject(event(self.root,tasks=[{"id":"T1","status":"ACTIVE","title":"Filter"}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
