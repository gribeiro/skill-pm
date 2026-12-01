#!/usr/bin/env python3
"""Sprint 15 board QA (qa-s15-themes): the harness, theme data and in-page
probes shared by tests/qa/test_board_themes_s15.py, plus a small CLI that
runs the product's own theme sweep and this module's tests in a temp env.

What it adds to Sprint 14's harness (s14_board_lib.Harness: Sprint 13's
board seed plus the qa-panels plugin):

- its own free port (Sprint 14's 8937 may be in use by the tidy worker's
  run) and its own temp HOME (as well as PM_DB, PM_HOME, PM_SECRETS=file);
- a guard that refuses the real stores (~/.skillpm, ~/.servicepm, ~/.claude/pm) for
  every path it sets, and an atexit hook that closes Chrome (its process
  group) if the module dies before tearDown;
- ``self.chrome`` kept, so a second tab (Target.createTarget, the same
  browser and profile) can be driven over its own websocket (``Tab``);
- theme data from the theme files (``expected``), in-page setters that
  switch theme and mode without a reload (``set_look``), and the probes:
  overflow, every colour token's computed value, applied fonts, corners and
  shadows, status colours, the first paint with app.js held back.

Screenshots go to a temp dir unless QA_SHOTS_DIR is set (``shots_dir``).

CLI (it sets a temp HOME, PM_HOME, PM_DB and PM_SECRETS=file first, and
refuses the real stores):

    python3 scripts/qa/s15_board_lib.py audit OUT.json [theme_audit args]
        scripts/theme_audit.py (the theme-shots-qa sweep) once, findings
        to OUT.json, its output to stdout.
    python3 scripts/qa/s15_board_lib.py contrast
        scripts/contrast_check.py over every theme.
    python3 scripts/qa/s15_board_lib.py tests [--shots DIR] [unittest args]
        tests/qa/test_board_themes_s15.py (QA_SHOTS_DIR=DIR with --shots).
    python3 scripts/qa/s15_board_lib.py copy DIR [NAME-PREFIX ...]
        copy that run's PNGs into docs/qa/shots/sprint-15/themes/.
    Add --keep-home to audit / tests to keep the real HOME (no longer
    needed: bs.Chrome has --use-mock-keychain since fix-s15-test-infra).

Never touches the real DB, the live board on port 8765 or the Keychain.
"""

import atexit
import base64
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import board_pages_qa as qa  # noqa: E402
import s14_board_lib as s14  # noqa: E402

bs = qa.bs
P = qa.PROJECT
REAL = tuple(os.path.realpath(os.path.expanduser(p)) for p in ("~/.skillpm", "~/.servicepm", "~/.claude/pm"))
WIDTHS = {"390": (390, 844, 2, True), "1024": (1024, 768, 1, False), "1440": (1440, 900, 1, False)}
# (mode, the OS's colour scheme): the System / Light / Dark switch, each
# pinned mode on an OS that prefers the other one.
MODES = (("light", "dark"), ("dark", "light"), ("system", "light"), ("system", "dark"))


class QAError(Exception):
    pass


def refuse_real(*paths):
    """QAError when a path is (inside) the user's real store."""
    for p in paths:
        if not p:
            continue
        rp = os.path.realpath(os.path.expanduser(str(p)))
        for r in REAL:
            if rp == r or rp.startswith(r + os.sep):
                raise QAError("refusing to use the real store: %s" % p)


def shots_dir(default_name="pm-qa-s15-themes"):
    """QA_SHOTS_DIR, else a folder in the temp dir (never the repo)."""
    d = os.environ.get("QA_SHOTS_DIR")
    out = pathlib.Path(d) if d else pathlib.Path(tempfile.gettempdir()) / default_name / "shots"
    out.mkdir(parents=True, exist_ok=True)
    return out


