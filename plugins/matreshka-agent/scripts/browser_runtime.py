"""Closed-by-default Playwright runtime for one synthetic UI observation."""
from __future__ import annotations

import asyncio
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit

LIMIT = 30
HOME = Path.home() / ".config" / "matreshka" / "browser"
EXTENSION = re.compile(r"[a-p]{32}")


class Stop(Exception):
    """Only constant, public reason codes cross the reporting boundary."""


def origin(url):
    if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise ValueError
    u = urlsplit(url)
    if not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment:
        raise ValueError
    if not re.fullmatch(r"[a-z0-9.-]+|::1", u.hostname):
        raise ValueError
    local = u.hostname in ("127.0.0.1", "localhost", "::1")
    if u.scheme != "https" and not (local and u.scheme == "http"):
        raise ValueError
    return u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)


def approved_origin(url):
    site = origin(url)
    if site[1] not in ("127.0.0.1", "localhost", "::1"):
        # A trusted operator must opt in a specific test origin outside the project.
        allowed = (HOME / "test-origins.json").read_text(encoding="utf8")
        if not isinstance(entries := json.loads(allowed), list) or site not in map(origin, entries):
            raise Stop("TARGET")
    return site


class Guard:
    """A trusted *external* supervisor enforces isolation, including on lost heartbeat.

    This socket cannot configure a proxy or enable direct egress. It attaches to an
    already confined runner. A missing, expired or incomplete lease is a hard stop.
    """
    def __init__(self, alias, nonce):
        self.alias, self.nonce = alias, nonce
        self.writer = None
        self.profile = HOME / "profiles" / alias
        self.pin = None
        self.lock = asyncio.Lock()

    async def verify(self, stage):
        async with self.lock:
            await self._proof(stage)

    async def _proof(self, stage):
        message = dict(attempt=self.nonce, alias=self.alias, stage=stage, pid=os.getpid())
        self.writer.write(json.dumps(message).encode() + b"\n")
        await self.writer.drain()
        line = await asyncio.wait_for(self.reader.readline(), 2)
        proof = json.loads(line)
        checks = ("isolated", "defaultDeny", "pinned", "exclusive", "failClosed")
        if (any(proof.get(k) != v for k, v in message.items()) or
                any(proof.get(k) is not True for k in checks) or
                type(proof.get("direct")) is not int or proof["direct"] != 0):
            raise Stop("GUARD")
        if stage == "prepare":
            if proof.get("clean") is not True or proof.get("official") is not True:
                raise Stop("EXTENSION")
            ext, path = proof.get("extension", ""), proof.get("endpointDigest", "")
            if not EXTENSION.fullmatch(ext) or not re.fullmatch("[a-f0-9]{64}", path):
                raise Stop("EXTENSION")
            self.pin = (ext, path)
        elif (self.pin != (proof.get("extension"), proof.get("endpointDigest"))
              or proof.get("routed") is not True):
            raise Stop("ROUTE")

    async def prepare(self):
        try:
            endpoint = HOME / "guard.sock"
            if (not endpoint.is_socket() or endpoint.is_symlink() or
                    endpoint.stat().st_uid not in (0, os.getuid()) or
                    HOME.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
                raise Stop("GUARD")
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_unix_connection(endpoint, limit=4096), 2)
            await self.verify("prepare")
            if (not self.profile.is_dir() or self.profile.resolve() != self.profile or
                    self.profile.stat().st_mode & 0o077 or self.profile.stat().st_uid != os.getuid()):
                raise Stop("PROFILE")
        except (OSError, AttributeError, ValueError, TypeError, asyncio.TimeoutError):
            raise Stop("GUARD") from None

    async def extension(self, context):
        # Inspect the already loaded extension, never its credential store or page content.
        workers = [w for w in context.service_workers
                   if w.url.startswith("chrome-extension://" + self.pin[0] + "/")]
        if len(workers) != 1:
            raise Stop("EXTENSION")
        value = await workers[0].evaluate("""async () => {
          const self = await chrome.management.getSelf();
          const cfg = await chrome.proxy.settings.get({incognito:false});
          const rule = cfg.value?.rules?.singleProxy;
          if(!self.enabled || self.installType==='development' ||
             cfg.levelOfControl!=='controlled_by_this_extension' ||
             cfg.value.mode!=='fixed_servers' || !rule) return null;
          const endpoint = [rule.scheme || 'http', rule.host, rule.port].join('|');
          const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint));
          return [self.id, [...new Uint8Array(bytes)].map(n=>n.toString(16).padStart(2,'0')).join('')];
        }""")
        if not value or tuple(value) != self.pin:
            raise Stop("EXTENSION")

    async def close(self):
        if self.writer:
            self.writer.close()


