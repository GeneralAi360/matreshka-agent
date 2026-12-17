"""Synthetic interaction tests. No browser, server or external traffic."""
import asyncio
import copy
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, AsyncMock

import browser_check as cli
import browser_runtime as rt
import project_plan as pp
import test_project_plan as plans

SCRIPT = Path(cli.__file__)
SHA = "a" * 40
CONTROLS = {"form": ("field", "preview"), "navigation": ("next", "detail"), "mobile": (None, "heading")}


def reply(url, case, decision="synthetic-1", **changes):
    control, expected = CONTROLS[case]
    data = dict(decision=decision, choice=cli.DIRECT, url=url, authorized=True,
                synthetic=True, expected=expected)
    if control:
        data["control"] = control
    data.update(changes)
    return data


def approved(root, project="shop"):
    plans.initialize(root, project)
    p = plans.sample()
    s, phase = p["steps"][0], p["steps"][0]["phases"][0]
    p["spec"]["requirements"][0]["title"] = "Проверка учебной формы"
    for item in (s, phase):
        item.update(title="Проверить учебную форму", kind="ui", work="Ввести учебную строку",
                    expected="Виден предпросмотр", proof="Протокол наблюдения",
                    accept="Проверить поле и предпросмотр", demo=dict(click="Заполнить поле", see="Предпросмотр"))
    p["outcome"].update(expected="Рабочая форма", proof="Учебный протокол", accept="Сверить результат")
    plans.propose(root, p)
    plans.approve(root)
    return pp.digest(p)


def command(root, case, data=None, revision=SHA, *, project="shop", task="T1-1", plan=None):
    digest = plan or plans.current(root)["projectPlan"]["hash"]
    cmd = [sys.executable, "-B", str(SCRIPT), str(root), project, "run1", digest, task, revision, case]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={**os.environ, "HOME": str(root / "empty-home")}, text=True,
                          encoding="utf8") as child:
        first = child.stdout.readline().strip()
        if first != cli.QUESTION:
            child.communicate(timeout=10)
            return json.loads(first)
        nonce = json.loads(child.stdout.readline())["attempt"]
        line = "" if data is None else json.dumps(dict({"attempt": nonce}, **data)) + "\n"
        out, err = child.communicate(line, timeout=45)
        if err:
            raise AssertionError("unexpected diagnostic")
        result = json.loads(out)
        assert child.returncode == {"PASS": 0, "FAIL": 1, "NOT_RUN": 2}[result["status"]]
        return result