def temp_env(base=None):
    """A temp HOME / PM_HOME / PM_DB / PM_SECRETS=file, checked."""
    base = pathlib.Path(base or tempfile.mkdtemp(prefix="pm-qa-s15-themes-"))
    env = {"HOME": str(base / "home"), "PM_HOME": str(base / "pmhome"),
           "PM_DB": str(base / "pmhome" / "pm.db"), "PM_SECRETS": "file"}
    refuse_real(*env.values())
    for k in ("HOME", "PM_HOME"):
        pathlib.Path(env[k]).mkdir(parents=True, exist_ok=True)
    # no Insights analyst at sprint close (insights-analyst-run, e670be5)
    env["PM_INSIGHTS_AUTO"] = "0"
    return env


# ---------------------------------------------------------------- theme data

def theme_ids():
    from pmtool import themes
    return [themes.DEFAULT_ID] + themes.theme_ids()


def listing():
    from pmtool import themes
    return themes.listing()


def expected(tid):
    """What a theme sets, over the default: {"colours": {mode: {token: hex}},
    "tokens": {token: value} (every token, the theme's over the default's),
    "own": the theme's own tokens, "fonts": [bundled families], "name"}."""
    from pmtool import themes
    base_toks = themes.default_tokens()
    base = themes.colours(base_toks)
    if tid == themes.DEFAULT_ID:
        own, faces, name = {}, [], themes.DEFAULT_MANIFEST["name"]
    else:
        css = themes.read(tid)
        own = themes.tokens(css, tid)
        faces = sorted({f for f, _ in themes.font_faces(css)})
        name = themes.manifest(css).get("name", tid)
    cols = themes.colours(own)
    return {"colours": {m: dict(base[m], **cols[m]) for m in ("light", "dark")},
            "tokens": dict(base_toks, **own), "own": own, "fonts": faces, "name": name}


def effective(mode, os_scheme):
    return os_scheme if mode == "system" else mode


