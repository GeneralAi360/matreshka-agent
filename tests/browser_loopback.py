"""Local-only browser acceptance, outside the installed skill package."""
import base64
import http.client
import io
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
import wave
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
            if log["mode"] in ("clear-field", "restore-field"):
                restore = b"true" if log["mode"] == "restore-field" else b"false"
                return self.respond(b'<link rel="icon" href="data:,"><input data-testid="field">'
                    b'<output data-testid="preview" hidden>Result</output><script>'
                    b"const field=document.querySelector('input'), restore=" + restore + b";"
                    b"field.oninput=()=>{const value=field.value;if(restore)field.value='';"
                    b"setTimeout(()=>{field.value=restore?value:'';"
                    b"document.querySelector('output').hidden=false},930)}</script>")
            if self.path == "/validate":
                if log["mode"] == "pending":
                    release.wait(12)
                    self.close_connection = True
                    return
                release.wait(1.25)
                if log["mode"] == "disconnect":
                    self.close_connection = True
                    return
                return self.respond(b"done", 503 if log["mode"] == "late-error" else 200)
            if log["mode"] in ("late-error", "late-ok", "late-hidden", "disconnect", "pending"):
                keep = b"false" if log["mode"] == "late-hidden" else b"true"
                return self.respond(b'<link rel="icon" href="data:,"><input data-testid="field">'
                    b'<output data-testid="preview" hidden>Preliminary</output><script>'
                    b"document.querySelector('input').oninput=async()=>{"
                    b"const box=document.querySelector('output');box.hidden=false;"
                    b"const r=await fetch('/validate');box.hidden=!r.ok||!" + keep + b"}</script>")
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
            if log["mode"] == "noninteractive":
                style = b'<style>h1,a,input {pointer-events:none}</style>'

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