class Choices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.plan = approved(self.root)

    def test_no_start(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="form", optional=False)
        with patch.object(rt, "run") as runner, patch("socket.socket.connect") as connect:
            for line in ("", "\n", "{}", '{"choice":"Напрямую"}', "null", "profile"):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.check(args, io.StringIO(line))[0], "NOT_RUN")
                self.assertEqual(output.getvalue().splitlines()[0], cli.QUESTION)
            runner.assert_not_called()
            connect.assert_not_called()

    def test_consent_scope_and_secrets(self):
        for bad in ({"choice": ""}, {"choice": cli.PROFILE}, {"synthetic": 1}, {"authorized": False},
                    {"alias": "P-01"}, {"password": "synthetic-secret"}, {"attempt": "old"}):
            request = reply("http://127.0.0.1/", "form", **bad)
            self.assertEqual(command(self.root, "form", request)["reason"], "INVALID")
        for bad in ({"project": "neighbour"}, {"plan": "0" * 64}, {"task": "other"}):
            self.assertEqual(command(self.root, "form", **bad)["reason"], "SCOPE")
        for f in self.root.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"synthetic-secret", f.read_bytes())

    def test_no_guard(self):
        data = reply("http://127.0.0.1/", "form", choice=cli.PROFILE, alias="P-01")
        with patch.object(rt, "HOME", self.root / "absent"), patch.object(rt, "browser") as browser:
            self.assertEqual(rt.run(data, "form", "fixture"), ("NOT_RUN", "GUARD", 0))
            browser.assert_not_called()

    def test_unconfirmed_and_changed_version(self):
        command(self.root, "form")
        record = pp.read(self.root)
        with self.assertRaisesRegex(ValueError, "browser"):
            pp.require_visual(record, SHA)
        with self.assertRaisesRegex(ValueError, "browser"):
            plans.send(self.root, plans.outcome())
        p = copy.deepcopy(record["plan"])
        p.update(version=2, changes="Учебная замена сценария")
        new = plans.propose(self.root, p)
        self.assertNotIn("visual", new["projectPlan"])
        self.assertEqual(command(self.root, "form", plan=self.plan)["status"], "NOT_RUN")



    def test_profile_unavailable_from_command(self):
        request = reply("http://127.0.0.1/", "form", choice=cli.PROFILE, alias="P-01")
        self.assertEqual(command(self.root, "form", request), dict(status="NOT_RUN", reason="GUARD", requests=0))
        self.assertEqual(command(self.root, "form", request)["reason"], "INVALID")
        record = pp.read(self.root)
        self.assertEqual(record["visual"]["T1-1.form"]["route"], "NONE")

    def test_cancel_and_replay(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="mobile", optional=False)
        data = reply("http://127.0.0.1/", "mobile", attempt="x")
        with redirect_stdout(io.StringIO()), patch.object(cli.secrets, "token_hex", return_value="x"), \
             patch.object(rt, "run", side_effect=KeyboardInterrupt):
            self.assertEqual(cli.check(args, io.StringIO(json.dumps(data)))[1], "CANCELLED")
        self.assertEqual(command(self.root, "mobile", data)["reason"], "INVALID")
        with self.assertRaisesRegex(ValueError, "browser"):
            pp.require_visual(pp.read(self.root), SHA)


    def test_receipt_survives_revision_change_and_restore(self):
        for path in ("progress", "other-case", "same-case"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                approved(root)
                self.assertEqual(command(root, "form")["reason"], "NO_ANSWER")
                old = pp.read(root)["visual"]["T1-1.form"]
                receipt = root / old["evidence"][0]["file"]
                original = receipt.read_bytes()
                next_sha = "b" * 40
                if path == "progress":
                    plans.send(root, tasks=[dict(id="T1-1", status="ACTIVE")], candidateRevision=next_sha)
                else:
                    case = "form" if path == "same-case" else "mobile"
                    self.assertEqual(command(root, case, revision=next_sha)["reason"], "NO_ANSWER")
                record = pp.read(root)
                self.assertEqual([r["browserObservation"] for r in record["rechecks"]
                                  if "browserObservation" in r], [old])
                for missing in (True, False):
                    if missing:
                        receipt.unlink()
                    else:
                        receipt.write_bytes(b"{}")
                    with self.assertRaises(ValueError):
                        pp.check_sources(root, record)
                    with self.assertRaises((ValueError, plans.sync.StateError)):
                        plans.sync.sync(root)
                    self.assertEqual(plans.current(root)["projectPlan"]["status"], "BLOCKED")
                    with self.assertRaises(ValueError):
                        plans.check(root, record["plan"])
                    receipt.write_bytes(original)
                    plans.sync.sync(root)
                    self.assertEqual(plans.check(root, record["plan"]), record["hash"])
                    with self.assertRaisesRegex(ValueError, "browser"):
                        pp.require_visual(pp.read(root), next_sha)
                self.assertEqual(command(root, "form", revision="c" * 40)["reason"], "NO_ANSWER")
                history = [r.get("browserObservation") for r in pp.read(root)["rechecks"]]
                self.assertEqual(history.count(old), 1)
                self.assertFalse(any(r and r.get("reason") == "STALE" for r in history))

    def test_revision_releases_only_its_own_question(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="form", optional=False)
        attempt = cli.Attempt(args)
        attempt.update("begin")
        prompt = plans.current(self.root)["waitingForUser"]
        self.assertEqual(prompt["browserAttempt"], attempt.nonce)
        change = dict(tasks=[dict(id="T1-1", status="PENDING")], candidateRevision="b" * 40)
        plans.send(self.root, **change)
        plans.sync.sync(self.root)
        self.assertFalse(plans.current(self.root).get("waitingForUser"))
        with self.assertRaises(ValueError):
            attempt.choose(reply("http://127.0.0.1/", "form", "expired"))
        self.assertEqual(command(self.root, "form", revision="b" * 40),
                         dict(status="NOT_RUN", reason="NO_ANSWER", requests=0))
        args.revision = "b" * 40
        cli.Attempt(args).update("begin")
        foreign = dict(question="Другой вопрос", browserAttempt="other")
        plans.send(self.root, **dict(change, candidateRevision="c" * 40, waitingForUser=foreign))
        plans.sync.sync(self.root)
        self.assertEqual(plans.current(self.root)["waitingForUser"], foreign)
        self.assertEqual(command(self.root, "form", revision="c" * 40)["reason"], "SCOPE")

    def test_sync_repairs_previously_orphaned_question(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="form", optional=True)
        attempt = cli.Attempt(args)
        attempt.update("begin")
        # Reproduce the stored state of a project saved by the previous controller.
        with patch.object(pp, "release_visual_question"):
            plans.send(self.root, tasks=[dict(id="T1-1", status="PENDING")], candidateRevision="b" * 40)
        self.assertTrue(plans.current(self.root)["waitingForUser"])
        plans.sync.sync(self.root)
        self.assertFalse(plans.current(self.root).get("waitingForUser"))
        self.assertEqual(command(self.root, "mobile", revision="b" * 40)["reason"], "NO_ANSWER")

    def test_fresh_response_per_version(self):
        def choose(decision, **kw):
            args = SimpleNamespace(directory=self.root, task="T1-1", project="shop",
                plan=pp.read(self.root)["hash"], run="run1", revision=SHA, case="form", optional=False)
            with redirect_stdout(io.StringIO()), patch.object(rt, "run") as runner:
                def read(_):
                    n = pp.read(self.root)["visual"]["T1-1.form"]["attempt"]
                    return json.dumps(reply("http://127.0.0.1/", "form", decision, attempt=n, **kw))
                self.assertEqual(cli.check(args, SimpleNamespace(readline=read))[0], "NOT_RUN")
                runner.assert_not_called()
        choose("reply-1")
        choose("invalid", authorized=False)
        choose("invalid")
        p = copy.deepcopy(pp.read(self.root)["plan"])
        p.update(version=2, changes="Изменена форма")
        plans.propose(self.root, p)
        with self.assertRaisesRegex(ValueError, "unused"):
            plans.approve(self.root, "invalid")
        plans.approve(self.root, "next-plan")
        choose("reply-1")
        choose("invalid")
        choose("next-plan")

    def test_block_while_waiting(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="form", optional=False)
        def stop(_):
            data = plans.current(self.root)
            self.assertEqual(data["waitingForUser"]["question"], cli.QUESTION)
            with self.assertRaises(ValueError):
                plans.check(self.root, pp.read(self.root)["plan"])
            plans.send(self.root, dict(op="result", target="P1-1", status="BLOCKED", actual="Пауза"))
            return json.dumps(reply("http://127.0.0.1/", "form",
                                    attempt=data["waitingForUser"]["browserAttempt"]))
        with redirect_stdout(io.StringIO()), patch.object(rt, "run") as runner:
            self.assertEqual(cli.check(args, SimpleNamespace(readline=stop))[0], "NOT_RUN")
            runner.assert_not_called()
        self.assertFalse(plans.current(self.root).get("waitingForUser"))

    def test_block_during_observation(self):
        args = SimpleNamespace(directory=self.root, task="T1-1", project="shop", plan=self.plan,
                               run="run1", revision=SHA, case="form", optional=False)
        def stop(*_):
            plans.send(self.root, dict(op="result", target="P1-1", status="BLOCKED", actual="Пауза"))
            return ("PASS", "OBSERVED", 1)
        with redirect_stdout(io.StringIO()), patch.object(rt, "run", stop), \
             patch.object(cli.secrets, "token_hex", return_value="f" * 32):
            data = reply("http://127.0.0.1/", "form", attempt="f" * 32)
            self.assertEqual(cli.check(args, io.StringIO(json.dumps(data)))[0], "NOT_RUN")
        with self.assertRaisesRegex(ValueError, "browser"):
            pp.require_visual(pp.read(self.root), SHA)


class GuardModel(unittest.IsolatedAsyncioTestCase):
    """No extension, customer account or browser is used in these negative controls."""
    async def test_lease_and_faults(self):
        from unittest.mock import Mock
        guard = rt.Guard("P-01", "fake")
        guard.writer = Mock()
        guard.writer.drain = AsyncMock()
        guard.reader = Mock()
        guard.reader.readline = AsyncMock()

        async def probe(stage, **changes):
            row = dict(alias="P-01", pid=os.getpid(), attempt="fake", stage=stage,
                       isolated=True, defaultDeny=True, pinned=True, exclusive=True, failClosed=True,
                       direct=0, official=True, clean=True, extension="a"*32, endpointDigest="d"*64, routed=True)
            row.update(changes)
            guard.reader.readline.return_value = json.dumps(row).encode()
            return await guard.verify(stage)

        for bad in (dict(defaultDeny=False), dict(isolated=False), dict(clean=False),
                    dict(official=False), dict(failClosed=False), dict(direct=1), dict(attempt="old")):
            with self.assertRaises(rt.Stop):
                await probe("prepare", **bad)
        self.assertIsNone(await probe("prepare"))
        self.assertIsNone(await probe("ready"))
        for bad in (dict(pinned=False), dict(endpointDigest="e"*64), dict(extension="b"*32),
                    dict(direct=1), dict(routed=False)):
            with self.assertRaises(rt.Stop):
                await probe("watch", **bad)

    async def test_synthetic_gate_counters(self):
        """An event model, never an attestation for an actual profile."""
        from unittest.mock import Mock
        for mode in ("ready", "no-rule", "unknown", "drop", "switch"):
            outside, denied, gateway, site, stages = [], [], [], [], []
            live = True
            pin = "f" * 64
            g = rt.Guard("P-01", "attempt")
            g.writer = Mock()
            g.writer.drain = AsyncMock()
            g.reader = Mock()

            def attempt(kind, source):
                if kind == "direct":
                    (outside if mode == "no-rule" else denied).append(source)
                elif live:
                    gateway.append(source)
                    if source == "scenario":
                        site.append(source)

            async def answer():
                request = json.loads(g.writer.write.call_args.args[0])
                stage = request["stage"]
                stages.append(stage)
                if stage != "prepare" and live:
                    attempt("proxy", "probe")
                result = dict(request, direct=len(outside), isolated=True, defaultDeny=mode != "no-rule",
                              pinned=True, exclusive=True, failClosed=True, clean=True, official=True,
                              extension="a"*32, endpointDigest=pin,
                              routed=bool(gateway) and live and mode != "unknown")
                return json.dumps(result).encode()

            g.reader.readline = answer
            try:
                await g.verify("prepare")
                attempt("direct", "background")
                await g.verify("ready")
                attempt("proxy", "scenario")
                if mode == "drop":
                    live = False
                if mode == "switch":
                    pin = "b"*64
                attempt("direct", "background")
                await g.verify("watch")
                await g.verify("observed")
                await g.verify("closed")
                outcome = "READY_MODEL"
            except rt.Stop:
                outcome = "NOT_RUN"
            self.assertEqual(outcome, "READY_MODEL" if mode == "ready" else "NOT_RUN")
            self.assertEqual(outside, [])
            self.assertEqual(len(site), int(mode in ("ready", "drop", "switch")))
            self.assertEqual(gateway.count("scenario"), len(site))
            self.assertEqual(len(denied), 0 if mode == "no-rule" else 1 if mode == "unknown" else 2)
            print("model", mode, stages, outcome, "blocked-background", len(denied), "direct", len(outside),
                  "gateway", len(gateway), "site", len(site))
            if mode == "ready":
                self.assertEqual(stages[-1], "closed")
            if mode == "no-rule":
                attempt("direct", "positive counter control")
                self.assertEqual(len(outside), 1)

    async def test_extension_and_conflict(self):
        guard = rt.Guard("P-01", "n")
        guard.pin = ("a"*32, "d"*64)
        for value in (None, ["b"*32, "d"*64], ["a"*32, "e"*64]):
            worker = SimpleNamespace(url="chrome-extension://" + "a"*32 + "/worker.js",
                                     evaluate=AsyncMock(return_value=value))
            with self.assertRaises(rt.Stop):
                await guard.extension(SimpleNamespace(service_workers=[worker]))
        with self.assertRaises(rt.Stop):
            await guard.extension(SimpleNamespace(service_workers=[]))
        with self.assertRaises(rt.Stop):
            await rt.browser(None, {}, "form", guard, {}, fixture_proxy="conflict")

    async def test_route_loss_is_terminal_even_if_the_next_probe_would_pass(self):
        from unittest.mock import Mock
        page, session = Mock(), Mock()
        session.send = AsyncMock()
        context = SimpleNamespace(pages=[], route=AsyncMock(), route_web_socket=AsyncMock(), on=Mock(),
                                  new_page=AsyncMock(return_value=page), new_cdp_session=AsyncMock(return_value=session))
        guard = SimpleNamespace(verify=AsyncMock(side_effect=[None, None, rt.Stop("ROUTE"), None, None]),
                                extension=AsyncMock())
        stats = dict(requests=0, bad=False)
        seen = []
        url = "http://127.0.0.1/"
        done = asyncio.Event()

        async def observe(*args):
            handler = context.route.await_args.args[1]
            try:
                for kind in ("document", "image", "script"):
                    request = SimpleNamespace(method="GET", url=url, redirected_from=None, resource_type=kind)
                    route = SimpleNamespace(request=request, continue_=AsyncMock(), abort=AsyncMock())
                    await handler(route)
                    seen.append((route.continue_.await_count, route.abort.await_count))
                await asyncio.sleep(3)
            finally:
                done.set()

        with patch.object(rt, "observe", observe), self.assertRaises(rt.Stop):
            await asyncio.wait_for(rt.monitored(context, dict(url=url), "mobile", guard, stats), 1)
        self.assertTrue(done.is_set())
        self.assertEqual(seen, [(1, 0), (0, 1), (0, 1)])
        self.assertEqual(stats["requests"], 1)
        self.assertEqual(guard.verify.await_count, 3)
        print("guard interruption", seen, "permitted requests", stats["requests"])

    async def test_interrupt_during_observation(self):
        stopped = asyncio.Event()

        async def observation(*args):
            try:
                await asyncio.sleep(3)
            finally:
                stopped.set()

        guard = SimpleNamespace(verify=AsyncMock(side_effect=[None, rt.Stop("GUARD")]), extension=AsyncMock())
        with patch.object(rt, "guarded_observation", observation), self.assertRaises(rt.Stop):
            await rt.monitored(SimpleNamespace(pages=[]), {}, "form", guard, {})
        self.assertTrue(stopped.is_set())


if __name__ == "__main__":
    unittest.main()