def hex_rgb(h):
    return "rgb(%d, %d, %d)" % tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def rgb_hex(s):
    m = re.match(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", s or "")
    return "#%02x%02x%02x" % tuple(int(x) for x in m.groups()) if m else None


def families(stack):
    """A font-family list, normalised (quotes, blanks, case)."""
    return [f.strip().strip("'\"").lower() for f in (stack or "").split(",") if f.strip()]


# Status colour groups that must tell apart (docs/design/themes.md, and the
# QA's own: sprint health and danger). Each is (name, [(label, css value)]).
STATUS_GROUPS = (
    ("lanes (sprint bar)", (("in progress", "var(--status-progress)"), ("review", "var(--status-review)"),
                            ("blocked", "var(--status-blocked)"), ("done", "var(--status-done)"),
                            ("backlog fill", "var(--status-backlog)"))),
    ("lanes (swatch ring)", (("in progress", "var(--status-progress)"), ("review", "var(--status-review)"),
                             ("blocked", "var(--status-blocked)"), ("done", "var(--status-done)"),
                             ("backlog ring", "var(--border)"))),
    ("priorities", (("P0", "var(--p0)"), ("P1", "var(--p1)"), ("P2", "var(--p2)"))),
    ("sprint health", (("on track", "var(--accent)"), ("at risk", "var(--p1)"), ("off track", "var(--blocked)"))),
    # Danger against the states that are not alarming (only pairs with it).
    ("danger", (("danger", "var(--danger)"), ("running", "var(--live)"), ("stopped", "var(--warn)"),
                ("done", "var(--status-done)"), ("in progress", "var(--status-progress)"),
                ("review", "var(--status-review)"))),
)
PIVOT = ("danger",)   # groups compared against their first colour only


def _pairs(group, items):
    import itertools
    if group in PIVOT:
        return [(items[0], x) for x in items[1:]]
    return list(itertools.combinations(items, 2))


# ---------------------------------------------------------------- harness

class MockKeychainChrome(bs.Chrome):
    """board_shots' headless Chrome, which now has --use-mock-keychain and
    --password-store=basic itself (fix-s15-test-infra): with a temp HOME a
    plain macOS Chrome hangs on its first navigation waiting on a login
    keychain; this one never asks the Keychain. Kept as a name for the
    callers here."""


class Harness(s14.Harness):
    """s14_board_lib.Harness (seed_s14: demo, fleet, dups, plugins hello
    and qa-panels) on a free port, with a temp HOME and the real-store
    guard; Chrome is closed at exit even if tearDown never runs."""

    def __init__(self, out=None, **kw):
        super().__init__(out=out or shots_dir(), port=qa.free_port(), **kw)
        self.chrome = None
        self._closed = False

    def _start(self):
        saved = os.environ.get("HOME")
        home = tempfile.mkdtemp(prefix="pm-qa-s15-home-")
        refuse_real(home)
        os.environ["HOME"] = home

        def restore():
            if saved is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = saved
        self.stack.callback(restore)
        atexit.register(self.close)
        super()._start()
        refuse_real(self.db_file, self.home, os.environ.get("PM_DB"), os.environ.get("PM_HOME"))

    def _open_chrome(self, profile):
        profile = pathlib.Path(profile)
        profile.mkdir(parents=True)
        chrome = MockKeychainChrome(self.chrome_bin, profile)
        self.stack.callback(chrome.close)
        qa.proc_guard.watch(chrome.proc.pid)   # ends with us, even on SIGKILL
        self.chrome = chrome
        chrome.wait_port()
        ws = bs.WebSocket(chrome.page_ws_url(), timeout=60)
        self.stack.callback(ws.close)
        self.cdp = qa.Session(ws)
        for d in ("Page", "Runtime", "Log", "DOM", "Accessibility"):
            self.cdp.call(d + ".enable")
        self.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)

    def close(self):
        if not self._closed:
            self._closed = True
            try:
                self.stack.close()
            finally:
                if self.chrome is not None:
                    self.chrome.close()

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------ sizes and looks

    def size(self, width, theme="light"):
        w, hgt, scale, touch = WIDTHS[str(width)]
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=hgt,
                      deviceScaleFactor=scale, mobile=touch)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)
        self.os_scheme(theme)
        self.width, self.theme, self.mobile, self.touch = None, theme, touch, touch

    def os_scheme(self, scheme):
        self.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])

    def open(self, width="1440", theme="light", path="/", project=P):
        self.size(width, theme)
        self.goto(path, project=project)
        if path == "/":
            self.wait("!!document.querySelector('#board .card')", what="cards")
        time.sleep(0.4)

    def set_look(self, tid, mode, os_scheme):
        """Theme ``tid`` and mode on this page, nothing saved, no reload."""
        self.os_scheme(os_scheme)
        self.js(SET_LOOK_JS % (json.dumps(tid), json.dumps(mode)))
        self.settle()

    def settle(self, timeout=6):
        """Fonts loaded and the colour / shadow transitions a switch starts
        finished (measured mid-transition, a card's shadow or a button's
        fill is a mix of the old and the new theme)."""
        try:
            self.wait("document.fonts.status === 'loaded'", timeout=timeout, what="fonts")
        except qa.QAError:
            self.notes.append(("fonts never settled", self.js("location.href")))
        time.sleep(0.05)
        try:
            self.wait("document.getAnimations().every(a => a.playState !== 'running' ||"
                      " (a.effect && a.effect.getComputedTiming().iterations === Infinity))", timeout=3,
                      what="transitions")
        except qa.QAError:
            self.notes.append(("transitions still running", self.js("location.href")))

    def saved_pick(self, tid, mode="system"):
        """Save a theme and a mode as a user's pick would (theme.js), and wait
        until the shared pref has the theme."""
        self.js("window.pmTheme.chooseName(%s), 1" % json.dumps(tid))
        self.js("(() => { const b = document.querySelector('header.top [data-theme-choice=%s]') ||"
                " document.querySelector('[data-theme-choice=%s]'); b.click(); return 1; })()" % (mode, mode))
        self.wait_pref("board.theme-name", tid)

    def pref(self, key):
        st, body = self.api("GET", "/api/prefs")
        return ((body or {}).get("prefs") or {}).get(key) if st == 200 else None

    def wait_pref(self, key, value, timeout=8):
        end = time.monotonic() + timeout
        got = None
        while time.monotonic() < end:
            got = self.pref(key)
            if got == value:
                return got
            time.sleep(0.1)
        raise qa.QAError("pref %s is %r, not %r" % (key, got, value))

    def reset_look(self):
        """The default theme and System mode, saved; nothing previewed."""
        self.js("(() => { try { import('/theme-preview.js').then(m => m.endPreview()); } catch (e) {} return 1; })()")
        self.saved_pick("default", "system")

    # ------------------------------------------------ probes

    def measure(self):
        return self.js(MEASURE_JS)

    def first_paint(self, url, timeout=15):
        """Navigate to ``url`` with app.js held back (the board's modules after
        the first paint, as on a loaded machine); what the first paint had."""
        cdp = self.cdp
        if not getattr(self, "_paint_script", None):
            self._paint_script = cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PAINT_JS)["identifier"]
        cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/app.js*", "requestStage": "Request"}])
        paused = None
        try:
            cdp.next_id += 1
            cdp.ws.send_text(json.dumps({"id": cdp.next_id, "method": "Page.navigate", "params": {"url": url}}))
            end = time.monotonic() + timeout
            while paused is None and time.monotonic() < end:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == "Fetch.requestPaused":
                    paused = msg["params"]
                elif msg.get("method"):
                    cdp._event(msg)
            if paused is None:
                raise qa.QAError("app.js was never requested")
            painted = self.wait("window.__qaPaint", 8, what="first paint")
            held = self.js("!document.getElementById('board') || !document.getElementById('board').children.length")
        finally:
            if paused:
                cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
            cdp.call("Fetch.disable")
        self.wait("document.getElementById('board') && document.getElementById('board').children.length > 0",
                  15, what="board after app.js")
        painted["held"] = held
        return painted

    def shot_top(self, name, height=760, max_w=1024):
        """The top of the window, scaled to at most ``max_w`` px (small PNGs)."""
        r = self.js("[innerWidth, innerHeight, scrollX, scrollY, devicePixelRatio]")
        w, vh, sx, sy, dpr = r
        scale = min(1.0, float(max_w) / w) / (dpr or 1)
        clip = {"x": sx, "y": sy, "width": w, "height": min(vh, height), "scale": scale}
        data = self.cdp.call("Page.captureScreenshot", format="png", fromSurface=True, clip=clip)["data"]
        dest = self.out / ("%s.png" % name)
        dest.write_bytes(base64.b64decode(data))
        return dest

    def shot_el(self, name, sel, pad=8, max_w=1024):
        r = self.js("(() => { const n = document.querySelector(%s); if (!n) return null;"
                    " n.scrollIntoView({block: 'nearest'}); const r = n.getBoundingClientRect();"
                    " return [r.left, r.top, r.width, r.height, innerWidth, innerHeight, scrollX, scrollY,"
                    " devicePixelRatio]; })()" % json.dumps(sel))
        if not r or r[2] <= 0:
            return self.shot_top(name)
        x, y = max(0, r[0] - pad), max(0, r[1] - pad)
        w = min(r[4], r[0] + r[2] + pad) - x
        hh = min(r[5], r[1] + r[3] + pad) - y
        scale = min(1.0, float(max_w) / w) / (r[8] or 1)
        clip = {"x": x + r[6], "y": y + r[7], "width": w, "height": hh, "scale": scale}
        data = self.cdp.call("Page.captureScreenshot", format="png", fromSurface=True, clip=clip)["data"]
        dest = self.out / ("%s.png" % name)
        dest.write_bytes(base64.b64decode(data))
        return dest

    def ax(self, sel):
        """[(role, name, checked, focused)] of ``sel``'s AX node and its
        descendants' radios (for a radiogroup), from Chrome's AX tree."""
        nid = self.cdp.call("DOM.getDocument", depth=0)["root"]["nodeId"]
        n = self.cdp.call("DOM.querySelector", nodeId=nid, selector=sel)["nodeId"]
        if not n:
            return None
        nodes = self.cdp.call("Accessibility.getPartialAXTree", nodeId=n, fetchRelatives=False).get("nodes", [])
        if not nodes:
            return None
        root = nodes[0]
        full = self.cdp.call("Accessibility.getFullAXTree").get("nodes", [])
        by_id = {x["nodeId"]: x for x in full}

        def row(x):
            props = {p["name"]: p.get("value", {}).get("value") for p in x.get("properties", [])}
            return {"role": (x.get("role") or {}).get("value"), "name": (x.get("name") or {}).get("value"),
                    "checked": props.get("checked"), "focused": bool(props.get("focused")),
                    "pressed": props.get("pressed"), "ignored": x.get("ignored", False)}
        out = {"self": row(root), "radios": [], "buttons": []}
        me = by_id.get(root["nodeId"], root)
        stack = list(me.get("childIds", []))
        while stack:
            x = by_id.get(stack.pop(0))
            if not x:
                continue
            r = row(x)
            if r["role"] == "radio":
                out["radios"].append(r)
            elif r["role"] in ("button", "togglebutton"):
                out["buttons"].append(r)
            stack.extend(x.get("childIds", []))
        return out


