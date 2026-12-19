"""Closed-by-default Playwright runtime for one synthetic UI observation."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import stat
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit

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


async def marker_area(session, before, hidden):
    """Require a visible footprint, not an isolated antialiased edge pixel."""
    # Use Chromium's PNG decoder in an isolated world on the new test tab.
    # No page scripts, DOM writes, extra requests or on-disk screenshots.
    frame = (await session.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
    world = await session.send("Page.createIsolatedWorld", {"frameId": frame})
    result = await session.send("Runtime.callFunctionOn", {
        "executionContextId": world["executionContextId"],
        "arguments": [{"value": base64.b64encode(png).decode("ascii")} for png in (before, hidden)],
        "returnByValue": True, "awaitPromise": True,
        "functionDeclaration": """async function(before, hidden) {
            async function decode(value) {
                const bytes = Uint8Array.from(atob(value), ch => ch.charCodeAt(0));
                const image = await createImageBitmap(new Blob([bytes], {type: 'image/png'}));
                const {width, height} = image;
                const ctx = new OffscreenCanvas(width, height).getContext('2d');
                ctx.drawImage(image, 0, 0);
                image.close();
                const rgba = ctx.getImageData(0, 0, width, height).data;
                return {width, height, pixels: new Uint32Array(rgba.buffer)};
            }
            const a = await decode(before), b = await decode(hidden);
            if (a.width !== b.width || a.height !== b.height) return null;
            let column, row, across = a.width === 1, down = a.height === 1;
            for (let i = 0; i < a.pixels.length; ++i) {
                if (a.pixels[i] === b.pixels[i]) continue;
                const x = i % a.width, y = Math.floor(i / a.width);
                column ??= x;
                row ??= y;
                across ||= column !== x;
                down ||= row !== y;
                if (across && down) return true;
            }
            return false;
        }""",
    })
    value = result.get("result", {}).get("value")
    if not isinstance(value, bool):
        raise Stop("UNAVAILABLE")
    return value


async def painted(locator, session=None):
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
        # Hiding carets mutates every input's inline style during each capture.
        return await page.screenshot(clip=dict(x=x, y=y, width=w, height=h), caret="initial", timeout=2000)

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
    if before == hidden:
        return False
    return session is None or await marker_area(session, before, hidden)


async def visible(locator, *, scroll=True, interactive=False, session=None):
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
    return exposed and await painted(locator, session)


# Images have their own clocks, invisible to document.getAnimations().
# Read only already received bytes in memory. Do not replay requests, load
# referenced documents, evaluate asset scripts or keep the image in a report.
_IMAGE_LIMIT = 2 * 1024 * 1024


def _clock(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)(ms|s|min|h)?", value.strip())
    if not match:
        raise Stop("UNAVAILABLE")
    scale = {"ms": 1, "s": 1000, "min": 60000, "h": 3600000, None: 1000}
    return float(match[1]) * scale[match[2]]


def _svg_span(data):
    # Only independent, finite SMIL intervals have a known last frame.
    # Never infer completion from the first end in a sequence.
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text or re.search(r"<!ENTITY|<!DOCTYPE|<\?xml-stylesheet", text, re.I):
            raise Stop("UNAVAILABLE")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError, ValueError):
        raise Stop("UNAVAILABLE") from None
    if root.tag.split("}")[-1] != "svg":
        raise Stop("UNAVAILABLE")
    end = 0
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        style = node.text if tag == "style" else node.get("style")
        if style and re.search(r"animation|transition|@|url\s*\(|\\", style, re.I):
            raise Stop("UNAVAILABLE")
        if tag in {"image", "feImage", "foreignObject", "script", "video", "audio"}:
            raise Stop("UNAVAILABLE")
        if tag not in {"animate", "animateColor", "animateMotion", "animateTransform", "set"}:
            continue
        if any(key in node.attrib for key in ("end", "repeatDur", "min", "max")):
            raise Stop("UNAVAILABLE")
        repeat = node.get("repeatCount", "1").strip()
        if not re.fullmatch(r"\d+(?:\.\d+)?", repeat) or float(repeat) <= 0:
            raise Stop("UNAVAILABLE")
        starts = [_clock(t) for t in node.get("begin", "0").split(";")]
        duration = _clock(node.get("dur", ""))
        if duration <= 0:
            raise Stop("UNAVAILABLE")
        end = max(end, max(starts) + duration * float(repeat))
    return end


def _gif_span(data):
    # Walk GIF blocks without decompressing pixels. The final frame stays
    # visible after its onset, so its own hold time only matters on repeats.
    def skip_blocks(pos):
        while data[pos]:
            pos += 1 + data[pos]
        return pos + 1

    def palette(flags):
        return (6 << (flags & 7)) if flags & 128 else 0

    try:
        pos = 13 + palette(data[10])
        frames, delay, repeats = [], 100, 0
        while data[pos] != 0x3B:
            block = data[pos]
            if block == 0x21:
                if data[pos + 1] == 0xF9:
                    if data[pos + 2] != 4:
                        raise Stop("UNAVAILABLE")
                    delay = int.from_bytes(data[pos + 4:pos + 6], "little") * 10
                elif data[pos + 1] == 0xFF:
                    if data[pos + 3:pos + 14] not in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                        raise Stop("UNAVAILABLE")
                    if data[pos + 14:pos + 16] != b"\x03\x01":
                        raise Stop("UNAVAILABLE")
                    repeats = int.from_bytes(data[pos + 16:pos + 18], "little")
                    if not repeats:
                        raise Stop("UNAVAILABLE")
                pos = skip_blocks(pos + 2)
            elif block == 0x2C:
                frames.append(delay if delay >= 20 else 100)
                delay = 100
                pos = skip_blocks(pos + 11 + palette(data[pos + 9]))
            else:
                raise Stop("UNAVAILABLE")
        if not frames:
            raise Stop("UNAVAILABLE")
        return sum(frames) * repeats + sum(frames[:-1])
    except IndexError:
        raise Stop("UNAVAILABLE") from None


def _image_span(data, mime):
    if len(data) > _IMAGE_LIMIT:
        raise Stop("UNAVAILABLE")
    if data.startswith((b"GIF87a", b"GIF89a")):
        return _gif_span(data)
    if mime == "image/svg+xml" or data.lstrip().startswith((b"<", b"\xef\xbb\xbf<")):
        return _svg_span(data)
    if (data.startswith(b"\x89PNG") and b"acTL" in data or
            data[8:12] == b"WEBP" and b"ANIM" in data or
            data[4:8] == b"ftyp" and b"avis" in data[:128]):
        raise Stop("UNAVAILABLE")
    return 0


def _inline_span(url):
    meta, _, encoded = url.partition(",")
    body = unquote_to_bytes(encoded)
    if meta.rsplit(";", 1)[-1].strip().lower() == "base64":
        try:
            body = base64.b64decode(b"".join(body.split()), validate=True)
        except ValueError:
            raise Stop("UNAVAILABLE") from None
    return _image_span(body, meta[5:].split(";")[0].lower())


# These hooks only run in the new test page. Keep native clocks, callback
# arguments, cancellation and return values. Do not collect document content.
SCREEN_ACTIVITY = r"""(() => {
    const nextFrame = window.requestAnimationFrame.bind(window);
    let version = 0, changed = performance.now(), failed = false;
    const mark = () => { version++; changed = performance.now(); };
    const timers = new Set(), frames = new Set(), idle = new Set(), tasks = new Set();
    function observe(schedule, cancel, pending, repeat = false) {
        if (!window[schedule]) return;
        const start = window[schedule], stop = window[cancel];
        window[schedule] = function(callback, ...args) {
            const once = !repeat && typeof callback === 'function';
            const id = start.call(this, once ? function(...values) {
                pending.delete(id);
                mark();
                return callback.apply(this, values);
            } : callback, ...args);
            pending.add(id);
            mark();
            return id;
        };
        window[cancel] = function(id) {
            if (pending.delete(id)) mark();
            return stop.call(this, id);
        };
    }
    observe('setTimeout', 'clearTimeout', timers);
    observe('setInterval', 'clearInterval', timers, true);
    observe('requestAnimationFrame', 'cancelAnimationFrame', frames);
    observe('requestIdleCallback', 'cancelIdleCallback', idle);
    // Native timeout signals do not go through window.setTimeout. Observe
    // the original signal so both onabort and event listeners retain their
    // ordering, abort reason and active-time clock.
    if (window.AbortSignal?.timeout) {
        const timeout = AbortSignal.timeout;
        AbortSignal.timeout = function(milliseconds) {
            const signal = timeout.call(this, milliseconds);
            tasks.add(signal);
            mark();
            signal.addEventListener('abort', () => { tasks.delete(signal); mark(); }, {once:true});
            return signal;
        };
    }
    // Playwright's page worker events exclude SharedWorker (including
    // inline workers). A shared port cannot attest to all pending work.
    if (window.SharedWorker) {
        window.SharedWorker = new Proxy(window.SharedWorker, {
            construct(target, args, ctor) {
                const worker = Reflect.construct(target, args, ctor);
                failed = true;
                mark();
                return worker;
            }
        });
    }
    if (window.scheduler?.postTask) {
        const post = scheduler.postTask;
        scheduler.postTask = function(...args) {
            const job = post.apply(this, args);
            tasks.add(job);
            mark();
            const done = () => { tasks.delete(job); mark(); };
            job.then(done, error => { if (error?.name !== 'AbortError') failed = true; done(); });
            return job;
        };
    }
    // An animation can drive an onfinish callback without a connected
    // target. Neither document nor ShadowRoot lists such a timeline.
    const effects = new Set();
    function track(animation) {
        effects.add(animation);
        animation.addEventListener('finish', mark);
        return animation;
    }
    const animate = Element.prototype.animate;
    Element.prototype.animate = function(...args) {
        return track(animate.apply(this, args));
    };
    window.Animation = new Proxy(window.Animation, {
        construct(target, args, ctor) {
            return track(Reflect.construct(target, args, ctor));
        }
    });
    const playing = a => a.pending || a.playState === 'running';
    // A loaded resource can still change the page at a media cue or at
    // playback end, without another request or a JavaScript timer.
    // An element adopted from an iframe retains the original window's
    // prototype. Identify it by namespace and local name in the new tree.
    const htmlNS = 'http://www.w3.org/1999/xhtml';
    const svgNS = 'http://www.w3.org/2000/svg';
    const media = new Set();
    function watchMedia(node) {
        if (node.namespaceURI !== htmlNS || (node.localName !== 'video' && node.localName !== 'audio') ||
            media.has(node)) return;
        media.add(node);
        for (const name of ['loadstart', 'loadeddata', 'play', 'playing', 'pause', 'waiting',
                            'seeking', 'seeked', 'emptied', 'ended', 'error', 'ratechange']) {
            node.addEventListener(name, mark);
        }
        mark();
    }
    // A player can be started from a detached element. Preserve the
    // original play promise, including its cancellation and rejection.
    const player = HTMLMediaElement.prototype;
    // new Audio() and detached videos may start by setting autoplay,
    // without calling play() or ever being inserted in a document.
    window.Audio = new Proxy(window.Audio, {
        construct(target, args, ctor) {
            const node = Reflect.construct(target, args, ctor);
            watchMedia(node);
            return node;
        }
    });
    // setAttribute('autoplay', '') need not invoke the JS property
    // setter. Register detached players at creation, before either path.
    for (const name of ['createElement', 'createElementNS']) {
        const create = Document.prototype[name];
        Document.prototype[name] = function(...args) {
            const node = create.apply(this, args);
            watchMedia(node);
            return node;
        };
    }
    // A detached copy can inherit autoplay without calling play() or
    // createElement(). Include imported fragments and nested players.
    // Range builds its own fragments without invoking cloneNode().
    const copies = [[Node.prototype, 'cloneNode'], [Document.prototype, 'importNode'],
                    [Range.prototype, 'cloneContents'], [Range.prototype, 'extractContents'],
                    [Range.prototype, 'createContextualFragment']];
    for (const [proto, name] of copies) {
        const copy = proto[name];
        proto[name] = function(...args) {
            const node = copy.apply(this, args);
            watchMedia(node);
            if (node.querySelectorAll) {
                for (const child of node.querySelectorAll('audio,video')) watchMedia(child);
            }
            return node;
        };
    }
    // Players obtained from markup may first become active when their
    // source is assigned. Retain the native validation and return value.
    for (const key of ['autoplay', 'src', 'srcObject']) {
        const property = Object.getOwnPropertyDescriptor(player, key);
        if (!property?.set) continue;
        Object.defineProperty(player, key, {...property, set(value) {
            property.set.call(this, value);
            watchMedia(this);
        }});
    }
    // Web Audio uses a separate clock. Waiting for the network, the
    // context to resume or a call to stop() does not establish completion.
    // Buffer sources overload start(); other nodes can inherit it.
    for (const type of [window.AudioScheduledSourceNode, window.AudioBufferSourceNode,
                        window.OscillatorNode, window.ConstantSourceNode]) {
        if (!type || !Object.hasOwn(type.prototype, 'start')) continue;
        const start = type.prototype.start;
        type.prototype.start = function(...args) {
            const result = start.apply(this, args);
            tasks.add(this);
            mark();
            const ended = event => {
                if (!event.isTrusted) return;
                this.removeEventListener('ended', ended, true);
                tasks.delete(this);
                mark();
            };
            this.addEventListener('ended', ended, true);
            return result;
        };
    }
    const play = player.play;
    player.play = function(...args) {
        const result = play.apply(this, args);
        watchMedia(this);
        tasks.add(result);
        mark();
        const done = () => { tasks.delete(result); mark(); };
        result.then(done, e => { if (e?.name !== 'AbortError') failed = true; done(); });
        return result;
    };
    function mediaBusy(node) {
        if (node.seeking || node.networkState === HTMLMediaElement.NETWORK_LOADING) return true;
        if (node.ended) return false;
        if (!node.paused) return true;
        // An autoplay request can still be waiting for data or permission.
        // An idle manual player with no pending action need not be played.
        return node.autoplay && (node.srcObject || node.currentSrc ||
               node.hasAttribute('src') || node.querySelector('source'));
    }
    // A document's mutation observer, selectors and getAnimations() do
    // not cross shadow boundaries. Watch each tree, including nested hosts
    // and components whose animation moves a different element on screen.
    const internals = new Map();
    const attachState = HTMLElement.prototype.attachInternals;
    if (attachState) HTMLElement.prototype.attachInternals = function(...args) {
        const state = attachState.apply(this, args);
        internals.set(this, state);
        mark();
        return state;
    };
    // SVG SMIL has a separate timeline. A future start, a repeat or a
    // paused clock is not evidence of completion. Require a real endEvent.
    const svgDone = new WeakSet();
    function svgEvent(event) {
        if (!event.isTrusted) return;
        if (event.type === 'endEvent') svgDone.add(event.target);
        else svgDone.delete(event.target);
        mark();
    }
    const roots = new Set();
    const mutations = new MutationObserver(mark);
    function watch(root) {
        if (roots.has(root)) return;
        roots.add(root);
        root.addEventListener('load', mark, true);
        root.addEventListener('scroll', mark, true);
        // Opening a popover need not mutate an attribute in the DOM.
        for (const event of ['beforetoggle', 'toggle', 'close', 'fullscreenchange'])
            root.addEventListener(event, mark, true);
        mutations.observe(root, {subtree:true, childList:true, attributes:true, characterData:true});
        for (const event of ['beginEvent', 'repeatEvent', 'endEvent'])
            root.addEventListener(event, svgEvent, true);
        for (const event of ['animationend', 'animationcancel', 'transitionend', 'transitioncancel'])
            root.addEventListener(event, mark, true);
        mark();
    }
    watch(document);
    // Chromium can supply the root of a parser-created closed component.
    // The ordinary shadowRoot property cannot expose this tree.
    Object.defineProperty(window, '__maWatchTree', {value: root => {
        if (!(root instanceof ShadowRoot)) return null;
        if (roots.has(root)) return false;
        watch(root);
        return true;
    }});
    const attach = Element.prototype.attachShadow;
    Element.prototype.attachShadow = function(...args) {
        const root = attach.apply(this, args);
        watch(root);
        return root;
    };
    // Declarative roots are created by the parser, without attachShadow.
    // Discover them only after a change, not on every animation frame.
    let scanned = -1;
    function busy() {
        if (scanned !== version) {
            const before = version;
            for (const root of roots) {
                if (!root.isConnected) continue;
                for (const element of root.querySelectorAll('*')) {
                    if (element.shadowRoot) watch(element.shadowRoot);
                    watchMedia(element);
                }
            }
            scanned = version;
            if (before !== version) return true;
        }
        for (const [host, state] of internals) {
            // An explicit attribute overrides the custom element's default.
            if (host.isConnected && !host.hasAttribute('aria-busy') &&
                state.ariaBusy?.toLowerCase() === 'true') return true;
        }
        for (const node of media) {
            if (mediaBusy(node)) return true;
        }
        for (const effect of effects) {
            if (playing(effect)) return true;
        }
        for (const root of roots) {
            if (!root.isConnected) continue;
            if (root.querySelector('[aria-busy="true" i],meta[http-equiv="refresh" i]') ||
                root.getAnimations().some(playing)) return true;
            for (const node of root.querySelectorAll('animate,animateTransform,animateMotion,set')) {
                if (node.namespaceURI !== svgNS) continue;
                if (!svgDone.has(node)) return true;
                // Chromium returns the current or *next* interval, including
                // beginElementAt() and changes made by an endEvent listener.
                // Only a finished timeline with no interval can settle.
                try {
                    node.getStartTime();
                    return true;
                } catch (error) {
                    if (error.name !== 'InvalidStateError') return true;
                }
            }
        }
        return false;
    }
    addEventListener('load', mark, {once:true});
    function sample() {
        // false means unobservable, null means still in progress.
        if (failed) return false;
        if (document.readyState !== 'complete' || timers.size || frames.size ||
            idle.size || tasks.size || document.fonts.status === 'loading' ||
            performance.now() - changed < 500 || busy()) return null;
        // A same-origin child can schedule a change in its parent. A frame
        // without an accessible observer cannot establish a stable sample.
        let stamp = String(version);
        for (let i = 0; i < window.length; i++) {
            let child;
            try { child = window.frames[i].__maScreenState?.(); }
            catch { return null; }
            if (child === false) return false;
            if (child == null) return null;
            stamp += '(' + child + ')';
        }
        return stamp;
    }
    // data: images have no network event. Include selected sources and
    // CSS layers, including those in watched components and nested frames.
    // Opaque blob images cannot establish a confirmed final frame.
    Object.defineProperty(window, '__maImages', {value: () => {
        const images = new Set();
        // display:none on a dismissed host suppresses its own background,
        // generated styles and descendants. A shared URL can still be
        // active elsewhere. Do not infer visibility from a tag or class.
        const display = new WeakMap();
        function displayed(node) {
            if (!node) return true;
            if (!display.has(node)) {
                const host = node.parentNode?.nodeType === 11 ? node.parentNode.host : null;
                const parent = node.assignedSlot || node.parentElement || host;
                display.set(node, getComputedStyle(node).display !== 'none' && displayed(parent));
            }
            return display.get(node);
        }
        let bytes = 0;
        function add(src) {
            if (!src) return;
            src = src.trim().replace(/[\t\n\r]/g, '');
            if (images.has(src)) return;
            if (/^blob:/i.test(src)) throw new Error();
            // FileReader may label a playable GIF as application/octet-stream.
            // Inspect bytes for every inline image, including an absent type.
            if (!/^data:/i.test(src)) {
                const url = new URL(src, document.baseURI);
                if (url.protocol === 'http:' || url.protocol === 'https:') {
                    url.hash = '';
                    images.add(url.href);
                }
                return;
            }
            bytes += src.length;
            if (bytes > 2097152) throw new Error();
            images.add(src);
        }
        function styles(s) {
            for (const value of [s.backgroundImage, s.maskImage, s.borderImageSource,
                                 s.listStyleImage, s.content]) {
                if (!value || !value.includes('url(')) continue;
                for (const m of value.matchAll(/url\("([^"]*)"\)/g)) add(m[1]);
            }
        }
        try {
            for (const root of roots) {
                if (!root.isConnected) continue;
                for (const node of root.querySelectorAll('*')) {
                    if (!displayed(node)) continue;
                    const tag = node.localName;
                    if (node.namespaceURI === htmlNS) {
                        if (tag === 'img') add(node.currentSrc);
                        if (tag === 'input' && node.type === 'image') add(node.src);
                        if (tag === 'video') add(node.poster);
                        // A GIF can paint without an img or a child document.
                        if (tag === 'object') add(node.data);
                        if (tag === 'embed') add(node.src);
                    } else if (node.namespaceURI === svgNS && (tag === 'image' || tag === 'feImage')) {
                        add(node.href.baseVal);
                    }
                    const style = getComputedStyle(node);
                    styles(style);
                    // Generated layers can paint with content:normal. Query
                    // the active host, not cached URLs from dismissed layers.
                    if (node.matches(':modal, :popover-open, :fullscreen'))
                        styles(getComputedStyle(node, '::backdrop'));
                    if (style.display.includes('list-item'))
                        styles(getComputedStyle(node, '::marker'));
                    if (tag === 'input' && node.type === 'file')
                        styles(getComputedStyle(node, '::file-selector-button'));
                    if ((tag === 'input' || tag === 'textarea') && node.matches(':placeholder-shown'))
                        styles(getComputedStyle(node, '::placeholder'));
                    // Chromium also paints these on table cells and other
                    // block containers. Let it resolve the generated styles.
                    styles(getComputedStyle(node, '::first-letter'));
                    styles(getComputedStyle(node, '::first-line'));
                    for (const pseudo of ['::before','::after']) {
                        const s = getComputedStyle(node, pseudo);
                        if (s.content !== 'none' && s.content !== 'normal') styles(s);
                    }
                }
            }
            for (let i = 0; i < window.length; i++) {
                const frame = window.frames[i];
                if (displayed(frame.frameElement)) {
                    for (const src of frame.__maImages()) add(src);
                }
            }
            return [...images];
        } catch { return null; }
    }});
    // Measure the declared playback span in visible browser frames,
    // starting only after load and layout. A change invalidates the
    // sample. This barrier alone can never accept a marker.
    Object.defineProperty(window, '__maImageFrames', {value: (ms, version) =>
        new Promise(resolve => {
            let start;
            function tick(time) {
                if (document.visibilityState !== 'visible' || sample() !== version) return resolve(false);
                start ??= time;
                if (time - start < ms) nextFrame(tick);
                else nextFrame(() => resolve(sample() === version));
            }
            nextFrame(tick);
        })
    });
    // The observer's own frame must not look like application activity.
    Object.defineProperty(window, '__maScreenState', {value: wait => {
        if (!wait) return sample();
        return new Promise(resolve => {
            function poll() {
                const v = sample();
                if (v === null) nextFrame(poll);
                else resolve(v);
            }
            poll();
        });
    }});
})()"""


class ObservationTraffic:
    """Track completion of response bodies, including follow-up requests from JS."""

    def __init__(self, context):
        self.pending = set()
        self.workers = set()
        self.images = []
        self.image_spans = {}
        self.sources = set()
        self.completed = 0
        self.destination = self.version = None
        self.navigation_pending = False
        self.navigation_done = asyncio.Event()
        self.changed = asyncio.Event()
        context.on("request", self.started)
        context.on("requestfinished", self.finished)
        context.on("requestfailed", self.finished)

    def worker_started(self, worker):
        # Dedicated workers have their own event loops. Even with no pending
        # request, a worker can still post a delayed result to the page.
        self.workers.add(worker)
        self.changed.set()

        def closed(*_):
            self.workers.discard(worker)
            self.changed.set()

        worker.on("close", closed)

    def started(self, request):
        self.pending.add(request)
        self.changed.set()

    def finished(self, request):
        if request in self.pending:
            self.pending.remove(request)
            if self.destination and request.resource_type in ("image", "document"):
                self.images.append(request)
            self.completed += 1
        self.changed.set()

    @staticmethod
    async def active_sources(page):
        urls = await page.evaluate("() => window.__maImages()")
        if urls is None:
            raise Stop("UNAVAILABLE")
        return set(urls)

    async def image_span(self, page):
        # A dismissed backdrop remains in the browser's resource history.
        # Match the current layers on every sample. Keep the response and
        # its original completion count even if its source is no longer used.
        self.sources = await self.active_sources(page)
        duration = max((_inline_span(url) for url in self.sources if url[:5].lower() == "data:"), default=0)
        for request in self.images:
            if request.url.partition("#")[0] not in self.sources:
                continue
            if request in self.image_spans:
                duration = max(duration, self.image_spans[request])
                continue
            # Without a type attribute, Chromium may render the image as
            # a nested document. Use the browser's resolved content type
            # even when the HTTP header is missing. Never read HTML bodies.
            if request.resource_type == "document":
                frame = request.frame
                if frame == page.main_frame or frame.is_detached():
                    continue
                mime = await frame.evaluate("() => document.contentType")
                if not mime.startswith("image/"):
                    continue
            response = await request.response()
            if response is None:
                raise Stop("UNAVAILABLE")
            if request.resource_type == "image":
                mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            # Chromium can play animated bytes despite a static Content-Type.
            # Keep the same size limits and inspect the original response only.
            if int(response.headers.get("content-length", 0)) > _IMAGE_LIMIT:
                raise Stop("UNAVAILABLE")
            span = _image_span(await response.body(), mime)
            self.image_spans[request] = span
            duration = max(duration, span)
        return duration

    async def settle(self, stats):
        # A quiet interval alone is insufficient while a response is outstanding.
        while True:
            if stats["bad"]:
                raise Stop("NETWORK")
            self.changed.clear()
            if self.pending or self.workers:
                await self.changed.wait()
            else:
                try:
                    await asyncio.wait_for(self.changed.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    if not self.pending and not self.workers and not self.changed.is_set():
                        return


async def form_result(traffic, field, marker, stats):
    while True:
        await traffic.settle(stats)
        seen = await marker_visible(marker)
        value = await field.input_value()
        # A new validation may have started while reading the DOM or measuring paint.
        if not traffic.changed.is_set():
            return value == "Synthetic sample" and seen


async def marker_visible(marker, *, scroll=True, session=None):
    try:
        await marker.wait_for(state="visible", timeout=2000)
    except Exception as exc:
        from playwright.async_api import TimeoutError as MarkerTimeout
        if isinstance(exc, MarkerTimeout):
            return False
        raise
    return await visible(marker, scroll=scroll, session=session)


async def watch_closed_trees(session):
    """Bind observers inside declarative closed roots in our isolated tab."""
    # Use only tree structure and transient node IDs. Do not persist the
    # protocol reply, DOM content, attributes, or remote object handles.
    pending = [(await session.send("DOM.getDocument", {"depth": -1, "pierce": True}))["root"]]
    changed = False
    while pending:
        node = pending.pop()
        pending.extend(node.get("children", ()))
        if "contentDocument" in node:
            pending.append(node["contentDocument"])
        for root in node.get("shadowRoots", ()):
            if root["shadowRootType"] == "user-agent":
                continue
            pending.append(root)
            if root["shadowRootType"] != "closed":
                continue
            result = await session.send("DOM.resolveNode", {"backendNodeId": root["backendNodeId"]})
            handle = result["object"]["objectId"]
            try:
                response = await session.send("Runtime.callFunctionOn", {
                    "objectId": handle, "returnByValue": True,
                    "functionDeclaration": "function(){return this.ownerDocument.defaultView.__maWatchTree(this)}",
                })
                observed = response["result"].get("value")
                if not isinstance(observed, bool):
                    raise Stop("UNAVAILABLE")
                changed |= observed
            finally:
                await session.send("Runtime.releaseObject", {"objectId": handle})
    return changed


async def stable_screen(page, traffic, stats):
    # Network completion and a quiet document are prerequisites, never proof.
    while True:
        await traffic.settle(stats)
        version = await page.evaluate("() => window.__maScreenState(true)")
        if version is False:
            raise Stop("UNAVAILABLE")
        if version is not None and not traffic.changed.is_set():
            if await watch_closed_trees(traffic.session):
                continue
            span = await traffic.image_span(page)
            if span > 7000:
                raise Stop("UNAVAILABLE")
            if span and not await page.evaluate("args => window.__maImageFrames(...args)", [span, version]):
                continue
            if not traffic.changed.is_set() and await page.evaluate("() => window.__maScreenState()") == version:
                return version


async def screen_result(page, marker, traffic, case, stats):
    while True:
        version = await stable_screen(page, traffic, stats)
        if page.url != traffic.destination:
            raise Stop("CONTROL")
        seen = await marker_visible(marker, scroll=case != "mobile", session=traffic.session)
        if seen and case == "mobile":
            seen = await marker.evaluate("""el => {
                const r=el.getBoundingClientRect();
                return innerWidth===390 && innerHeight===844 &&
                    r.left>=0 && r.right<=390 && r.top>=0 && r.bottom<=844 &&
                    document.documentElement.scrollWidth<=390;
            }""")
        # A new request or DOM change while checking the pixels invalidates the
        # entire sample, even if a preliminary heading was already visible.
        if (await traffic.active_sources(page) == traffic.sources and
                await page.evaluate("() => window.__maScreenState()") == version and not traffic.changed.is_set()):
            traffic.version = version
            return seen


async def observe(page, reply, case, stats, traffic):
    """Observe a synthetic marker. Never submit a form or export visible text."""
    stats["stage"] = "LOAD"
    if case != "form":
        page.on("worker", traffic.worker_started)
        await page.add_init_script(SCREEN_ACTIVITY)
        traffic.destination = await page.evaluate("url => new URL(url).href", reply["url"])
        traffic.navigation_pending = True
    response = await page.goto(reply["url"], wait_until="domcontentloaded")
    if not response or not response.ok:
        raise Stop("PAGE")
    if stats["bad"]:
        raise Stop("NETWORK")
    marker = page.get_by_test_id(reply["expected"])
    if case == "navigation":
        await asyncio.wait_for(stable_screen(page, traffic, stats), timeout=5)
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
        traffic.destination = dest
        traffic.navigation_pending = True
        # click() may finish before an async handler even starts navigating.
        # Arm first to catch synchronous commits and same-document transitions.
        traffic.navigation_done.clear()
        # The click timeout covers actionability. Both native and scripted
        # commits use the same independent navigation budget below.
        await link.click(timeout=4000, no_wait_after=True)
        await asyncio.wait_for(traffic.navigation_done.wait(), timeout=7)
        if stats["bad"]:
            raise Stop("NETWORK")
        if page.url != dest:
            raise Stop("CONTROL")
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
    return await asyncio.wait_for(screen_result(page, marker, traffic, case, stats), timeout=7)


async def guarded_observation(context, reply, case, guard, stats):
    site = origin(reply["url"])
    traffic = ObservationTraffic(context)

    def stop():
        # Keep the first failing stage even if later callbacks run during teardown.
        stats.setdefault("fault", stats.get("stage", "READY"))
        stats["bad"] = True
        traffic.navigation_done.set()
        if guard:
            stats["lost"].set()

    async def restrict(route):
        request = route.request
        try:
            allowed = (request.method in ("GET", "HEAD") and origin(request.url) == site and
                       not request.redirected_from and request.resource_type != "eventsource")
            if (allowed and traffic.destination and request.resource_type == "document"
                    and request.frame == page.main_frame):
                allowed = traffic.navigation_pending and request.url == traffic.destination
                traffic.navigation_pending = False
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

    def navigated(frame):
        if frame != page.main_frame or not traffic.destination:
            return
        if frame.url != traffic.destination:
            stop()
            return
        # A pushState transition also consumes the one permitted destination.
        traffic.navigation_pending = False
        traffic.navigation_done.set()

    page.on("framenavigated", navigated)
    # A separate response filter on this newly created page stops redirects
    # before Chromium follows them. Never attach to an existing browser.
    session = await context.new_cdp_session(page)
    traffic.session = session

    async def filter_response(event):
        code = event.get("responseStatusCode", 0)
        refresh = any(h["name"].lower() == "refresh" for h in event.get("responseHeaders", []))
        if not 200 <= code < 300 or refresh:
            stop()
            await session.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
        else:
            await session.send("Fetch.continueRequest", {"requestId": event["requestId"]})

    session.on("Fetch.requestPaused", filter_response)
    await session.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Response"}]})
    result = await observe(page, reply, case, stats, traffic)
    if guard and not stats["bad"]:
        before = stats["stage"]
        stats["stage"] = "FINAL"
        await guard.extension(context)
        await guard.verify("observed")
        stats["stage"] = before
    if result and traffic.destination:
        if await traffic.active_sources(page) != traffic.sources:
            raise Stop("UNAVAILABLE")
        version = await page.evaluate("() => window.__maScreenState()")
        if page.url != traffic.destination or version is None or version != traffic.version:
            raise Stop("UNAVAILABLE")
    if stats["bad"] or not stats["requests"] or (result and traffic.changed.is_set()):
        raise Stop("NETWORK")
    if result and traffic.destination:
        if traffic.pending or traffic.workers or traffic.completed != stats["requests"]:
            raise Stop("NETWORK")
        stats["completedRequests"] = traffic.completed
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