async def painted(locator):
    """Does this marker change the rendered viewport? Keep clipped PNGs in memory only."""
    page = locator.page
    box = await locator.bounding_box()
    viewport = page.viewport_size
    if not box or not viewport:
        return False
    x, y = max(0, box["x"]), max(0, box["y"])
    w = min(viewport["width"], box["x"] + box["width"]) - x
    h = min(viewport["height"], box["y"] + box["height"]) - y
    if w < 1 or h < 1:
        return False

    async def frame():
        return await page.screenshot(clip=dict(x=x, y=y, width=w, height=h), timeout=2000)

    # Hit testing ignores overlays with pointer-events:none. Temporarily suppress
    # only the marker's paint, without changing its layout, text, or inline style.
    before = await frame()
    mask = await locator.evaluate_handle("""el => {
        const a = el.animate([{opacity:0}, {opacity:0}], {duration:1000, fill:'both'});
        a.pause();
        a.currentTime = 0;
        return a;
    }""")
    try:
        if not await mask.evaluate("a => getComputedStyle(a.effect.target).opacity === '0'"):
            raise Stop("UNAVAILABLE")
        hidden = await frame()
    finally:
        await mask.evaluate("a => a.cancel()")
        await mask.dispose()
    if before != await frame() or box != await locator.bounding_box():
        raise Stop("UNAVAILABLE")
    return before != hidden


async def visible(locator, *, scroll=True, interactive=False):
    """Require an exposed, painted box. Playwright's 'visible' includes opacity:0."""
    if not await locator.is_visible():
        return False
    if scroll:
        await locator.scroll_into_view_if_needed(timeout=2000)
    exposed = await locator.evaluate("""(el, interactive) => {
        if (!el.checkVisibility({opacityProperty:true, visibilityProperty:true,
                                 checkOpacity:true, checkVisibilityCSS:true, contentVisibilityAuto:true}))
            return false;
        for (let p=el; p; p=p.parentElement) {
            const s=getComputedStyle(p);
            if (Number(s.opacity)===0 || s.filter.includes('opacity(0)')) return false;
        }
        // A label need not receive clicks. The paint test still detects opaque covers.
        if (!interactive) return true;
        return [...el.getClientRects()].some(r=>{
            const x=Math.max(0,r.left), y=Math.max(0,r.top);
            const w=Math.min(innerWidth,r.right)-x, h=Math.min(innerHeight,r.bottom)-y;
            if (w<1 || h<1) return false;
            return [0.2,0.5,0.8].some(a=>[0.2,0.5,0.8].some(b=>{
                const hit=document.elementFromPoint(x+a*w,y+b*h);
                return hit!==null && el.contains(hit);
            }));
        });
    }""", interactive)
    return exposed and await painted(locator)