NAV_KEYS = {"Home": 36, "End": 35, "ArrowLeft": 37, "ArrowRight": 39}


def press(h, key):
    """A real key press (CDP) of a key board_pages_qa.KEYS lacks."""
    vk = NAV_KEYS[key]
    base = {"key": key, "code": key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
    h.cdp.call("Input.dispatchKeyEvent", type="rawKeyDown", **base)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)
    time.sleep(0.12)


class Tab:
    """A second tab of the harness's browser (same profile: localStorage
    and its storage events are shared), with its own CDP session."""

    def __init__(self, h, url):
        self.h = h
        try:
            self.target = h.cdp.call("Target.createTarget", url="about:blank")["targetId"]
        except bs.ShotError:
            import http.client
            c = http.client.HTTPConnection("127.0.0.1", h.chrome.port, timeout=10)
            try:
                c.request("PUT", "/json/new?about:blank")
                self.target = json.loads(c.getresponse().read())["id"]
            finally:
                c.close()
        ws = bs.WebSocket("ws://127.0.0.1:%d/devtools/page/%s" % (h.chrome.port, self.target), timeout=60)
        self.ws = ws
        self.cdp = qa.Session(ws)
        for d in ("Page", "Runtime"):
            self.cdp.call(d + ".enable")
        self.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)
        self.cdp.call("Page.navigate", url=url)
        bs.wait_rendered(self.cdp, timeout=20)

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=10):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            last = self.js(expr)
            if last:
                return last
            time.sleep(0.1)
        return last

    def close(self):
        try:
            self.ws.close()
        finally:
            try:
                self.h.cdp.call("Target.closeTarget", targetId=self.target)
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------- page JS

