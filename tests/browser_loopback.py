"""Local-only browser acceptance, outside the installed skill package."""
import http.client
import json
import os
import signal
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import contextmanager
from pathlib import Path
import tempfile
import threading
import sys
import unittest
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/matreshka-agent/scripts"))
from test_browser_check import approved, command, reply, pp, rt, plans, cli, CONTROLS, SHA

FORM = b"""<!doctype html><html><head><meta name="viewport" content="width=device-width">
<link rel="icon" href="data:,"></head><body><h1 data-testid="heading">Local fixture</h1>
<form><input data-testid="field" oninput="document.querySelector('output').hidden=false">
<output data-testid="preview" hidden>Preview</output></form>
<a data-testid="next" href="/detail">Details</a>
<a data-testid="redirect" href="/redirect">Redirect</a>
<img src="/dot.svg" alt=""></body></html>"""

@contextmanager
def local_site(events=None):
    """Two independent listeners. The relay only serves this fixture's exact origin."""
    log = dict(direct=0, relay=0, via=0, post=0, mode="ok", redirected=0)

    received, release = threading.Event(), threading.Event()
    if events:
        received, release = events

    class Silent(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, body, code=200, kind="text/html"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class Site(Silent):
        def do_POST(self):
            log["post"] += 1
            self.respond(b"", 405)

        def do_GET(self):
            log["via" if self.headers.get("X-Local-Fixture") == "relay" else "direct"] += 1
            if self.path == "/pause":
                received.set()
                release.wait(10)
                self.close_connection = True
                return
            if self.path == "/failure":
                return self.respond(b"", 503)
            if log["mode"] in ("LOAD", "ACTION", "CANCEL"):
                body = (b'<link rel="icon" href="data:,"><input data-testid="field">'
                        b'<output data-testid="preview" hidden>Test</output>')
                if log["mode"] == "LOAD":
                    return self.respond(body + b'<script src="/failure"></script>')
                path = b"/pause" if log["mode"] == "CANCEL" else b"/failure"
                return self.respond(body + b"<script>document.querySelector('input').oninput=()=>fetch('" +
                                    path + b"')</script>")
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/unexpected")
                self.end_headers()
                return
            if self.path == "/unexpected":
                log["redirected"] += 1
            style = b""
            if log["mode"] == "transparent":
                style = b'<style>h1,output,p {opacity:0}</style>'
            if log["mode"] == "ancestor":
                style = b'<style>body {opacity:0}</style>'
            if log["mode"] == "static":
                style = b'<style>output {display:block;position:absolute;top:1050px}</style>'
            if log["mode"] == "covered":
                style = b'<div style="position:fixed;inset:0;z-index:50;background:white"></div>'
            if log["mode"] in ("shield", "clear"):
                color = b"white" if log["mode"] == "shield" else b"transparent"
                style = (b'<div style="position:fixed;inset:0;z-index:50;pointer-events:none;background:'
                         + color + b'"></div>')
            if self.path == "/dot.svg":
                self.respond(b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>', kind="image/svg+xml")
            elif self.path == "/detail":
                self.respond(b'<link rel="icon" href="data:,"><p data-testid="detail">Detail</p>' + style)
            else:
                body = FORM.replace(b' hidden>', b'>') if log["mode"] == "static" else FORM
                self.respond(body + style if log["mode"] != "broken" else FORM.replace(b'data-testid="heading"', b'data-testid="hidden"'))

    class Relay(Silent):
        def do_GET(self):
            parsed = urlsplit(self.path)
            if (parsed.scheme, parsed.hostname, parsed.port) != ("http", *target.server_address):
                return self.respond(b"", 403)
            log["relay"] += 1
            if log["mode"] == "down" or (log["mode"] == "drop" and parsed.path != "/"):
                return self.respond(b"", 503)
            conn = http.client.HTTPConnection(*target.server_address, timeout=2)
            try:
                conn.request("GET", parsed.path, headers={"X-Local-Fixture": "relay"})
                result = conn.getresponse()
                self.respond(result.read(), result.status, result.getheader("Content-Type"))
            finally:
                conn.close()

    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as target, ThreadingHTTPServer(("127.0.0.1", 0), Relay) as proxy:
        for server in (target, proxy):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield "http://127.0.0.1:%d/" % target.server_port, "http://127.0.0.1:%d" % proxy.server_port, log
        finally:
            target.shutdown()
            proxy.shutdown()


class Browser(unittest.TestCase):
    def test_user_route(self):
        with tempfile.TemporaryDirectory() as temp, local_site() as (url, _, counters):
            root = Path(temp)
            approved(root)
            for case in CONTROLS:
                data = reply(url, case, "fixture-" + case)
                result = command(root, case, data)
                print(case, result, counters, flush=True)
                self.assertEqual(result["status"], "PASS")
                self.assertGreater(result["requests"], 0)
            self.assertEqual(counters["post"], 0)
            pp.require_visual(pp.read(root), SHA)
            self.assertEqual(command(root, "mobile", data)["status"], "NOT_RUN")
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "next"), revision="b"*40)["status"], "PASS")
            record = pp.read(root)
            self.assertEqual(record["visual"]["T1-1.form"]["reason"], "STALE")
            with self.assertRaisesRegex(ValueError, "browser"):
                pp.require_visual(record, "b"*40)
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "miss", expected="absent"))["reason"], "CHANGED")
            counters["mode"] = "broken"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "broken"))["status"], "FAIL")
            counters["mode"] = "ok"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "changed", expected="preview"))["reason"], "CHANGED")
            with self.assertRaisesRegex(ValueError, "browser"):
                pp.require_visual(pp.read(root), SHA)
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "retry"))["status"], "PASS")
            self.assertTrue(any(entry.get("browserObservation", {}).get("status") == "FAIL"
                                for entry in pp.read(root)["rechecks"]))
            self.assertEqual(command(root, "form")["status"], "NOT_RUN")
            with self.assertRaisesRegex(ValueError, "browser"):
                pp.require_visual(pp.read(root), SHA)
            redirect_root = root / "redirect"
            approved(redirect_root)
            self.assertEqual(command(redirect_root, "navigation", reply(url, "navigation", "redir",
                             control="redirect"))["status"], "NOT_RUN")
            self.assertEqual(counters["redirected"], 0)

    def test_invisible_markers_do_not_pass(self):
        with tempfile.TemporaryDirectory() as temp, local_site() as (url, _, counters):
            root = Path(temp)
            approved(root)
            for mode, cases in (("transparent", CONTROLS), ("ancestor", ["mobile"]),
                                ("covered", ["mobile"]), ("shield", CONTROLS), ("static", ["form"]),
                                ("clear", CONTROLS), ("ok", CONTROLS)):
                counters["mode"] = mode
                for case in cases:
                    result = command(root, case, reply(url, case, mode + "-" + case))
                    print("visibility", mode, case, result, flush=True)
                    success = mode in ("ok", "clear")
                    self.assertEqual(result["status"], "PASS" if success else "FAIL")
                    self.assertEqual(result["reason"], "OBSERVED" if success else "INTERFACE")
                    if not success:
                        with self.assertRaisesRegex(ValueError, "browser"):
                            pp.require_visual(pp.read(root), SHA)
            self.assertEqual(counters["post"], 0)

    def test_failure_stage_and_cancellation(self):
        events = threading.Event(), threading.Event()
        received, release = events
        with tempfile.TemporaryDirectory() as temp, local_site(events) as (url, _, counts):
            root = Path(temp)
            digest = approved(root)
            for mode in ("LOAD", "ACTION", "CANCEL"):
                counts["mode"] = mode
                before = counts["direct"]
                data = reply(url, "form", "decision-" + mode)
                if mode == "CANCEL":
                    cmd = [sys.executable, "-B", cli.__file__, str(root), "shop", "run1",
                           digest, "T1-1", SHA, "form"]
                    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True,
                                          env={**os.environ, "HOME": str(root / "empty-home")}) as proc:
                        try:
                            self.assertEqual(proc.stdout.readline().strip(), cli.QUESTION)
                            data["attempt"] = json.loads(proc.stdout.readline())["attempt"]
                            proc.stdin.write(json.dumps(data) + "\n")
                            proc.stdin.flush()
                            self.assertTrue(received.wait(12))
                            proc.send_signal(signal.SIGINT)
                            out, err = proc.communicate(timeout=15)
                            self.assertFalse(err)
                            self.assertEqual(proc.returncode, 2)
                            result = json.loads(out)
                        finally:
                            release.set()
                            if proc.poll() is None:
                                proc.terminate()
                else:
                    result = command(root, "form", data)
                row = pp.read(root)["visual"]["T1-1.form"]
                receipt = json.loads((root / row["evidence"][0]["file"]).read_text())
                display = plans.current(root)["projectPlan"]["visual"][0]
                self.assertEqual(counts["direct"] - before, 2)
                reason = "CANCELLED" if mode == "CANCEL" else "NETWORK"
                self.assertEqual(result, dict(status="NOT_RUN", reason=reason, requests=2))
                for entry in (row, receipt, display):
                    self.assertEqual(entry["stage"], "LOAD" if mode == "LOAD" else "ACTION")
                    for key, value in result.items():
                        self.assertEqual(entry[key], value)
                print("diagnostic", mode, row["stage"], reason, "browser", row["requests"],
                      "server", counts["direct"] - before, flush=True)
            self.assertEqual(counts["post"], 0)

    def test_local_relay(self):
        async def visit(data, case, nonce, stats):
            from playwright.async_api import async_playwright
            async with async_playwright() as pw:
                return await rt.browser(pw, data, case, None, stats, fixture_proxy=proxy)

        with local_site() as (url, proxy, counters):
            for case in CONTROLS:
                for mode in ("ok", "down", "drop"):
                    counters.update(mode=mode, relay=0, via=0, direct=0)
                    status, reason, requests = rt.run(reply(url, case), case, "tutorial", executor=visit)
                    print("relay", case, mode, status, reason, requests, counters, flush=True)
                    self.assertEqual(status, "PASS" if mode == "ok" else "NOT_RUN")
                    self.assertEqual(reason, "OBSERVED" if mode == "ok" else "NETWORK")
                    self.assertEqual(counters["direct"], 0)
                    self.assertGreater(counters["relay"], 0)
                    if mode == "ok":
                        self.assertGreater(counters["via"], 0)
                        self.assertEqual(counters["via"], requests)
                    else:
                        self.assertEqual(counters["via"], int(mode == "drop"))


if __name__ == "__main__":
    unittest.main()