@contextmanager
def dynamic_screen():
    """Local page with an immediate marker and a later, independently observed verdict."""
    state = dict(case="mobile", mode="ok", visits=[], completed=0)
    # Deterministic, silent blue VP8 test clip. No external URL or player.
    # ffmpeg -f lavfi -i color=blue:s=32x24:r=3:d=2.4 -an -c:v libvpx -threads 1
    #   -flags:v +bitexact -fflags +bitexact -map_metadata -1 -f webm pipe:1 | base64
    video = (
        'data:video/webm;base64,'
        'GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwH/////////EU2bdKtNu4tTq4QVSalmU6yBoU27i1'
        'OrhBZUrmtTrIG7TbuMU6uEElTDZ1OsggEI7AEAAAAAAABoAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
        'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSa'
        'lmlSrXsYMPQkBNgIRMYXZmV0GETGF2ZhZUrmvIrgEAAAAAAAA/14EBc8WIAAAAAAAAAAGcgQAitZyDdW5kiIEAhoVWX1ZQ'
        'OIOBASPjg4QT3kNV4JCwgSC6gRiagQJVsIRVuYEBElTDZ6xzc6ljwItjxYgAAAAAAAAAAWfImEWjh0VOQ09ERVJEh4tMYX'
        'ZjIGxpYnZweB9DtnVAh+eBAKO9gQAAgNACAJ0BKiAAGAAARwiFhYiFhIgCAgJ1qgP4AgghCD0A/v9NEv/8WFfxYV/FhX/x'
        'YV/8/M7txfzmAKOVgQFNALEBAAUQrAAYABhYL/QACHAAo5WBApsAsQEABRCsABgAGFgv9AAIcACjlYED6ACxAQAFEKwAGA'
        'AYWC/0AAhwAB9DtnXg54IFNaOVgQAAALEBAAUQrAAYABhYL/QACHAAo5WBAU4AsQEABRCsABgAGFgv9AAIcACjlYECmwCx'
        'AQAFEKwAGAAYWC/0AAhwAKOVgQPoALEBAAUQEBRgAGFgv9AAIcAA'
    )
    media = f"""const clip = document.createElement('video');
        clip.width = 32; clip.height = 24; clip.muted = true; clip.playsInline = true;
        clip.src = '{video}';"""
    wav = io.BytesIO()
    with wave.open(wav, "wb") as audio:
        audio.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes([128]) * 21600)
    sound = "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode()
    hidden = "clip.onended = () => el.hidden = true;"
    background = f"""const v = document.createElement('audio'); v.muted = true;
        v.src = '{sound}'; v.setAttribute('autoplay', '');
        v.onended = () => el.hidden = !el.hidden;"""
    # The heading looks final until a detached player or a scheduled sound
    # ends. Only that event starts the second request. No timer drives it.
    detached = """const holder = document.createElement('div');
        holder.innerHTML = '<audio autoplay></audio>';"""
    web_audio = """const ctx = window.lesson = new AudioContext(); ctx.resume();"""
    buffer = web_audio + """
        const v = ctx.createBufferSource(); v.buffer = ctx.createBuffer(1, 19200, 8000);
        v.connect(ctx.destination);"""
    sounds = {
        "clone": detached + f"""const v = holder.firstChild.cloneNode(true);
            v.muted = true; v.src = '{sound}';""",
        "import": detached + f"""const v = document.importNode(holder, true).firstChild;
            v.muted = true; v.setAttribute('src', '{sound}');""",
        "range": detached + f"""const range = document.createRange();
            range.selectNodeContents(holder);
            const v = range.cloneContents().querySelector('audio');
            v.muted = true; v.setAttribute('src', '{sound}');""",
        "fragment": f"""const range = document.createRange();
            const v = range.createContextualFragment('<audio autoplay></audio>').firstChild;
            v.muted = true; v.setAttribute('src', '{sound}');""",
        "sample": buffer + "v.start();",
        "loop": buffer + "v.loop = true; v.start();",
        "idle": buffer,
        "stop": buffer + "v.loop = true; v.start(); v.stop(ctx.currentTime + 1.8);",
        "oscillator": web_audio + """const v = ctx.createOscillator();
            v.start(ctx.currentTime + 1); v.stop(ctx.currentTime + 2);""",
        "constant": web_audio + """const v = new ConstantSourceNode(ctx);
            v.start(); v.stop(ctx.currentTime + 2);""",
    }
    scripts = {
        "ok": "",
        "media-attribute-hide": background,
        "media-attribute-show": background + "el.hidden = true;",
        "media-hide": media + hidden + "document.body.append(clip); clip.autoplay = true;",
        "media-show": media + """el.hidden = true; clip.playbackRate = 0.7;
            clip.onended = () => el.hidden = false; document.body.append(clip); clip.play();""",
        "media-loop": media + "clip.loop = true; document.body.append(clip); clip.play();",
        "media-idle": media + "clip.preload = 'none'; document.body.append(clip);",
        "media-detached": media + hidden + "clip.play();",
        "media-shadow": media + hidden + """const host = document.createElement('div');
            document.body.append(host);
            host.attachShadow({mode:'closed'}).append(clip); clip.play();""",
        "media-parser": f"""const host = document.createElement('article'); document.body.append(host);
            host.setHTMLUnsafe('<div><template shadowrootmode="closed">' +
                '<video muted playsinline autoplay width=32 height=24 src="{video}" ' +
                'onended="document.getElementsByTagName(&quot;h1&quot;)[0].hidden = true"></video></template></div>');""",
        "media-sound": f"""const audio = new Audio(); audio.muted = true;
            audio.onended = () => el.hidden = true;
            audio.src = '{sound}'; audio.autoplay = true;""",
        "media-frame": media + """const f = document.createElement('iframe'); document.body.append(f);
            f.contentDocument.body.innerHTML = '<video autoplay muted playsinline></video>';
            const v = f.contentDocument.querySelector('video');
            v.onended = () => el.hidden = true; v.src = clip.src;""",
        "media-request": media + """document.body.append(clip);
            clip.onended = async () => {await (await fetch('/second')).text(); el.hidden = true;};
            clip.play();""",
        "hide": "el.hidden = true",
        "link-hide": "setTimeout(() => el.hidden = true, 900)",
        "overflow": "document.body.style.width = '650px'",
        "move": "el.style.marginTop = '900px'",
        "history": "history.pushState({}, '', '/elsewhere')",
        "redirect": "location.replace('/elsewhere')",
        "timer": "setTimeout(() => el.hidden = true, 1150)",
        "signal": """const sig = AbortSignal.timeout(1900);
            sig.addEventListener("abort", () => el.hidden = true);""",
        "expiry": "AbortSignal.timeout(2850).onabort = () => el.hidden = true",
        "reveal": """el.hidden = true;
            const sig = AbortSignal.timeout(2850);
            sig.onabort = () => el.hidden = sig.reason.name !== "TimeoutError";""",
        "nested": """const f = document.createElement("iframe"); document.body.append(f);
            f.contentWindow.setTimeout(() => el.hidden = true, 1800);""",
        "shared": """const script = new Blob([
                "onconnect = e => { const p = e.ports[0];",
                "AbortSignal.timeout(1900).onabort = () => { p.postMessage(false); close(); }; };"
            ], {type: "text/javascript"});
            const w = new SharedWorker(URL.createObjectURL(script));
            w.port.onmessage = () => { el.hidden = true; w.port.close(); };""",
        "worker": """const w = new Worker("/late.js");
            w.onmessage = () => { el.hidden = true; w.terminate(); };""",
        "chain": "await (await fetch('/second')).text(); el.hidden = true",
        "frame": """const start = performance.now();
            requestAnimationFrame(function tick(t) {
                if (t - start < 1500) requestAnimationFrame(tick); else el.hidden = true;
            });""",
        "task": "scheduler.postTask(() => el.hidden = true, {delay: 1200})",
        "cancel": """const hide = () => el.hidden = true;
            cancelAnimationFrame(requestAnimationFrame(hide));
            const ctrl = new AbortController();
            scheduler.postTask(hide, {delay: 2000, signal: ctrl.signal}).catch(() => {});
            ctrl.abort();
            clearInterval(setTimeout(hide, 4000));""",
        "oscillate": "setInterval(() => el.hidden = !el.hidden, 70)",
        "busy": "el.setAttribute('aria-busy', 'true')",
        "restore": "el.hidden = true; setTimeout(() => el.hidden = false, 800)",
        "offset": "el.style.transform = 'translateX(-900px)'",
    }

    # Styles and mutations in a component are not part of its owner's
    # Document.getAnimations() or MutationObserver subtree.
    component = """
        const host = document.createElement("catalog-card");
        el.replaceWith(host);
        const root = host.attachShadow({mode:'open'});
        root.innerHTML = '<section><div></div><item-card></item-card></section>';
        const inner = root.querySelector('item-card').attachShadow({mode:'open'});
        inner.append(el);
        const css = document.createElement('style');
        css.textContent = '@keyframes hide { to {visibility:hidden} }' +
                          'h1, section {animation:hide .1s 1.8s forwards}';
    """
    svg_event = component + """
        const box = document.createElement('div');
        box.innerHTML = '<svg height="10" width="10"><circle cx="5" cy="5" r="3">' +
            '<animate attributeName="opacity" from=".2" to="1" begin=".8s" ' +
            'dur="1.1s" repeatCount="2" fill="freeze"/></circle></svg>';
        box.querySelector('animate').addEventListener('endEvent', () => el.hidden = !el.hidden);
        root.append(box);
    """
    restart = component + """
        const box = document.createElement('div');
        box.innerHTML = '<svg height="10" width="10"><circle cx="5" cy="5" r="3">' +
            '<animate attributeName="opacity" from=".2" to="1" begin="0s" dur=".3s" fill="freeze"/>' +
            '</circle></svg>';
        const pulse = box.querySelector('animate');
        let ends = 0;
        pulse.addEventListener('endEvent', () => {
            if (++ends === 2) el.hidden = !el.hidden;
            else if (el.hidden) pulse.setAttribute('begin', '2.6s');
        });
        root.append(box);
    """
    defaults = component + """
        customElements.define('catalog-card', class extends HTMLElement {
            constructor() { super(); this.attachInternals().ariaBusy = 'true'; }
        });
    """
    scripts.update({
        "restart": restart + "pulse.beginElementAt(2.6)",
        "reschedule": restart + "el.hidden = true",
        "svg-hide": svg_event,
        "svg-show": svg_event + "el.hidden = true",
        "busy-default": defaults,
        "override": defaults + "host.setAttribute('aria-busy', 'false')",
        "shadow": component + "inner.append(css)",
        "unbound": """const a = new Animation(new KeyframeEffect(null, [], 1700), document.timeline);
            a.onfinish = () => el.hidden = true; a.play();""",
        "detached": """const a = document.createElement('div').animate([], 1750);
            a.finished.then(() => el.hidden = true);""",
        "ancestor": component + "root.append(css)",
        "declarative": """const fragment = document.createElement('div');
            fragment.setHTMLUnsafe('<catalog-card><template shadowrootmode="open">' +
                '<style>section {animation:hide .1s 1.8s forwards} @keyframes hide {to {visibility:hidden}}</style>' +
                '<section></section></template></catalog-card>');
            document.body.append(fragment);
            fragment.firstChild.shadowRoot.querySelector('section').append(el);""",
        "sibling": component + """root.querySelector('div').animate([{height:'0px'}, {height:'960px'}],
                {delay:1850, duration:100, fill:'forwards'});""",
        "busy-root": component + "root.querySelector('section').setAttribute('aria-busy','true')",
        "appear": component + """css.textContent = '@keyframes show {to {visibility:visible}}' +
                'h1 {visibility:hidden; animation:show .1s 3s forwards}'; inner.append(css);""",
    })

    # Image resources have independent playback timelines outside the DOM.
    def artwork(mode):
        begin = "2.1s" if mode != "image-long" else "12s"
        node = (f'<animate attributeName="opacity" values="0;1" begin="{begin}" '
                'dur="0.15s" fill="freeze"/>')
        if mode == "image-repeat":
            node = node.replace('begin="2.1s"', 'begin="0s" repeatCount="indefinite"')
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="390" height="100">'
               '<rect width="390" height="100" fill="white" opacity="0">' + node + '</rect></svg>')
        if mode.endswith("-show"):
            svg = svg.replace('opacity="0"', 'opacity="1"').replace('0;1', '1;0')
        if mode == "image-static":
            svg = svg.replace(node, "")
        return svg.encode()

    # A single-play GIF. Frame 1 is transparent, frame 2 is white.
    image = bytes.fromhex(
        "47494638396101000100800000000000ffffff"
        "21f90401dc0000002c0000000001000100000202440100"
        "21f90400e80300002c00000000010001000002024c01003b")
    for name in ("svg-hide", "svg-show", "static", "repeat", "long", "css-hide",
                 "css-show", "data-hide", "data-show", "gif-hide", "gif-static", "gif-loop",
                 "input-hide", "input-show", "poster-hide", "poster-show", "gif-input"):
        mode = "image-" + name
        resource = "/image"
        if name.startswith(("data", "input", "poster")):
            resource = "data:image/svg+xml;base64," + base64.b64encode(artwork(mode)).decode()
        if name.startswith("gif"):
            data = image
            if name == "gif-static":
                data = data[:data.index(b'\x21\xf9', 20)] + b'\x3b'
            if name == "gif-loop":
                data = data[:19] + b'\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00' + data[19:]
            resource = "data:image/gif;base64," + base64.b64encode(data).decode()
        style = "position:fixed;inset:0;width:390px;height:100px;pointer-events:none"
        overlay = f'<img alt="" style="{style}" src="{resource}">'
        if name.startswith("input") or name == "gif-input":
            overlay = f'<input type="image" alt="" style="{style};padding:0;border:0" src="{resource}">'
        if name.startswith("poster"):
            overlay = f'<video poster="{resource}" style="{style};object-fit:fill"></video>'
        if name.startswith("css"):
            overlay = f'<div style="{style};background-image:url({resource})"></div>'
        scripts[mode] = f"""document.body.insertAdjacentHTML('beforeend', '{overlay}');"""

    # FileReader supplies application/octet-stream when Blob.type is empty.
    # GIF frames can play even when the declared media type is unrelated.
    second = image.index(b'\x21\xf9', 20)
    previews = {
        "cover": image,
        "reveal": image[:19] + bytes.fromhex("21f90409dc0000002c00000000010001000002024c0100")
                  + image[19:second] + b'\x3b',
        "still": image[:second] + b'\x3b',
        "loop": image[:19] + b'\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00' + image[19:],
    }

    def full_size_gif(effect):
        # An image document paints at intrinsic size, unlike a scaled img.
        # Repeat clear/pixel pairs to keep the GIF code width at three bits.
        width, height = 360, 64
        dims = width.to_bytes(2, "little") + height.to_bytes(2, "little")

        def frame(white):
            group = sum((4 + 8 * int(white)) << (6 * i) for i in range(4))
            pixels = group.to_bytes(3, "little") * (width * height // 4) + b"\x05"
            blocks = (pixels[pos:pos+255] for pos in range(0, len(pixels), 255))
            return (bytes([33, 249, 4, 9 if white else 1, 200, 0, 0, 0, 44, 0, 0, 0, 0])
                    + dims + b"\0\x02" + b"".join(bytes([len(s)]) + s for s in blocks) + b"\0")

        return (b"GIF89a" + dims + bytes.fromhex("800000000000ffffff")
                + frame(effect == "reveal") + frame(effect == "cover") + b";")

    def moved(markup, after=""):
        # Nodes moved from another window retain its prototype.
        return f"""
const frame = document.createElement("iframe");
frame.hidden = true;
frame.onload = () => {{
    const body = frame.contentDocument.body;
    body.innerHTML = '{markup}';
    const child = document.body.appendChild(body.firstElementChild);
    frame.remove();
    {after}
}};
frame.srcdoc = "<body></body>";
document.body.append(frame);"""

    # Removing the original frame can suppress ended callbacks. Check
    # finite playback and a continuous loop independently of their delivery.
    player = f'<video muted playsinline width="32" height="24" src="{video}"></video>'
    scripts["embedded-moved-player"] = moved(player, 'child.muted = true; child.play();')
    scripts["embedded-moved-loop"] = moved(player, 'child.loop = true; child.muted = true; child.play();')
    scripts["embedded-moved-svg"] = moved(
        '<svg width="32" height="24"><rect width="24" height="24">'
        '<animate attributeName="opacity" from="0" to="1" begin="1.7s" dur=".25s"/>'
        '</rect></svg>',
        'child.querySelector("animate").addEventListener("endEvent", () => el.hidden = true);')
    scripts["embedded-moved-img"] = moved(
        f'<img style="{style}" src="data:image/gif;base64,{base64.b64encode(image).decode()}">')

    for effect, data in previews.items():
        encoded = base64.b64encode(data).decode()
        for layer, action in (("dialog", "layer.showModal();"), ("popover", "layer.showPopover();"),
                              ("closed", ""),
                              ("dismissed", "layer.showModal(); requestAnimationFrame(() => layer.close());")):
            tag = "aside" if layer == "popover" else "dialog"
            scripts[f"layer-{layer}-{effect}"] = f"""
const css = document.createElement("style");
css.textContent = '{tag}::backdrop {{ {style}; background:transparent url("data:image/gif;base64,{encoded}") 0 0 / 100% 100% no-repeat }}';
document.head.append(css);
const layer = document.createElement("{tag}");
if ("{tag}" === "aside") layer.popover = "manual";
layer.textContent = "Panel";
document.body.append(layer);
{action}"""
            if layer in ("dialog", "popover"):
                close = "close" if layer == "dialog" else "hidePopover"
                network = scripts[f"layer-{layer}-{effect}"].replace(
                    f"data:image/gif;base64,{encoded}", "/preview")
                scripts[f"layer-header-{layer}-{effect}"] = network
                scripts[f"layer-header-dismiss-{layer}-{effect}"] = (
                    network + f"setTimeout(() => layer.{close}(), 620);")
                if effect == "loop":
                    inline = scripts[f"layer-{layer}-loop"]
                    for where, selector in (("host", tag), ("line", tag + "::first-line"),
                                            ("child", tag + " span")):
                        source = inline.replace(tag + "::backdrop", selector).replace(
                            'layer.textContent = "Panel";', 'layer.innerHTML = "<span>Panel</span>";')
                        dismissed = source + f"setTimeout(() => layer.{close}(), 620);"
                        scripts[f"layer-{where}-{layer}-loop"] = dismissed
                        if where != "line":
                            scripts[f"layer-header-{where}-{layer}-loop"] = dismissed.replace(
                                f"data:image/gif;base64,{encoded}", "/preview")
                    scripts[f"layer-header-shared-{layer}-loop"] = (
                        scripts[f"layer-header-dismiss-{layer}-loop"]
                        + 'document.body.style.backgroundImage = \'url("/preview")\';')
        if effect in ("cover", "reveal"):
            line = base64.b64encode(full_size_gif(effect)).decode()
            scripts["layer-cell-" + effect] = f"""
const css = document.createElement("style");
css.textContent = 'td::first-line {{background:transparent url("data:image/gif;base64,{line}") no-repeat}}';
document.head.append(css);
const table = document.createElement("table");
table.style.cssText = "position:fixed;left:0;top:0;width:316px;height:64px;border-spacing:0;pointer-events:none";
const cell = table.insertRow().insertCell();
cell.style.cssText = "padding:0;font:46px/64px monospace;color:transparent;white-space:nowrap";
cell.textContent = "XXXXXXXXXXX";
document.body.append(table);"""
            scripts["layer-edge-" + effect] = (scripts["layer-cell-" + effect] + """
document.body.style.margin = "0";
el.style.cssText = "margin:0;font:32px sans-serif;color:#181818;pointer-events:none";
el.textContent = "\\u0423\\u0440\\u043e\\u043a \\u043c\\u0443\\u0437\\u044b\\u043a\\u0438";
cell.style.removeProperty("padding");""")
        for tag, attr in (("object", "data"), ("embed", "src")):
            for kind, value in (("typed", f"data:image/gif;base64,{encoded}"),
                                ("plain", f"data:;base64,{encoded}"), ("header", "/preview")):
                mode = f"embedded-{kind}-{tag}-{effect}"
                overlay = f'<{tag} {attr}="{value}" type="image/gif" style="{style};object-fit:fill">'
                if tag == "object":
                    overlay += "</object>"
                scripts[mode] = f"""document.body.insertAdjacentHTML('beforeend', '{overlay}');"""
                if kind == "typed":
                    scripts[f"embedded-moved-{tag}-{effect}"] = moved(overlay)
                elif kind == "header":
                    markup = overlay.replace(' type="image/gif"', '')
                    scripts[f"embedded-header-document-{tag}-{effect}"] = (
                        f"""document.body.insertAdjacentHTML('beforeend', '{markup}');""")
        for source in ("file", "header", "plain"):
            mode = f"mime-{source}-{effect}"
            scripts[mode] = f"""const preview = new Image();
preview.style.cssText = "{style}";
document.body.append(preview);
"""
            if source == "file":
                scripts[mode] += f"""const reader = new FileReader();
reader.onload = () => preview.src = reader.result;
reader.readAsDataURL(new Blob([Uint8Array.from(atob("{encoded}"), c => c.charCodeAt(0))]));
"""
            elif source == "plain":
                scripts[mode] += f'preview.src = "data:;base64,{encoded}";'
            else:
                scripts[mode] += 'preview.src = "/preview";'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            state["visits"].append(self.path)
            mode = state["mode"]
            if self.path == "/preview":
                effect = mode.rsplit("-", 1)[1]
                data = full_size_gif(effect) if "-document-" in mode else previews[effect]
                self.send_response(200)
                self.send_header("Content-Type", "image/gif" if mode.startswith(("embedded-", "layer-")) else "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == "/image":
                data = artwork(mode)
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == "/elsewhere":
                self.send_error(404)
                return
            if self.path == "/late.js":
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript")
                self.end_headers()
                self.wfile.write(b"setTimeout(() => postMessage('done'), 1800)")
                return
            if self.path == "/detail" and mode == "slow-native":
                # A normal document commit within the navigation budget but
                # later than the actionability timeout of the click itself.
                threading.Event().wait(4.85)
            if self.path == "/detail" and mode == "link-redirect":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            if self.path in ("/pending", "/second"):
                if mode == "302":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                if mode in ("503", "link-503") or self.path == "/second":
                    threading.Event().wait(1.35)
                self.send_response(503 if mode in ("503", "link-503") else 200)
                self.send_header("Content-Length", "4")
                self.end_headers()
                if mode in ("hide", "ok", "move") or (mode.startswith("link-") and mode != "link-503"):
                    # Headers have arrived. The browser must still consume the body.
                    threading.Event().wait(1.35)
                state["completed"] += 1
                self.wfile.write(b"done")
                return
            mobile = state["case"] == "mobile"
            page = '<meta name="viewport" content="width=device-width"><link rel="icon" href="data:,">'
            if not mobile and self.path == "/":
                page += '<a data-testid="next" href="/detail">Open</a>'
                if mode.startswith("audio-"):
                    _, kind, outcome = mode.split("-")
                    page += """<script>document.querySelector("a").onclick = ev => {
                        ev.preventDefault();
                        history.pushState({}, "", "/detail");
                        document.body.innerHTML = '<h1 data-testid="detail">Lesson</h1>';
                        const el = document.querySelector("h1");
                        fetch("/pending");
                    """ + sounds[kind] + ("el.hidden = true;" if outcome == "show" else "") + """
                        window.sound = v;
                        v.onended = async () => {
                            const response = await fetch("/second");
                            await response.text();
                            el.hidden = !el.hidden;
                        };
                    };</script>"""
                if mode.startswith("link-"):
                    action = {
                        "link-spa": """history.pushState({}, "", a.href);
                            document.body.innerHTML = '<h1 data-testid="detail">Item</h1>';""",
                        "link-wrong": """history.pushState({}, "", "/elsewhere");
                            location.assign(a.href);""",
                        "link-stay": """document.body.innerHTML = '<h1 data-testid="detail">Item</h1>';""",
                        "link-timer": "setTimeout(() => location.assign(a.href), 850)",
                    }.get(mode, "location.assign(a.href)")
                    page += ("""<script>const a = document.querySelector("a");
                        a.onclick = async event => {
                            event.preventDefault();
                            const res = await fetch("/pending");
                            if (!res.ok) return;
                            await res.text();
                        """ + action + "};</script>")
            else:
                marker = "heading" if mobile else "detail"
                page += (f'<h1 data-testid="{marker}">Item</h1>'
                         '<script>const el = document.querySelector("h1");'
                         '(async () => {const response = await fetch("/pending");'
                         'await response.text(); if (!response.ok) el.hidden = true;'
                         + scripts.get(mode, "") + '})();</script>')
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        threading.Thread(target=site.serve_forever, daemon=True).start()
        try:
            yield "http://127.0.0.1:%s/" % site.server_port, state
        finally:
            site.shutdown()


class Completion(unittest.TestCase):
    def verify_screen(self, root, url, state, case, mode, rev=SHA):
        state.update(case=case, mode=mode, visits=[], completed=0)
        args = reply(url, case, "answer-" + str(plans.current(root)["progressRevision"]))
        verdict = command(root, case, args, revision=rev)
        row = pp.read(root)["visual"]["T1-1." + case]
        receipt = row["evidence"][0]
        self.assertEqual(json.loads((root / receipt["file"]).read_bytes())["revision"], rev)
        if verdict["status"] == "PASS":
            self.assertEqual(row["completedRequests"], verdict["requests"])
        self.assertEqual((row["status"], row["reason"]), (verdict["status"], verdict["reason"]))
        self.assertIn("/pending", state["visits"])
        self.assertNotIn("/elsewhere", state["visits"])
        print("completion", case, mode, verdict, state["visits"], flush=True)
        return verdict, Path(receipt["file"]).name

    def submit(self, root, name, rev=SHA):
        plans.send(root, plans.outcome(text="Visible after load", file=name), candidateRevision=rev,
                   tasks=[dict(id="T1-1", status="VERIFIED")], lastVerifiedCheckpoint="Visible after load")

    def test_late_result_and_phase(self):
        for case in ("mobile", "navigation"):
            with tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                for mode in ["503"] * 3 + ["hide"] * 2 + ["ok"]:
                    with self.subTest(case=case, mode=mode):
                        verdict, file = self.verify_screen(root, url, state, case, mode)
                        self.assertEqual(verdict["reason"], {"503": "NETWORK", "hide": "INTERFACE",
                                                             "ok": "OBSERVED"}[mode])
                        self.assertEqual(state["completed"], 1)
                        if mode == "ok":
                            self.submit(root, file)
                            self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                        else:
                            with self.assertRaisesRegex(ValueError, "browser"):
                                self.submit(root, file)
                            self.assertNotIn("P1-1", pp.read(root)["results"])
                            self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_svg_and_component_state(self):
        for case in ("mobile", "navigation"):
            for mode, want in (("restart", "FAIL"), ("reschedule", "PASS"),
                               ("svg-hide", "FAIL"), ("svg-show", "PASS"),
                               ("busy-default", "NOT_RUN"), ("override", "PASS")):
                with self.subTest(case=case, mode=mode), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                    root = Path(temp)
                    approved(root)
                    result, proof = self.verify_screen(root, url, state, case, mode)
                    self.assertEqual(result["status"], want)
                    if want == "PASS":
                        self.submit(root, proof)
                        self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                    else:
                        with self.assertRaisesRegex(ValueError, "browser"):
                            self.submit(root, proof)
                        self.assertNotIn("P1-1", pp.read(root)["results"])
                        self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_web_component_result(self):
        for case in ("mobile", "navigation"):
            with tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                modes = ["shadow", "ancestor", "declarative", "unbound", "detached", "busy-root"]
                if case == "mobile":
                    modes.append("sibling")
                for mode in modes + ["appear"]:
                    with self.subTest(case=case, mode=mode):
                        result, proof = self.verify_screen(root, url, state, case, mode)
                        if mode == "appear":
                            self.assertEqual(result["status"], "PASS")
                            self.submit(root, proof)
                            self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                        else:
                            self.assertEqual(result["status"], "NOT_RUN" if mode == "busy-root" else "FAIL")
                            with self.assertRaisesRegex(ValueError, "browser"):
                                self.submit(root, proof)
                            self.assertNotIn("P1-1", pp.read(root)["results"])
                            self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_deferred_effects_on_marker(self):
        for case in ("mobile", "navigation"):
            with tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                for mode in ("signal", "expiry", "nested", "worker", "shared", "reveal"):
                    with self.subTest(case=case, mode=mode):
                        result, proof = self.verify_screen(root, url, state, case, mode)
                        if mode == "reveal":
                            self.assertEqual(result["status"], "PASS")
                            self.submit(root, proof)
                            self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                        else:
                            self.assertEqual(result["status"], "NOT_RUN" if mode == "shared" else "FAIL")
                            with self.assertRaisesRegex(ValueError, "browser"):
                                self.submit(root, proof)
                            self.assertNotIn("P1-1", pp.read(root)["results"])
                            self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_latest_receipt_only(self):
        for case in ("mobile", "navigation"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                first, old = self.verify_screen(root, url, state, case, "ok")
                self.assertEqual(first["status"], "PASS")
                latest = "b" * 40
                result, new = self.verify_screen(root, url, state, case, "ok", latest)
                self.assertEqual(result["status"], "PASS")
                copy = root / "evidence" / "old-copy.json"
                copy.write_bytes((root / "evidence" / old).read_bytes())
                for obsolete in (old, copy.name):
                    with self.assertRaisesRegex(ValueError, "browser"):
                        self.submit(root, obsolete, latest)
                record = pp.read(root)
                row = record["visual"]["T1-1." + case]
                del row["completedRequests"]
                with self.assertRaisesRegex(ValueError, "browser"):
                    pp.require_visual(record, latest, "P1-1")
                self.assertNotIn("P1-1", pp.read(root)["results"])
                self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")
                self.submit(root, new, latest)
                self.assertEqual(pp.read(root)["results"]["P1-1"]["revision"], latest)

    def test_image_timeline(self):
        for case in ("mobile", "navigation"):
            modes = [("svg-hide", "FAIL"), ("svg-show", "PASS"), ("css-hide", "FAIL"),
                     ("data-hide", "FAIL"), ("gif-hide", "FAIL"), ("static", "PASS"),
                     ("input-hide", "FAIL"), ("input-show", "PASS"), ("gif-input", "FAIL"),
                     ("poster-hide", "FAIL"), ("poster-show", "PASS")]
            if case == "mobile":
                modes.extend([("data-show", "PASS"), ("css-show", "PASS"), ("gif-static", "PASS"),
                              ("gif-loop", "NOT_RUN"), ("repeat", "NOT_RUN"), ("long", "NOT_RUN")])
            self.check_images(case, "image-", modes)

    def test_image_mime(self):
        for case in ("mobile", "navigation"):
            sources = ("file", "header", "plain") if case == "mobile" else ("file", "header")
            modes = [(src + "-" + effect, expected) for src in sources
                     for effect, expected in (("cover", "FAIL"), ("reveal", "PASS"),
                                              ("still", "PASS"), ("loop", "NOT_RUN"))]
            self.check_images(case, "mime-", modes)

    def test_embedded_image(self):
        for case in ("mobile", "navigation"):
            modes = [(kind + "-" + tag + "-" + effect, want)
                     for tag in ("object", "embed") for kind in ("typed", "plain")
                     for effect, want in (("cover", "FAIL"), ("reveal", "PASS"))]
            if case == "mobile":
                modes.extend([(kind + "-" + tag + "-" + effect, want)
                              for tag in ("object", "embed")
                              for kind, effect, want in (("typed", "loop", "NOT_RUN"),
                                                         ("typed", "still", "PASS"),
                                                         ("header", "cover", "FAIL"))])
            self.check_images(case, "embedded-", modes)

    def test_adopted_and_document_images(self):
        for case in ("mobile", "navigation"):
            modes = [(kind + "-" + tag + "-" + effect, want)
                     for tag in ("object", "embed") for kind in ("moved", "header-document")
                     for effect, want in (("cover", "FAIL"), ("reveal", "PASS"))]
            modes.extend([("moved-player", "PASS"), ("moved-loop", "NOT_RUN"),
                          ("moved-svg", "FAIL"), ("moved-img", "FAIL")])
            self.check_images(case, "embedded-", modes)

    def test_backdrop_images(self):
        for case in ("mobile", "navigation"):
            modes = [(layer + "-" + effect, want) for layer in ("dialog", "popover")
                     for effect, want in (("cover", "FAIL"), ("reveal", "PASS"),
                                          ("still", "PASS"), ("loop", "NOT_RUN"))]
            modes.extend([("closed-loop", "PASS"), ("dismissed-loop", "PASS")])
            self.check_images(case, "layer-", modes)

    def test_edge_pixels(self):
        for case in ("mobile", "navigation"):
            self.check_images(case, "layer-", [("edge-cover", "FAIL"), ("edge-reveal", "PASS")])

    def test_inactive_layers(self):
        for case in ("mobile", "navigation"):
            modes = [(prefix + tag + "-loop", "PASS")
                     for tag in ("dialog", "popover")
                     for prefix in ("line-", "host-", "header-host-", "child-", "header-child-")]
            self.check_images(case, "layer-", modes)

    def test_active_image_sources(self):
        for case in ("mobile", "navigation"):
            modes = [("cell-cover", "FAIL"), ("cell-reveal", "PASS")]
            for tag in ("dialog", "popover"):
                modes.extend([("header-" + tag + "-loop", "NOT_RUN"),
                              ("header-dismiss-" + tag + "-loop", "PASS"),
                              ("header-shared-" + tag + "-loop", "NOT_RUN"),
                              ("header-" + tag + "-cover", "FAIL"),
                              ("header-" + tag + "-reveal", "PASS")])
            self.check_images(case, "layer-", modes)

    def check_images(self, case, prefix, modes):
        for name, want in modes:
            with self.subTest(case=case, name=name), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                verdict, proof = self.verify_screen(root, url, state, case, prefix + name)
                self.assertEqual(verdict["status"], want)
                if prefix == "image-":
                    served = not name.startswith(("data-", "gif-", "input-", "poster-"))
                    self.assertEqual(state["visits"].count("/image"), int(served))
                else:
                    self.assertEqual(state["visits"].count("/preview"), int(name.startswith("header-")))
                if want == "PASS":
                    self.submit(root, proof)
                    self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                else:
                    with self.assertRaisesRegex(ValueError, "browser"):
                        self.submit(root, proof)
                    self.assertNotIn("P1-1", pp.read(root)["results"])
                    self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_scheduled_audio(self):
        modes = [(kind, effect, want) for kind in ("clone", "sample", "import", "range", "fragment")
                 for effect, want in (("hide", "FAIL"), ("show", "PASS"))]
        modes.extend([("loop", "wait", "NOT_RUN"), ("idle", "stay", "PASS"),
                      ("stop", "hide", "FAIL"), ("oscillator", "show", "PASS"),
                      ("constant", "hide", "FAIL")])
        for kind, effect, want in modes:
            mode = f"audio-{kind}-{effect}"
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                verdict, proof = self.verify_screen(root, url, state, "navigation", mode)
                self.assertEqual(verdict["status"], want)
                self.assertEqual(state["visits"].count("/second"), int(effect in ("hide", "show")))
                self.assertEqual(state["completed"], 1 + int(effect in ("hide", "show")))
                if want == "PASS":
                    self.submit(root, proof)
                    self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                else:
                    with self.assertRaisesRegex(ValueError, "browser"):
                        self.submit(root, proof)
                    self.assertNotIn("P1-1", pp.read(root)["results"])
                    self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_media_result(self):
        for case in ("mobile", "navigation"):
            modes = [("media-hide", "FAIL"), ("media-show", "PASS"),
                     ("media-loop", "NOT_RUN"), ("media-idle", "PASS"),
                     ("media-shadow", "FAIL"), ("media-detached", "FAIL"),
                     ("media-frame", "FAIL"), ("media-request", "FAIL"),
                     ("media-parser", "FAIL")]
            # The link click supplies user activation for detached audio.
            if case == "navigation":
                modes.extend([("media-sound", "FAIL"), ("media-attribute-hide", "FAIL"),
                              ("media-attribute-show", "PASS")])
            for mode, want in modes:
                with self.subTest(case=case, mode=mode), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                    root = Path(temp)
                    approved(root)
                    result, proof = self.verify_screen(root, url, state, case, mode)
                    self.assertEqual(result["status"], want)
                    if mode == "media-request":
                        self.assertEqual(state["visits"].count("/second"), 1)
                        self.assertEqual(state["completed"], 2)
                    if want == "PASS":
                        self.submit(root, proof)
                        self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                    else:
                        with self.assertRaisesRegex(ValueError, "browser"):
                            self.submit(root, proof)
                        self.assertNotIn("P1-1", pp.read(root)["results"])
                        self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_delayed_link(self):
        for mode, reason in (("link-503", "NETWORK"), ("link-wrong", "NETWORK"),
                             ("link-redirect", "NETWORK"), ("link-stay", "TIMEOUT"),
                             ("link-hide", "INTERFACE"), ("link-assign", "OBSERVED"),
                             ("link-spa", "OBSERVED"), ("link-timer", "OBSERVED"),
                             ("slow-native", "OBSERVED")):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                verdict, proof = self.verify_screen(root, url, state, "navigation", mode)
                self.assertEqual(verdict["reason"], reason)
                if mode == "link-hide":
                    self.assertIn("/detail", state["visits"])
                    self.assertEqual(state["completed"], 2)
                if reason == "OBSERVED":
                    self.assertEqual(state["visits"].count("/detail"), int(mode != "link-spa"))
                    self.assertEqual(state["completed"], 1 if mode in ("link-spa", "slow-native") else 2)
                    self.submit(root, proof)
                    self.assertEqual(pp.read(root)["results"]["P1-1"]["status"], "VERIFIED")
                else:
                    with self.assertRaisesRegex(ValueError, "browser"):
                        self.submit(root, proof)
                    self.assertNotIn("P1-1", pp.read(root)["results"])
                    self.assertNotEqual(plans.current(root)["tasks"][0]["status"], "VERIFIED")

    def test_unstable_screen_and_destination(self):
        for case in ("mobile", "navigation"):
            with tempfile.TemporaryDirectory() as temp, dynamic_screen() as (url, state):
                root = Path(temp)
                approved(root)
                modes = ["timer", "frame", "task", "history", "redirect", "302", "chain", "offset"]
                modes += ["overflow", "move", "busy"] if case == "mobile" else ["oscillate"]
                for mode in modes + ["restore", "cancel"]:
                    with self.subTest(case=case, mode=mode):
                        result, _ = self.verify_screen(root, url, state, case, mode)
                        if mode in ("restore", "cancel"):
                            self.assertEqual(result["reason"], "OBSERVED")
                        else:
                            self.assertNotEqual(result["status"], "PASS")
                            with self.assertRaisesRegex(ValueError, "browser"):
                                pp.require_visual(pp.read(root), SHA)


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

    def test_form_waits_for_validation_and_rechecks_marker(self):
        events = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as temp, local_site(events) as (url, _, counts):
            root = Path(temp)
            approved(root)
            try:
                for mode, reason in (("late-error", "NETWORK"), ("disconnect", "NETWORK"),
                                     ("late-hidden", "INTERFACE"), ("late-ok", "OBSERVED"),
                                     ("pending", "TIMEOUT")):
                    counts["mode"] = mode
                    initial = counts["direct"]
                    result = command(root, "form", reply(url, "form", mode))
                    print("validation", mode, result, flush=True)
                    self.assertEqual(counts["direct"] - initial, 2)
                    self.assertEqual(result["requests"], 2)
                    self.assertEqual(result["reason"], reason)
                    self.assertEqual(result["status"] == "PASS", mode == "late-ok")
                    record = pp.read(root)
                    row = record["visual"]["T1-1.form"]
                    self.assertEqual(row["reason"], reason)
                    self.assertEqual(row["stage"], "ACTION")
                    if mode == "late-ok":
                        pp.require_visual(record, SHA)
                    else:
                        with self.assertRaisesRegex(ValueError, "browser"):
                            pp.require_visual(record, SHA)
                self.assertEqual(counts["post"], 0)
            finally:
                events[1].set()

    def test_field_value_at_marker_time(self):
        with tempfile.TemporaryDirectory() as temp, local_site() as (url, _, counts):
            root = Path(temp)
            approved(root)
            for mode, expected in (("clear-field", "FAIL"), ("restore-field", "PASS")):
                counts["mode"] = mode
                result = command(root, "form", reply(url, "form", mode))
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["requests"], 1)
            self.assertEqual(counts["post"], 0)

    def test_reopen_task_inside_active_phase(self):
        with tempfile.TemporaryDirectory() as temp, local_site() as (url, _, counts):
            root = Path(temp)
            approved(root)
            plan = pp.read(root)["plan"]
            plan["steps"][0]["phases"][0]["tasks"].append("T1-2")
            plan.update(version=2, changes="Две задачи в одной фазе")
            plans.propose(root, plan)
            plans.approve(root, "two-tasks")
            active = dict(op="result", target="P1-1", status="ACTIVE", actual="Проверка экрана")
            plans.send(root, active, tasks=[dict(id="T1-1", status="ACTIVE")])
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "first"))["status"], "PASS")
            original = pp.read(root)["visual"]["T1-1.mobile"]
            done = dict(id="T1-1", status="VERIFIED")
            plans.send(root, tasks=[done, dict(id="T1-2", status="ACTIVE")],
                       lastVerifiedCheckpoint="Старый успех", lastVerifiedCheckpointEn="Previous success")
            plans.send(root, active, tasks=[dict(id="T1-1", status="ACTIVE")])
            counts["mode"] = "covered"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "covered"))["status"], "FAIL")
            plans.sync.sync(root)
            state = plans.current(root)
            self.assertFalse(state.get("lastVerifiedCheckpoint"))
            self.assertFalse(state.get("lastVerifiedCheckpointEn"))
            self.assertIn({"browserObservation": original}, pp.read(root)["rechecks"])
            counts["mode"] = "ok"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "restored"))["status"], "PASS")
            plans.send(root, tasks=[done], lastVerifiedCheckpoint="Проверено повторно")
            self.assertEqual(plans.current(root)["lastVerifiedCheckpoint"], "Проверено повторно")

    def test_static_marker_and_reopened_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp, local_site() as (url, _, counts):
            root = Path(temp)
            approved(root)
            counts["mode"] = "noninteractive"
            result = command(root, "mobile", reply(url, "mobile", "read-heading"))
            self.assertEqual(result["status"], "PASS")
            file = pp.read(root)["visual"]["T1-1.mobile"]["evidence"][0]["file"]
            marker = "Заголовок подтверждён на первой сборке"
            task = dict(id="T1-1", status="VERIFIED")
            plans.send(root, plans.outcome(text=marker, file=Path(file).name), tasks=[task],
                       lastVerifiedCheckpoint=marker, lastVerifiedCheckpointEn="First build verified")
            self.assertEqual(plans.current(root)["lastVerifiedCheckpoint"], marker)
            revision = "b" * 40
            active = dict(op="result", target="P1-1", status="ACTIVE", actual="Повтор")
            plans.send(root, active, tasks=[dict(id="T1-1", status="ACTIVE")], candidateRevision=revision)
            counts["mode"] = "shield"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "occluded"), revision)["status"], "FAIL")
            plans.sync.sync(root)
            state = plans.current(root)
            self.assertFalse(state.get("lastVerifiedCheckpoint"))
            self.assertFalse(state.get("lastVerifiedCheckpointEn"))
            self.assertIn("Актуального подтверждения пока нет.", plans.sync.render_summary(state))
            self.assertTrue(any(r.get("actual") == marker for r in pp.read(root)["rechecks"]))
            counts["mode"] = "ok"
            self.assertEqual(command(root, "mobile", reply(url, "mobile", "recover"), revision)["status"], "PASS")
            new = pp.read(root)["visual"]["T1-1.mobile"]["evidence"][0]["file"]
            plans.send(root, plans.outcome(text="Проверено заново", file=Path(new).name), tasks=[task],
                       lastVerifiedCheckpoint="Проверено заново", candidateRevision=revision)
            self.assertEqual(plans.current(root)["lastVerifiedCheckpoint"], "Проверено заново")
            counts["mode"] = "noninteractive"
            for case in ("form", "navigation"):
                separate = root / case
                approved(separate)
                self.assertEqual(command(separate, case, reply(url, case, "control-" + case))["status"], "FAIL")
            self.assertEqual(counts["post"], 0)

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