SET_LOOK_JS = r"""((tid, mode) => {
  const r = document.documentElement;
  if (tid === 'default') r.removeAttribute('data-theme-name'); else r.setAttribute('data-theme-name', tid);
  if (mode === 'system') r.removeAttribute('data-theme'); else r.setAttribute('data-theme', mode);
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.setAttribute('content', mode === 'system' ? 'light dark' : mode);
  void r.offsetWidth;
  return 1;
})(%s, %s)"""

# The first paint's theme, mode and page colour (as tests/test_themes.py).
PAINT_JS = ("window.__qaPaint = null; new PerformanceObserver(() => { if (window.__qaPaint === null)"
            " window.__qaPaint = { name: document.documentElement.getAttribute('data-theme-name'),"
            " mode: document.documentElement.getAttribute('data-theme'),"
            " scheme: getComputedStyle(document.documentElement).colorScheme,"
            " body: document.body ? getComputedStyle(document.body).backgroundColor : null }; })"
            ".observe({ type: 'paint', buffered: true });")

# Overflow, every colour token's computed value (a probe element), what
# fonts, corners and shadows the real elements get, and probes of the
# theme file's literal values to compare them with.
MEASURE_JS = r"""(() => {
  const root = document.documentElement, cs = getComputedStyle(root);
  const vw = root.clientWidth;
  const probe = document.createElement('div');
  probe.style.cssText = 'position:absolute;left:-9999px;top:0;width:10px;height:10px';
  document.body.append(probe);
  const colour = v => { probe.style.color = ''; probe.style.color = v; return getComputedStyle(probe).color; };
  const TOK = %s;
  const tokens = {};
  TOK.forEach(t => { tokens[t] = colour('var(--' + t + ')'); });
  const LIT = %s;
  const lit = {};
  Object.keys(LIT).forEach(k => { const [prop, v] = LIT[k]; probe.style[prop] = ''; probe.style[prop] = v;
    lit[k] = getComputedStyle(probe)[prop]; probe.style[prop] = ''; });
  const GROUPS = %s;
  const status = GROUPS.map(([g, items]) => [g, items.map(([l, v]) => [l, colour(v)])]);
  probe.remove();
  const first = sel => [...document.querySelectorAll(sel)].find(n => n.getClientRects().length) || null;
  const st = (sel, prop) => { const n = first(sel); return n ? getComputedStyle(n)[prop] : null; };
  // Shown things past the right edge that no scroller of theirs clips.
  const clipped = el => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p); if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return true; } return false; };
  const off = [...document.querySelectorAll('header.top *, main *')].filter(n => {
    if (!n.getClientRects().length || n.closest('svg') || getComputedStyle(n).visibility === 'hidden') return false;
    const r = n.getBoundingClientRect();
    return r.width > 0 && (r.right > vw + 1 || r.left < -1) && !clipped(n); }).slice(0, 6)
    .map(n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (n.className && typeof n.className === 'string' ? '.' + n.className.split(' ')[0] : '') + ' ' + Math.round(n.getBoundingClientRect().right));
  return {
    name: root.getAttribute('data-theme-name') || 'default', mode: root.getAttribute('data-theme') || 'system',
    scheme: cs.colorScheme, vw: vw, scrollW: root.scrollWidth, bodyW: document.body.scrollWidth, off: off,
    bodyBg: getComputedStyle(document.body).backgroundColor, bodyFg: getComputedStyle(document.body).color,
    tokens: tokens, lit: lit, status: status,
    applied: {
      body: getComputedStyle(document.body).fontFamily,
      h1: st('header.top h1', 'fontFamily'), cardTitle: st('#board .card h3', 'fontFamily'),
      laneTitle: st('#board .lane h2', 'fontFamily'), mono: st('#board .card .meta', 'fontFamily'),
      cardRadius: st('#board .card', 'borderTopRightRadius'), cardShadow: st('#board .card', 'boxShadow'),
      stripRadius: st('#sprint-strip', 'borderTopRightRadius'), stripShadow: st('#sprint-strip', 'boxShadow'),
      settingsRadius: st('.tg-card', 'borderTopRightRadius')
    },
    props: Object.fromEntries(['font-body', 'font-heading', 'font-mono', 'radius-md', 'radius-lg', 'shadow-1']
      .map(k => [k, cs.getPropertyValue('--' + k).trim()])),
    fonts: [...document.fonts].map(f => [f.family.replace(/["']/g, ''), f.status])
  };
})()"""