class FormTraffic:
    """Track completion of response bodies, including follow-up requests from JS."""

    def __init__(self, context):
        self.pending = set()
        self.changed = asyncio.Event()
        context.on("request", self.started)
        context.on("requestfinished", self.finished)
        context.on("requestfailed", self.finished)

    def started(self, request):
        self.pending.add(request)
        self.changed.set()

    def finished(self, request):
        self.pending.discard(request)
        self.changed.set()

    async def settle(self, stats):
        # A quiet interval alone is insufficient while a response is outstanding.
        while True:
            if stats["bad"]:
                raise Stop("NETWORK")
            self.changed.clear()
            if self.pending:
                await self.changed.wait()
            else:
                try:
                    await asyncio.wait_for(self.changed.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    if not self.pending and not self.changed.is_set():
                        return


async def form_result(traffic, field, marker, stats):
    while True:
        await traffic.settle(stats)
        seen = await marker_visible(marker)
        value = await field.input_value()
        # A new validation may have started while reading the DOM or measuring paint.
        if not traffic.changed.is_set():
            return value == "Synthetic sample" and seen


async def marker_visible(marker, *, scroll=True):
    try:
        await marker.wait_for(state="visible", timeout=2000)
    except Exception as exc:
        from playwright.async_api import TimeoutError as MarkerTimeout
        if isinstance(exc, MarkerTimeout):
            return False
        raise
    return await visible(marker, scroll=scroll)


async def observe(page, reply, case, stats, traffic):
    """Observe a synthetic marker. Never submit a form or export visible text."""
    stats["stage"] = "LOAD"
    response = await page.goto(reply["url"], wait_until="domcontentloaded")
    if not response or not response.ok:
        raise Stop("PAGE")
    if stats["bad"]:
        raise Stop("NETWORK")
    marker = page.get_by_test_id(reply["expected"])
    if case == "navigation":
        link = page.get_by_test_id(reply["control"])
        if not await visible(link, interactive=True):
            return False
        if not await link.evaluate("el => el.tagName === 'A' && !el.target && el.hasAttribute('href')"):
            raise Stop("CONTROL")
        dest = await link.evaluate("el => el.href")
        if origin(dest) != origin(reply["url"]) or dest == page.url:
            raise Stop("CONTROL")
        if stats["bad"]:
            raise Stop("NETWORK")
        stats["stage"] = "ACTION"
        await link.click(timeout=4000)
        if page.url != dest:
            return False
    elif case == "form":
        await asyncio.wait_for(traffic.settle(stats), timeout=5)
        if await visible(marker):
            return False
        field = page.get_by_test_id(reply["control"])
        if not await visible(field, interactive=True):
            return False
        if not await field.evaluate("el => el.tagName === 'INPUT' && el.type === 'text'"):
            raise Stop("CONTROL")
        if stats["bad"]:
            raise Stop("NETWORK")
        stats["stage"] = "ACTION"
        await field.fill("Synthetic sample", timeout=4000)
        return await asyncio.wait_for(form_result(traffic, field, marker, stats), timeout=7)
    else:
        stats["stage"] = "VIEW"
    if not await marker_visible(marker, scroll=case != "mobile"):
        return False
    if case == "mobile":
        return await marker.evaluate("""el => {
          const r=el.getBoundingClientRect();
          return innerWidth===390 && r.left>=0 && r.right<=390 && r.top>=0 && r.bottom<=844 &&
            document.documentElement.scrollWidth<=390;
        }""")
    return True


async def guarded_observation(context, reply, case, guard, stats):
    site = origin(reply["url"])

    def stop():
        # Keep the first failing stage even if later callbacks run during teardown.
        stats.setdefault("fault", stats.get("stage", "READY"))
        stats["bad"] = True
        if guard:
            stats["lost"].set()

    async def restrict(route):
        request = route.request
        try:
            allowed = (request.method in ("GET", "HEAD") and origin(request.url) == site and
                       not request.redirected_from and request.resource_type != "eventsource")
        except ValueError:
            allowed = False
        if not allowed:
            stop()
        if guard and not stats["bad"]:
            try:
                await guard.verify("watch")
            except Exception:
                stop()
        # Re-check after the await. A concurrent resource or monitor may have
        # lost confirmation. No subsequent success reopens this attempt.
        if stats["bad"]:
            await route.abort()
            return
        stats["requests"] += 1
        await route.continue_()

    async def deny_socket(socket):
        stop()
        await socket.close()

    await context.route("**/*", restrict)
    await context.route_web_socket("**/*", deny_socket)
    context.on("requestfailed", lambda _: stop())
    page = await context.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror", lambda _: stop())
    page.on("popup", lambda _: stop())
    # A separate response filter on this newly created page stops redirects
    # before Chromium follows them. Never attach to an existing browser.
    session = await context.new_cdp_session(page)

    async def filter_response(event):
        code = event.get("responseStatusCode", 0)
        if not 200 <= code < 300:
            stop()
            await session.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
        else:
            await session.send("Fetch.continueRequest", {"requestId": event["requestId"]})

    session.on("Fetch.requestPaused", filter_response)
    await session.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Response"}]})
    traffic = FormTraffic(context) if case == "form" else None
    result = await observe(page, reply, case, stats, traffic)
    if guard and not stats["bad"]:
        before = stats["stage"]
        stats["stage"] = "FINAL"
        await guard.extension(context)
        await guard.verify("observed")
        stats["stage"] = before
    if stats["bad"] or not stats["requests"] or (result and traffic and traffic.changed.is_set()):
        raise Stop("NETWORK")
    return result


async def monitored(context, reply, case, guard, stats):
    async def watch():
        try:
            while True:
                await asyncio.sleep(.2)
                await guard.verify("watch")
                await guard.extension(context)
        except Exception:
            stats["bad"] = True
            raise

    stats["stage"] = "READY"
    if not guard:
        return await guarded_observation(context, reply, case, None, stats)
    if any(page.url != "about:blank" for page in context.pages):
        raise Stop("PROFILE")
    await guard.extension(context)
    await guard.verify("ready")
    stats["lost"] = asyncio.Event()
    jobs = [asyncio.create_task(guarded_observation(context, reply, case, guard, stats)),
            asyncio.create_task(watch()), asyncio.create_task(stats["lost"].wait())]
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        if jobs[1] in done:
            jobs[1].result()
        if jobs[2] in done or stats["bad"]:
            raise Stop("NETWORK")
        return jobs[0].result()
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


async def browser(playwright, reply, case, guard, stats, *, fixture_proxy=None):
    if guard and fixture_proxy is not None:
        raise Stop("GUARD")
    mobile = case == "mobile"
    options = dict(viewport=dict(width=390, height=844) if mobile else dict(width=1280, height=800),
                   is_mobile=mobile, has_touch=mobile, accept_downloads=False,
                   service_workers="block", offline=False)
    launch = dict(headless=True, timeout=8000)
    instance = None
    context = None
    try:
        if guard:
            context = await playwright.chromium.launch_persistent_context(
                guard.profile, channel="chromium", ignore_default_args=["--disable-extensions"],
                **launch, **options)
        else:
            instance = await playwright.chromium.launch(**launch)
            if fixture_proxy is not None:
                if origin(reply["url"])[1] != "127.0.0.1" or origin(fixture_proxy)[1] != "127.0.0.1":
                    raise Stop("GUARD")
                # Used solely by the loopback transport test, never accepted by the CLI.
                options["proxy"] = dict(server=fixture_proxy)
            context = await instance.new_context(**options)
        passed = await monitored(context, reply, case, guard, stats)
    finally:
        try:
            if context:
                await context.close()
        finally:
            if instance:
                await instance.close()
    if guard:
        before = stats["stage"]
        stats["stage"] = "FINAL"
        await guard.verify("closed")
        stats["stage"] = before
    if stats["bad"]:
        raise Stop("NETWORK")
    return passed


async def execute(reply, case, nonce, stats):
    stats["stage"] = "TARGET"
    approved_origin(reply["url"])
    guard = Guard(reply["alias"], nonce) if reply["choice"] == "Proxys.io" else None
    if not guard and reply["choice"] != "Напрямую":
        raise Stop("INVALID")
    try:
        if guard:
            stats["stage"] = "ISOLATION"
            await guard.prepare()
        stats["stage"] = "LAUNCH"
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            return await browser(pw, reply, case, guard, stats)
    finally:
        if guard:
            await guard.close()


def run(reply, case, nonce, stats=None, *, executor=execute):
    # The caller owns the counters so a cancelled event loop cannot discard them.
    if stats is None:
        stats = {}
    stats.update(requests=0, bad=False, stage="TARGET")

    async def bounded():
        return await asyncio.wait_for(executor(reply, case, nonce, stats), LIMIT)

    try:
        passed = asyncio.run(bounded())
        if stats["bad"] or not stats["requests"]:
            raise Stop("NETWORK")
        status, reason = ("PASS", "OBSERVED") if passed else ("FAIL", "INTERFACE")
    except (KeyboardInterrupt, asyncio.CancelledError):
        status, reason = "NOT_RUN", "CANCELLED"
    except Stop as error:
        status, reason = "NOT_RUN", "NETWORK" if stats["bad"] else error.args[0]
    except (asyncio.TimeoutError, TimeoutError):
        status, reason = "NOT_RUN", "TIMEOUT"
    except Exception:
        status, reason = "NOT_RUN", "NETWORK" if stats["bad"] else "UNAVAILABLE"
    return status, reason, stats["requests"]