def measure_js(exp, mode_hex=None):
    """MEASURE_JS for a theme's expected values: the colour tokens, and
    probes of its literal font-body / font-heading / radius / shadow."""
    from pmtool import themes
    t = exp["tokens"]
    lit = {}
    for key, prop, tok in (("font-body", "fontFamily", "font-body"), ("font-heading", "fontFamily", "font-heading"),
                           ("font-mono", "fontFamily", "font-mono"), ("radius-md", "borderTopRightRadius", "radius-md"),
                           ("radius-lg", "borderTopRightRadius", "radius-lg"), ("shadow-1", "boxShadow", "shadow-1"),
                           ("shadow-panel", "boxShadow", "shadow-panel")):
        v = t.get(tok)
        if v and "var(" not in v:
            lit[key] = [prop, v]
    return MEASURE_JS % (json.dumps(list(themes.REQUIRED)), json.dumps(lit), json.dumps(STATUS_GROUPS))


def look_problems(exp, m, eff):
    """What MEASURE_JS shows that the theme file does not say, in mode ``eff``."""
    probs = []
    cols = exp["colours"][eff]
    bad = {k: (m["tokens"].get(k), hex_rgb(v)) for k, v in cols.items()
           if k in m["tokens"] and m["tokens"][k] != hex_rgb(v)}
    if bad:
        probs.append("colour tokens differ from the file (%s): %r" % (eff, dict(list(bad.items())[:6])))
    if m["bodyBg"] != hex_rgb(cols["bg"]):
        probs.append("page background %s, the file's --bg is %s" % (m["bodyBg"], cols["bg"]))
    lit, ap = m["lit"], m["applied"]
    if families(ap["body"]) != families(lit.get("font-body")):
        probs.append("body font %r, the file says %r" % (ap["body"], lit.get("font-body")))
    head = lit.get("font-heading") or lit.get("font-body")
    for k in ("h1", "cardTitle", "laneTitle"):
        if ap[k] is not None and families(ap[k]) != families(head):
            probs.append("%s font %r, the file's heading font is %r" % (k, ap[k], head))
    # Design pass 2 (c771e58, docs/design/direction.md: "figures in the body
    # font, flat panels"): the card's meta row is --font-figures (the body
    # font), not the mono font; the sprint strip is a panel, --shadow-panel
    # (none unless the theme sets one), not --shadow-1 (qa-s18-tidy).
    if ap["mono"] is not None and families(ap["mono"]) != families(lit.get("font-body")):
        probs.append("card meta font %r, the file's body font is %r" % (ap["mono"], lit.get("font-body")))
    if ap["cardRadius"] is not None and ap["cardRadius"] != lit.get("radius-md"):
        probs.append("card corner %s, the file's --radius-md is %s" % (ap["cardRadius"], lit.get("radius-md")))
    if ap["stripRadius"] is not None and ap["stripRadius"] != lit.get("radius-lg"):
        probs.append("sprint strip corner %s, the file's --radius-lg is %s" % (ap["stripRadius"], lit.get("radius-lg")))
    if ap["cardShadow"] is not None and ap["cardShadow"] != lit.get("shadow-1"):
        probs.append("cardShadow %s, the file's --shadow-1 is %s" % (ap["cardShadow"], lit.get("shadow-1")))
    if ap["stripShadow"] is not None and ap["stripShadow"] != lit.get("shadow-panel", "none"):
        probs.append("stripShadow %s, the file's --shadow-panel is %s" % (ap["stripShadow"],
                                                                       lit.get("shadow-panel", "none")))
    for fam in exp["fonts"]:
        st = [s for f, s in m["fonts"] if f == fam]
        if "loaded" not in st:
            probs.append("bundled font %r not loaded (%r)" % (fam, st))
    return probs


ALIASES = {"status-progress": "focus", "status-review": "you", "status-blocked": "blocked",
           "status-done": "accent", "status-backlog": "line", "danger": "error"}


def static_status_pairs(tid, min_de):
    """status_pairs from the theme file's tokens (no browser): [(mode,
    group, a, b, deltaE)] under ``min_de``."""
    import contrast_check as cc
    exp = expected(tid)
    out = []
    for mode in ("light", "dark"):
        cols = exp["colours"][mode]
        for group, items in STATUS_GROUPS:
            hexes = []
            for label, v in items:
                tok = re.match(r"var\(--([\w-]+)\)", v).group(1)
                hexes.append((label, cols[ALIASES.get(tok, tok)]))
            for (la, ha), (lb, hb) in _pairs(group, hexes):
                d = cc.delta_e(ha, hb)
                if d < min_de:
                    out.append((mode, group, la, lb, round(d, 1)))
    return out


def status_pairs(m, min_de):
    """[(group, a, b, deltaE)] under ``min_de`` among MEASURE_JS's status colours."""
    import contrast_check as cc
    out = []
    for group, items in m["status"]:
        for (la, ca), (lb, cb) in _pairs(group, items):
            ha, hb = rgb_hex(ca), rgb_hex(cb)
            if not ha or not hb:
                out.append((group, la, lb, None))
                continue
            d = cc.delta_e(ha, hb)
            if d < min_de:
                out.append((group, la, lb, round(d, 1)))
    return out


# ---------------------------------------------------------------- docs wording

# "Mode" is light / dark / System; "theme" is the named look
# (README_AGENTS.md, Words). Phrases that call the mode a theme.
MODE_AS_THEME = re.compile(r"(?i)\b(?:dark|light|system)(?:\s*/\s*(?:light|dark|system))*\s+theme\b"
                           r"|\btheme\s+(?:switch|toggle)\b|\b(?:dark|light)-theme\b")


def wording_hits(paths):
    """[(file, line no, text)] where a doc calls the mode a theme; the
    README_AGENTS.md sentence that quotes the rule ("never 'dark theme'")
    is allowed."""
    out = []
    for p in paths:
        path = ROOT / p
        if not path.is_file():
            continue
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in MODE_AS_THEME.finditer(line):
                ctx = line[max(0, m.start() - 8):m.end() + 2]
                if re.search(r"never\s+\"", ctx) or "never \"dark theme\"" in line:
                    continue
                out.append((p, i, line.strip()[:160]))
    return out


# ---------------------------------------------------------------- CLI

def _run(cmd, env):
    print("$ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode


DOC_SHOTS = ROOT / "docs" / "qa" / "shots" / "sprint-15" / "themes"


def copy_shots(src, names=None):
    """Copy the PNGs of a ``tests --shots SRC`` run (all, or those whose name
    starts with one of ``names``) into docs/qa/shots/sprint-15/themes/."""
    import shutil
    DOC_SHOTS.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(pathlib.Path(src).glob("*.png")):
        if names and not any(p.name.startswith(n) for n in names):
            continue
        shutil.copyfile(str(p), str(DOC_SHOTS / p.name))
        out.append(p.name)
    return out


def main(argv):
    if argv[:1] == ["copy"] and len(argv) >= 2:
        for n in copy_shots(argv[1], argv[2:]):
            print(n)
        return 0
    if not argv or argv[0] not in ("audit", "contrast", "tests"):
        print(__doc__)
        return 2
    base = pathlib.Path(tempfile.mkdtemp(prefix="pm-qa-s15-themes-"))
    env = dict(os.environ, **temp_env(base))
    for k in ("CLAUDECODE", "PM_AGENT"):
        env.pop(k, None)
    cmd, rest = argv[0], argv[1:]
    if "--keep-home" in rest:
        # Headless Chrome on macOS hangs on its first navigation with a
        # fresh HOME (it waits on a login keychain there); the pm stores
        # (PM_HOME, PM_DB, PM_SECRETS=file) stay in the temp dir.
        rest = [a for a in rest if a != "--keep-home"]
        env["HOME"] = os.environ.get("HOME", env["HOME"])
    print("temp env:", base, "HOME:", env["HOME"], flush=True)
    if cmd == "audit":
        if not rest:
            print("audit OUT.json [theme_audit args]")
            return 2
        out = pathlib.Path(rest[0]).expanduser().resolve()
        refuse_real(out)
        return _run([sys.executable, str(ROOT / "scripts" / "theme_audit.py"), "--json", str(out)] + rest[1:], env)
    if cmd == "contrast":
        return _run([sys.executable, str(ROOT / "scripts" / "contrast_check.py")] + rest, env)
    if rest[:1] == ["--shots"]:
        shots = pathlib.Path(rest[1]).expanduser().resolve()
        refuse_real(shots)
        env["QA_SHOTS_DIR"] = str(shots)
        rest = rest[2:]
    return _run([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests" / "qa"), "-t", str(ROOT),
                 "-p", "test_board_themes_s15.py"] + (rest or ["-v"]), env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
