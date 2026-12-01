#!/usr/bin/env python3
"""QA harness for Sprints 9 and 10: board pages, plugins UI, accessibility;
Sprint 10 adds Settings > Board / the QA switch, board prefs shared by two
browsers (:class:`Browser`, a second Chrome profile), localStorage spying,
and plain-text / mixed worker logs (:func:`seed_s10`). Sprint 11 adds
:func:`seed_s11` (QA bugs and their parents, a milestone, a merge in the
closed sprint), ``Harness(fake_assistant=True)`` (the request assistant is
tests/fake_assistant.py; otherwise a missing binary, never the real
claude), ``Harness.view_size`` (any width, mouse or touch) and
:func:`button_rows` (the order of every Settings button row).

Usage:
    python3 scripts/qa/board_pages_qa.py --out DIR [--no-matrix] [--s11]

It seeds a throwaway PM_DB (and PM_HOME, secrets file, git repo, plugin
dir, transcript files, all in one temp dir) with realistic data, serves it
with ``pmtool.server.BoardServer`` on a free port (with plugins mounted, like
``pm serve``), and drives headless Chrome over the DevTools protocol, reusing
the client in ``scripts/board_shots.py``.

``--out`` gets every screenshot (page x width x theme, plus feature states)
and ``results.json`` with the facts each probe collected. The unittest
suite ``tests/qa/test_board_pages.py`` uses the same :class:`Harness` and
probes and asserts on them.

Never touches the real DB (~/.skillpm/pm.db, or the older
~/.servicepm/pm.db and ~/.claude/pm/pm.db), the Keychain or the live
board on port 8765: PM_DB, PM_HOME and PM_SECRETS=file point into the temp
dir for the whole run. Standard library only. Exits 2 when Chrome is
missing.
"""

import argparse
import base64
import contextlib
import json
import os
import pathlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import http.client

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
for p in (str(ROOT), str(ROOT / "scripts"), str(ROOT / "scripts" / "qa")):
    if p not in sys.path:
        sys.path.insert(0, p)

import board_shots as bs  # noqa: E402
import proc_guard  # noqa: E402  (helpers end with this process, even on SIGKILL)

# The Insights page asks whether this pm has the reaction routes with a GET
# that answers 405 when they exist (404 on an older pm), by design:
# pmtool/static/insights-react.js probe() (insights-reactions 1422d61,
# insights-page-2 b4f89bf). Chrome logs that as a failed resource load; it
# is not a page error, so it is not recorded in Harness.errors (qa-s18-tidy).
CAPS_PROBE = re.compile(r"status of 40[45]\b.*/api/insights/[^/\s]+/0/react\b")

PROJECT = "demo"
SPRINT = "Board polish"
# (name, width, height, device scale factor, mobile)
WIDTHS = (("390", 390, 844, 2, True),
          ("1024", 1024, 768, 1, False),
          ("1440", 1440, 900, 1, False))
THEMES = ("light", "dark")
PAGES = (("board", "/"), ("settings", "/settings"),
         ("models", "/settings/models"), ("plugins", "/settings/plugins"),
         ("triage", "/triage"), ("squads", "/squads"),
         ("squad-web", "/squad/web"))

# A model key and other secret-looking strings planted in the transcript.
MODEL_KEY = "sk-qa-model-key-1234567890abcdWXYZ"
SECRETS = {
    "openai": "sk-proj-AbCdEfGhIjKlMnOpQrStUvWx123456",
    "github": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4",
    "bearer": "Bearer eyJhbGciOiJIUzI1NiJ9.qa-token-value",
    "env": "DATABASE_PASSWORD=hunter2-very-secret",
}


class QAError(Exception):
    pass


# ---------------------------------------------------------------- CDP

class Session(bs.CDP):
    """board_shots' CDP client that also keeps page errors and console
    errors instead of dropping events."""

    TIMEOUT = 45.0

    def __init__(self, ws):
        super().__init__(ws)
        self.errors = []
        self.dialogs = []
        self.requests = []   # (method, url), once Network.enable was called
        self.responses = []  # (status, url)

    def call(self, method, **params):
        self.next_id += 1
        mid = self.next_id
        self.ws.send_text(json.dumps({"id": mid, "method": method,
                                      "params": params}))
        end = time.monotonic() + self.TIMEOUT
        while True:
            if time.monotonic() > end:
                raise bs.ShotError("%s: no reply in %ds" % (method, self.TIMEOUT))
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") != mid:
                self._event(msg)
                continue
            if "error" in msg:
                raise bs.ShotError("%s: %s" % (method, msg["error"]))
            return msg.get("result", {})

    def _event(self, msg):
        m, p = msg.get("method"), msg.get("params", {})
        if m == "Page.javascriptDialogOpening":
            # A native alert/confirm/beforeunload blocks input until it is
            # answered: record it and dismiss it (reply ignored).
            self.dialogs.append((p.get("type"), p.get("message", "")[:200]))
            self.errors.append(("dialog", "%s: %s" % (p.get("type"),
                                                      p.get("message", "")[:200])))
            self.next_id += 1
            self.ws.send_text(json.dumps({
                "id": self.next_id, "method": "Page.handleJavaScriptDialog",
                "params": {"accept": p.get("type") == "beforeunload"}}))
        elif m == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            exc = d.get("exception", {}).get("description") or d.get("text")
            self.errors.append(("exception", str(exc)[:300]))
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            args = " ".join(str(a.get("value", a.get("description", "")))
                            for a in p.get("args", []))
            self.errors.append(("console", args[:300]))
        elif m == "Network.requestWillBeSent":
            r = p.get("request", {})
            self.requests.append((r.get("method"), r.get("url", "")))
        elif m == "Network.responseReceived":
            r = p.get("response", {})
            self.responses.append((r.get("status"), r.get("url", "")))
        elif m == "Log.entryAdded":
            e = p.get("entry", {})
            line = "%s %s" % (e.get("text"), e.get("url", ""))
            if e.get("level") == "error" and not CAPS_PROBE.search(line):
                self.errors.append(("log", line))


KEYS = {"Tab": ("Tab", 9), "Escape": ("Escape", 27), "Enter": ("Enter", 13),
        "ArrowDown": ("ArrowDown", 40), "ArrowUp": ("ArrowUp", 38),
        "Backspace": ("Backspace", 8), " ": ("Space", 32)}
MOD = {"alt": 1, "ctrl": 2, "meta": 4, "shift": 8}


def _key_desc(key):
    if key in KEYS:
        code, vk = KEYS[key]
        return code, vk, (" " if key == " " else None)
    if len(key) == 1 and key.isdigit():
        return "Digit" + key, ord(key), key
    if len(key) == 1 and key.isalpha():
        return "Key" + key.upper(), ord(key.upper()), key
    if len(key) == 1:
        return "", ord(key), key
    raise ValueError("unknown key %r" % key)


# Element descriptor used in reports.
DESC_JS = r"""function __desc(el) {
  if (!el || el === document.body) return 'body';
  let s = el.tagName.toLowerCase();
  if (el.id) s += '#' + el.id;
  const c = (typeof el.className === 'string' ? el.className : '').trim();
  if (c) s += '.' + c.split(/\s+/).slice(0, 2).join('.');
  for (const a of ['data-id', 'data-section', 'data-filter', 'data-action',
                   'data-theme-choice', 'data-k', 'data-act', 'name']) {
    if (el.hasAttribute && el.hasAttribute(a)) { s += '[' + a + '=' + el.getAttribute(a) + ']'; break; }
  }
  return s;
}"""

LAYOUT_JS = DESC_JS + r"""
(() => {
  const W = document.documentElement.clientWidth;
  const out = {width: W, overflowX: document.documentElement.scrollWidth - W,
               offscreen: [], clipped: [], overlaps: [], headerRows: null,
               headerHeight: null, smallTargets: []};
  const shown = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' &&
           s.display !== 'none' && parseFloat(s.opacity || '1') > 0.05 &&
           !el.closest('[hidden], [aria-hidden=true], .sr-only, .visually-hidden, .skip-link');
  };
  const clippedByAncestor = el => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return true;
    }
    return false;
  };
  const inOpenDialog = !!document.querySelector('dialog[open]');
  const scope = inOpenDialog ? document.querySelector('dialog[open]') : document;
  scope.querySelectorAll('button, a, input, select, textarea, h1, h2, h3, h4, p, label, [role=button], .card').forEach(el => {
    if (!shown(el)) return;
    const r = el.getBoundingClientRect();
    if ((r.right > W + 1 || r.left < -1) && !clippedByAncestor(el))
      out.offscreen.push(__desc(el) + ' x=' + Math.round(r.left) + '..' + Math.round(r.right));
    if (el.matches('button, a[href], input:not([type=hidden]), select, [role=button]') &&
        (r.width < 23.5 || r.height < 23.5) && !el.closest('p, .th-body, .tx-text, dd') &&
        !(el.matches('input[type=checkbox], input[type=radio]') && el.closest('label')))
      out.smallTargets.push(__desc(el) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  });
  scope.querySelectorAll('button, a, h1, h2, h3, h4, span, p, label, dt, dd, li, code').forEach(el => {
    if (!shown(el) || !el.textContent.trim()) return;
    const s = getComputedStyle(el);
    const hid = /(hidden|clip)/.test(s.overflowX) || /(hidden|clip)/.test(s.overflow);
    if (!hid || s.textOverflow === 'ellipsis' || parseInt(s.webkitLineClamp || '0') > 0) return;
    if (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 4)
      out.clipped.push(__desc(el) + ' "' + el.textContent.trim().slice(0, 50) + '"');
  });
  // Siblings in toolbars / headers that overlap each other.
  scope.querySelectorAll('header.top .bar, .settings-nav, .triage-actions, .triage-filters, .tx-meta, .su-line, .sheet-head, .lane h2').forEach(box => {
    const kids = [...box.children].filter(shown).map(k => [k, k.getBoundingClientRect()]);
    for (let i = 0; i < kids.length; i++) for (let j = i + 1; j < kids.length; j++) {
      const a = kids[i][1], b = kids[j][1];
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 2 && oy > 2) out.overlaps.push(__desc(kids[i][0]) + ' x ' + __desc(kids[j][0]));
    }
  });
  const bar = document.querySelector('header.top .bar');
  if (bar && shown(bar)) {
    const kids = [...bar.children].filter(shown).map(k => k.getBoundingClientRect()).sort((a, b) => a.top - b.top);
    let rows = 0, bottom = -1e9;
    for (const r of kids) { if (r.top >= bottom - 2) { rows++; bottom = r.bottom; } else bottom = Math.max(bottom, r.bottom); }
    out.headerRows = rows;
    out.headerHeight = Math.round(bar.getBoundingClientRect().height);
  }
  return out;
})()"""

FOCUS_JS = DESC_JS + r"""
(() => {
  const el = document.activeElement;
  if (!el || el === document.body) return {desc: 'body'};
  const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
  const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) ||
               (s.boxShadow && s.boxShadow !== 'none');
  const name = (el.getAttribute('aria-label') || el.getAttribute('title') ||
                (el.labels && el.labels[0] && el.labels[0].textContent) ||
                el.textContent || el.value || el.placeholder || '').trim().slice(0, 60);
  return {desc: __desc(el), name: name, ring: ring,
          visible: r.width > 0 && r.height > 0,
          inView: r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth,
          inDialog: !!el.closest('dialog[open]')};
})()"""


class Harness:
    """Temp env + seeded DB + BoardServer (plugins mounted) + headless
    Chrome. Use as a context manager."""

    def __init__(self, out=None, chrome=None, log=None, extra_seed=None,
                 fake_assistant=False):
        self.extra_seed = extra_seed  # fn(conn, tmp, repo) -> dict of facts
        # Sprint 11: the request assistant is tests/fake_assistant.py (as
        # board_qa.py's), or a missing binary: never the real claude.
        self.fake_assistant = fake_assistant
        self.chrome_bin = chrome or bs.find_chrome()
        self.out = pathlib.Path(out) if out else None
        self.log = log or (lambda *a: None)
        self.stack = contextlib.ExitStack()
        self.width = None
        self.theme = None
        self.mobile = False
        self.notes = []

    # -------------------------------------------------- setup / teardown

    def __enter__(self):
        if self.chrome_bin is None:
            raise QAError(bs.chrome_missing_message())
        try:
            self._start()
        except BaseException:
            self.stack.close()
            raise
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def _start(self):
        tmp = self.stack.enter_context(
            tempfile.TemporaryDirectory(prefix="pm-qa-pages-"))
        self.tmp = pathlib.Path(os.path.realpath(tmp))
        if self.out is None:
            self.out = self.tmp / "shots"
        self.out.mkdir(parents=True, exist_ok=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db_file = self.home / "pm.db"
        # PM_INSIGHTS_AUTO=0: a sprint close never starts the Insights
        # analyst (insights-analyst-run, e670be5; as tests/__init__.py)
        env = {"PM_DB": str(self.db_file), "PM_HOME": str(self.home),
               "PM_SECRETS": "file", "PM_INSIGHTS_AUTO": "0"}
        bindir = self.tmp / "bin"
        bindir.mkdir()
        if self.fake_assistant:
            fake = bindir / "claude"
            shutil.copyfile(str(ROOT / "tests" / "fake_assistant.py"), str(fake))
            fake.chmod(0o755)
            env["PM_CLAUDE_BIN"] = str(fake)
        else:
            env["PM_CLAUDE_BIN"] = str(bindir / "no-such-claude")
        saved = {k: os.environ.get(k) for k in
                 list(env) + ["PM_NO_PLUGINS", "PM_TRANSCRIPT_ROOTS"]}

        def restore():
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.stack.callback(restore)
        os.environ.update(env)
        os.environ.pop("PM_NO_PLUGINS", None)
        os.environ.pop("PM_TRANSCRIPT_ROOTS", None)
        if os.path.realpath(str(self.db_file)) in tuple(
                os.path.realpath(os.path.expanduser(p)) for p in (
                    "~/.skillpm/pm.db", "~/.servicepm/pm.db",
                    "~/.claude/pm/pm.db")):
            raise QAError("refusing to run against the real DB")

        from pmtool import db
        from pmtool.plugins import boot
        self.repo = make_git_repo(self.tmp / PROJECT)
        install_probe_plugin(self.home / "plugins")
        conn = db.connect(self.db_file)
        try:
            self.facts = seed(conn, self.tmp, self.repo)
            if self.extra_seed:
                self.facts.update(self.extra_seed(conn, self.tmp, self.repo))
        finally:
            conn.close()

        from pmtool import server
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.db_file)
        srv.quiet = True
        # Chrome drops connections when it navigates: don't print those.
        srv.handle_error = lambda request, client_address: None
        srv.repo_hint = str(self.repo)
        self.stack.callback(boot.reset)
        self.mounted = boot.mount_server(srv)
        self.srv = srv
        self.stack.callback(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        self.stack.callback(t.join, 5)
        self.stack.callback(srv.shutdown)
        self.base = srv.url.rstrip("/")

        # Sprint 10 (board-prefs-server, d02899f): the last project is the
        # pref "board.last-project" in the DB, no longer a localStorage key.
        self.api("PUT", "/api/prefs", {"scope": "global",
                                       "key": bs.LAST_PROJECT,
                                       "value": PROJECT})
        self._open_chrome(self.tmp / "chrome-profile")
        self.cdp.call("Page.navigate", url=self.base + "/?project=" + PROJECT)
        self.wait_rendered()
        self.js("localStorage.removeItem('pm-theme')")

    def _open_chrome(self, profile):
        """A headless Chrome with its own ``--user-data-dir`` and a CDP
        session on its page."""
        profile = pathlib.Path(profile)
        profile.mkdir(parents=True)
        chrome = bs.Chrome(self.chrome_bin, profile)
        self.stack.callback(chrome.close)
        proc_guard.watch(chrome.proc.pid)
        chrome.wait_port()
        ws = bs.WebSocket(chrome.page_ws_url(), timeout=60)
        self.stack.callback(ws.close)
        self.cdp = Session(ws)
        for d in ("Page", "Runtime", "Log", "DOM", "Accessibility"):
            self.cdp.call(d + ".enable")
        # Headless Chrome can mark the page hidden after a key press (seen
        # after Escape), which pauses the board's polling: keep it focused
        # and visible, as a real foreground tab is.
        self.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)

    def conn(self):
        from pmtool import db
        return db.connect(self.db_file)

    # -------------------------------------------------- page helpers

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=10.0, what=None):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            try:
                last = self.js(expr)
            except bs.ShotError:
                last = None
            if last:
                return last
            time.sleep(0.1)
        raise QAError("timed out waiting for %s" % (what or expr))

    def wait_rendered(self, timeout=20.0):
        """board_shots' wait (the DOM stops changing); a page that is loaded
        and drawn but keeps ticking (a live clock) is accepted after the
        timeout, with a note in ``self.notes``."""
        try:
            bs.wait_rendered(self.cdp, timeout=timeout)
        except bs.ShotError:
            state = self.js("({url: location.href, ready: document.readyState,"
                            " dialogs: [...document.querySelectorAll('dialog[open]')]"
                            ".map(d => d.id), size: document.body ? "
                            "document.body.innerHTML.length : 0})")
            if state and state["ready"] == "complete" and state["size"]:
                self.notes.append(("never settled", state))
                return
            raise QAError("page did not render: %r" % (state,))

    def view(self, width="1440", theme="light"):
        for name, w, h, scale, mobile in WIDTHS:
            if name == str(width):
                break
        else:
            raise ValueError(width)
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
                      deviceScaleFactor=scale, mobile=mobile)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=mobile)
        self.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme}])
        self.width, self.theme, self.mobile = str(width), theme, mobile

    def view_size(self, width, height=900, theme="light", touch=False):
        """Sprint 11: any window size (1280, 1366, 1600...), with a mouse or
        an emulated touch screen (``pointer: coarse``, not a phone).
        ``self.width`` is set to the number so ``goto`` keeps it only if
        called with ``width=None``; use ``goto(path)`` after this."""
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=int(width),
                      height=int(height), deviceScaleFactor=1, mobile=False)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=bool(touch),
                      maxTouchPoints=5 if touch else 1)
        self.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme}])
        self.width, self.theme, self.mobile = None, theme, False
        self.touch = bool(touch)

    def goto(self, path, width=None, theme=None, project=PROJECT):
        if width or theme:
            self.view(width or self.width or "1440", theme or self.theme or "light")
        url = bs.page_url(self.base, path, project)
        self.cdp.call("Page.navigate", url=url)
        self.wait_rendered()
        time.sleep(0.2)

    def exists(self, sel):
        return self.js("!!document.querySelector(%s)" % json.dumps(sel))

    def visible(self, sel):
        return self.js("""(() => { const el = document.querySelector(%s);
          if (!el) return false; const r = el.getBoundingClientRect();
          const s = getComputedStyle(el);
          return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' &&
                 !el.closest('[hidden]'); })()""" % json.dumps(sel))

    def text(self, sel):
        return self.js("(() => { const el = document.querySelector(%s); "
                       "return el ? el.innerText.trim() : null; })()"
                       % json.dumps(sel))

    def texts(self, sel):
        return self.js("[...document.querySelectorAll(%s)].map(e => "
                       "e.innerText.trim())" % json.dumps(sel))

    def attr(self, sel, name):
        return self.js("(() => { const el = document.querySelector(%s); "
                       "return el ? el.getAttribute(%s) : null; })()"
                       % (json.dumps(sel), json.dumps(name)))

    def center(self, sel):
        r = self.js("""(() => { const el = document.querySelector(%s);
          if (!el) return null; el.scrollIntoView({block: 'center', inline: 'nearest'});
          const r = el.getBoundingClientRect();
          return [r.left + r.width / 2, r.top + r.height / 2, r.width, r.height]; })()"""
                    % json.dumps(sel))
        if not r:
            raise QAError("no element %s" % sel)
        if r[2] <= 0 or r[3] <= 0:
            raise QAError("element %s is not visible" % sel)
        return r[0], r[1]

    def click(self, sel):
        """A real pointer click (a tap on phone widths) at the element's
        centre, after scrolling it into view."""
        x, y = self.center(sel)
        if self.mobile:
            pt = [{"x": x, "y": y}]
            self.cdp.call("Input.dispatchTouchEvent", type="touchStart",
                          touchPoints=pt)
            self.cdp.call("Input.dispatchTouchEvent", type="touchEnd",
                          touchPoints=[])
        else:
            for t in ("mouseMoved", "mousePressed", "mouseReleased"):
                self.cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y,
                              button="left" if t != "mouseMoved" else "none",
                              clickCount=1 if t != "mouseMoved" else 0)
        time.sleep(0.25)

    def key(self, key, *mods):
        code, vk, text = _key_desc(key)
        m = sum(MOD[x] for x in mods)
        base = {"key": key, "code": code, "windowsVirtualKeyCode": vk,
                "nativeVirtualKeyCode": vk, "modifiers": m}
        down = dict(base, type="keyDown")
        if text is not None and not (m & (MOD["ctrl"] | MOD["meta"])):
            down["text"] = text
            down["unmodifiedText"] = text
        else:
            down["type"] = "rawKeyDown"
        self.cdp.call("Input.dispatchKeyEvent", **down)
        self.cdp.call("Input.dispatchKeyEvent", **dict(base, type="keyUp"))
        time.sleep(0.12)

    def type(self, text):
        self.cdp.call("Input.insertText", text=text)
        time.sleep(0.1)

    def focus(self, sel):
        self.js("document.querySelector(%s).focus()" % json.dumps(sel))

    def shot(self, name):
        data = self.cdp.call("Page.captureScreenshot", format="png",
                             fromSurface=True)["data"]
        dest = self.out / ("%s.png" % name)
        dest.write_bytes(base64.b64decode(data))
        return dest

    def layout(self):
        return self.js(LAYOUT_JS)

    def focused(self):
        return self.js(FOCUS_JS)

    def errors(self, clear=True):
        errs = list(self.cdp.errors)
        if clear:
            self.cdp.errors.clear()
        return errs

    # -------------------------------------------------- HTTP API

    def api(self, method, path, body=None, headers=None, token=True):
        """A request to our in-process server. Writes under /api/ carry the
        page token (``X-PM-Token``, Sprint 12) unless ``token=False``;
        ``headers`` can still override it."""
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.port,
                                          timeout=15)
        try:
            h = {"Host": "127.0.0.1:%d" % self.srv.port}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                h["Content-Type"] = "application/json"
            if token and method.upper() != "GET" and path.startswith("/api/"):
                h["X-PM-Token"] = self.srv.write_token
            h.update(headers or {})
            conn.request(method, path, body=data, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
            try:
                val = json.loads(raw)
            except ValueError:
                val = raw.decode("utf-8", "replace")
            return resp.status, val
        finally:
            conn.close()

    # -------------------------------------------------- board actions

    def card_sel(self, slug):
        return 'article.card[data-id="%s--%s"]' % (PROJECT, slug)

    def show_card(self, slug):
        """Make a card visible (phones show one lane at a time)."""
        if self.mobile:
            status = self.js("(() => { const c = document.querySelector(%s);"
                             " const l = c && c.closest('.lane');"
                             " return l ? l.dataset.status : null; })()"
                             % json.dumps(self.card_sel(slug)))
            tab = '[data-lane-tab="%s"], .lane-tabs [data-status="%s"]' % (
                status, status)
            if status and self.exists(tab):
                with contextlib.suppress(QAError):
                    self.click(tab)

    def open_task(self, slug):
        """Open a task's detail sheet by clicking its card title."""
        if not self.js("document.getElementById('detail').open"):
            self.show_card(slug)
            sel = self.card_sel(slug) + " .card-title"
            if not self.visible(sel):
                self.js("document.querySelector(%s).click()" % json.dumps(sel))
            else:
                self.click(sel)
        self.wait("document.getElementById('detail').open && "
                  "(document.getElementById('detail-id').textContent || '')"
                  ".includes(%s)" % json.dumps(slug), what="detail " + slug)
        time.sleep(0.4)

    def close_dialogs(self):
        for _ in range(4):
            if not self.js("!!document.querySelector('dialog[open], #su-pop:not([hidden])')"):
                return
            self.key("Escape")
            time.sleep(0.2)
        left = self.js("[...document.querySelectorAll('dialog[open]')].map(d => "
                       "{ d.close(); return d.id; })")
        if left:
            self.notes.append(("Escape left dialogs open", left))

    def ax_nodes(self):
        return self.cdp.call("Accessibility.getFullAXTree").get("nodes", [])

    def describe_backend(self, backend_id):
        try:
            node = self.cdp.call("DOM.describeNode",
                                 backendNodeId=backend_id)["node"]
        except bs.ShotError:
            return "?"
        a = node.get("attributes", [])
        attrs = dict(zip(a[::2], a[1::2]))
        s = node.get("localName") or node.get("nodeName", "?").lower()
        if attrs.get("id"):
            s += "#" + attrs["id"]
        if attrs.get("class"):
            s += "." + ".".join(attrs["class"].split()[:2])
        return s


# ---------------------------------------------------------------- fixtures

def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=QA", "-c",
         "user.email=qa@example.invalid", "-c", "commit.gpgsign=false"]
        + list(args), check=True, capture_output=True, text=True,
        timeout=30).stdout.strip()


def make_git_repo(path):
    """A small repo named like the project (so cli.detect_project finds it)
    with an open branch (2 commits) and a merged, deleted one."""
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True,
                   capture_output=True, timeout=30)
    (path / "README.md").write_text("demo\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "Initial commit")
    git(path, "checkout", "-q", "-b", "pm/qa-git-branch")
    for i in (1, 2):
        (path / ("feature%d.txt" % i)).write_text("line\n" * (i * 3))
        git(path, "add", ".")
        git(path, "commit", "-q", "-m", "Add feature part %d" % i)
    git(path, "checkout", "-q", "main")
    git(path, "checkout", "-q", "-b", "pm/qa-git-merged")
    (path / "merged.txt").write_text("merged work\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "Do the merged work")
    git(path, "checkout", "-q", "main")
    git(path, "merge", "-q", "--no-ff", "-m", "Merge pm/qa-git-merged",
        "pm/qa-git-merged")
    git(path, "branch", "-q", "-D", "pm/qa-git-merged")
    return path


PROBE_MANIFEST = {
    "manifest": 1, "name": "qa-probe", "version": "1.0.0",
    "description": "QA sample plugin: a route, a board module, a command.",
    "pm": ">=0.2.0", "api": 1, "entry": "plugin.py",
    "provides": {"commands": ["qa-probe"],
                 "routes": [{"method": "GET", "path": "ping"},
                            {"method": "POST", "path": "echo"}],
                 "static": ["probe.js"], "css": ["probe.css"]},
}

PROBE_PY = '''"""QA sample plugin."""


def setup(api):
    def ping(req):
        return {"pong": True, "project": req.query.get("project")}

    def echo(req):
        return {"echo": req.body}

    def cmd(ctx, args):
        return {"probe": "ok", "project": ctx.project}, "qa-probe ok in %s" % ctx.project

    api.route("GET", "ping", ping)
    api.route("POST", "echo", echo)
    api.command("qa-probe", cmd, "QA probe command")
'''

PROBE_JS = '''// QA sample plugin board module.
export function mount(board) {
  window.__qaProbeMounted = (window.__qaProbeMounted || 0) + 1;
  board.command({
    id: "qa-probe-ping", title: "QA probe: ping", keywords: "qa probe ping",
    run: function () {
      return board.api("GET", "ping").then(function (d) {
        document.documentElement.dataset.qaProbe = d.pong ? "pong" : "no";
      });
    }
  });
  board.detailSection({
    title: "QA probe",
    render: function (box, task) {
      box.textContent = "";
      box.appendChild(board.el("p", "qa-probe-detail", "Probe sees " + task.slug));
    }
  });
  board.cardChip(function (task) {
    return task.slug === "qa-comments" ? {text: "probe", title: "QA probe chip"} : null;
  });
  board.settingsSection({
    title: "QA probe settings",
    build: function (box) {
      box.appendChild(board.el("p", "qa-probe-settings", "Probe settings section"));
    }
  });
}
'''

PROBE_CSS = '[data-plugin="qa-probe"] .qa-probe-detail { font-style: italic; }\n'


def install_probe_plugin(plugins_dir):
    root = pathlib.Path(plugins_dir) / "qa-probe"
    (root / "static").mkdir(parents=True)
    (root / "pm-plugin.json").write_text(json.dumps(PROBE_MANIFEST, indent=2))
    (root / "plugin.py").write_text(PROBE_PY)
    (root / "static" / "probe.js").write_text(PROBE_JS)
    (root / "static" / "probe.css").write_text(PROBE_CSS)
    return root


def tx_line(kind, **kw):
    ts = kw.pop("ts", "2026-11-26T10:00:00Z")
    if kind == "init":
        return {"type": "system", "subtype": "init", "model": "opus",
                "timestamp": ts}
    if kind == "text":
        return {"type": "assistant", "timestamp": ts,
                "message": {"content": [{"type": "text", "text": kw["text"]}]}}
    if kind == "tool":
        return {"type": "assistant", "timestamp": ts, "message": {"content": [
            {"type": "tool_use", "id": kw["id"], "name": kw.get("name", "Bash"),
             "input": kw.get("input", {"command": "ls"})}]}}
    if kind == "result":
        return {"type": "user", "timestamp": ts, "message": {"content": [
            {"type": "tool_result", "tool_use_id": kw["id"],
             "is_error": kw.get("error", False), "content": kw["content"]}]}}
    if kind == "final":
        return {"type": "result", "subtype": "success", "result": kw["text"],
                "num_turns": 3, "total_cost_usd": 0.1}
    raise ValueError(kind)


def write_jsonl(path, lines, mode="w"):
    with open(path, mode, encoding="utf-8") as f:
        for ln in lines:
            f.write(json.dumps(ln) + "\n")


LIVE_LINES = [
    tx_line("init"),
    tx_line("text", text="Reading the task and the board files."),
    tx_line("tool", id="t1", input={"command": "git status"}),
    tx_line("result", id="t1", content="On branch pm/qa-transcript-live"),
    tx_line("text", text="Found the config: OPENAI key %s and token %s"
            % (SECRETS["openai"], SECRETS["github"])),
    tx_line("tool", id="t2", input={"command": "curl -H 'Authorization: %s' "
                                    "http://localhost/api" % SECRETS["bearer"]}),
    tx_line("result", id="t2", content=".env says %s and the model key is %s"
            % (SECRETS["env"], MODEL_KEY)),
    tx_line("tool", id="t3", input={"command": "python3 -m unittest"}),
    tx_line("result", id="t3", error=True,
            content="FAILED (failures=1)\nAssertionError: 2 != 3"),
]


def grow_transcript(path, n=3, start=100):
    """Append ``n`` assistant lines (what a running agent writes)."""
    write_jsonl(path, [tx_line("text", text="Live line %d appended while the "
                               "page is open." % (start + i))
                       for i in range(n)], mode="a")


def seed(conn, tmp, repo):
    """Demo data from board_shots plus one task per feature under test.
    Returns facts the probes need (slugs, ids, paths)."""
    from pmtool import (comments, db, model_registry, runs, sprint_updates,
                        transcripts, triage)
    from pmtool.plugins import manifest as manifest_mod
    from pmtool.plugins import state as state_mod
    bs.seed(conn, 30, PROJECT)
    db.upsert_project(conn, PROJECT, archive_after_days=14,
                      test_cmd="scripts/check.sh",
                      conventions="Small commits; tests with every change.")
    f = {"tx": {}}
    add = lambda slug, title, **kw: db.add_task(  # noqa: E731
        conn, PROJECT, slug, title, sprint=kw.pop("sprint", SPRINT), **kw)

    # Comments: three authors, status changes and a review verdict. Times
    # are stored to the second: a pause between steps keeps them ordered.
    tick = lambda: time.sleep(1.05)  # noqa: E731
    add("qa-comments", "Comment thread on the detail sheet", owner="worker",
        priority="P1", labels=["ux"])
    db.update_task(conn, PROJECT, "qa-comments", status="in_progress")
    tick()
    comments.add_comment(conn, PROJECT, "qa-comments",
                         "Please keep the thread in time order.", author="you")
    tick()
    runs.start_run(conn, PROJECT, "qa-comments", model="opus")
    runs.finish_run(conn, PROJECT, "qa-comments", "ok",
                    verdict="Looks good: tests pass, thread renders.")
    tick()
    comments.add_comment(conn, PROJECT, "qa-comments",
                         "Worker: done with the first pass.", author="worker")
    tick()
    db.update_task(conn, PROJECT, "qa-comments", status="review")
    tick()
    comments.add_comment(conn, PROJECT, "qa-comments",
                         "PM: reviewing now; see qa-git-branch.", author="pm")

    # Git links.
    add("qa-git-branch", "Show the branch and commits of a task",
        owner="worker")
    db.update_task(conn, PROJECT, "qa-git-branch", status="in_progress",
                   branch="pm/qa-git-branch")
    merge_sha = git(repo, "rev-parse", "HEAD")
    add("qa-git-merged", "A merged task shows its merge commit",
        owner="worker")
    db.update_task(conn, PROJECT, "qa-git-merged", status="done",
                   branch="pm/qa-git-merged",
                   notes="Merged into main (%s)" % merge_sha[:10])
    f["merge_sha"] = merge_sha

    # Transcripts.
    txdir = pathlib.Path(tmp) / "tx"
    txdir.mkdir()
    live = txdir / "live.jsonl"
    write_jsonl(live, LIVE_LINES)
    add("qa-transcript-live", "Live transcript of a running worker",
        owner="worker", priority="P0")
    db.update_task(conn, PROJECT, "qa-transcript-live", status="in_progress",
                   branch="pm/qa-transcript-live")
    runs.start_run(conn, PROJECT, "qa-transcript-live", model="opus",
                   extra={"transcript": str(live)})
    f["tx"]["live"] = str(live)

    gone = txdir / "gone.jsonl"
    write_jsonl(gone, LIVE_LINES[:3])
    add("qa-transcript-gone", "Transcript whose temp file was cleaned up",
        owner="worker")
    runs.start_run(conn, PROJECT, "qa-transcript-gone", model="sonnet")
    transcripts.record(conn, PROJECT, "qa-transcript-gone", str(gone))
    runs.finish_run(conn, PROJECT, "qa-transcript-gone", "failed",
                    archive=False)
    db.update_task(conn, PROJECT, "qa-transcript-gone", status="review")
    gone.unlink()

    archived = txdir / "kept.jsonl"
    write_jsonl(archived, LIVE_LINES)
    add("qa-transcript-kept", "Finished run with an archived transcript",
        owner="worker")
    runs.start_run(conn, PROJECT, "qa-transcript-kept", model="opus",
                   extra={"transcript": str(archived)})
    runs.finish_run(conn, PROJECT, "qa-transcript-kept", "failed")
    db.update_task(conn, PROJECT, "qa-transcript-kept", status="review")
    archived.unlink()  # the compacted copy next to the DB must survive

    outside = ROOT / "README.md"
    link = txdir / "link.jsonl"
    os.symlink(str(outside), str(link))
    for slug, path in (("qa-transcript-outside", str(outside)),
                       ("qa-transcript-symlink", str(link)),
                       ("qa-transcript-etc", "/etc/hosts")):
        add(slug, "Transcript path safety: %s" % slug.split("-")[-1],
            owner="worker", sprint=None)
        runs.start_run(conn, PROJECT, slug, model="opus")
        t = db.get_task(conn, PROJECT, slug)
        # A tampered/raw event: record() would resolve it, the server must
        # still refuse to read it.
        db.log_event(conn, PROJECT, "run_transcript", t["id"],
                     {"run": 1, "transcript": path})
        runs.finish_run(conn, PROJECT, slug, "ok", archive=False)
    f["tx"]["link"] = str(link)

    # Auto-archive: one done task 30 days ago, one done today.
    add("qa-archived-old", "Old done task that is archived", owner="worker")
    db.update_task(conn, PROJECT, "qa-archived-old", status="done")
    t = db.get_task(conn, PROJECT, "qa-archived-old")
    conn.execute("UPDATE events SET ts = '2026-10-20T09:00:00Z' WHERE "
                 "task_id = ? AND kind = 'status'", (t["id"],))
    conn.execute("UPDATE tasks SET updated = '2026-10-20T09:00:00Z' WHERE "
                 "id = ?", (t["id"],))
    conn.commit()
    add("qa-done-recent", "Recently done task stays on the board",
        owner="worker")
    db.update_task(conn, PROJECT, "qa-done-recent", status="done")
    add("qa-long-title", "A very long task title that keeps going to check "
        "that cards, sheets and phone layouts wrap it cleanly without "
        "overflowing or clipping any text at all", owner="you", priority="P2")

    # Sprint updates.
    sprint_updates.add_sprint_update(conn, PROJECT, SPRINT, "on-track",
                                     "Settings and triage landed.")
    sprint_updates.add_sprint_update(
        conn, PROJECT, SPRINT, "at-risk",
        "Transcripts need another pass; the model form is waiting on review.")

    # Triage: findings from workers.
    f["triage"] = []
    for title, detail, prio in (
            ("Card chip overlaps long titles", "Seen at 390 px.", "P2"),
            ("Flaky test in test_server", "Fails 1 in 20 runs.", "P1"),
            ("Docs mention the old flag", "README still says --old.", None),
            ("Header wraps on small laptops", "At 1100 px with counts.",
             "P1")):
        item = triage.add_item(conn, PROJECT, title, detail, source="worker",
                               from_task="qa-comments", priority=prio)
        f["triage"].append(item["id"])

    # Models: a local preset and one with a stored key (file backend).
    model_registry.add(conn, "local-llama", preset="ollama",
                       model_id="llama3.1")
    model_registry.add(conn, "gpt-qa", provider="openai",
                       model_id="gpt-4o-mini")
    model_registry.set_key(conn, "gpt-qa", MODEL_KEY)

    # The sample plugin's enable record.
    state_mod.enable(conn, manifest_mod.load(
        str(pathlib.Path(os.environ["PM_HOME"]) / "plugins" / "qa-probe"),
        "user"))
    conn.commit()
    return f


# ---------------------------------------------------------------- probes

def probe_matrix(h, pages=PAGES, widths=None, themes=THEMES, shoot=True):
    """Every page x width x theme: layout facts, JS errors, a screenshot."""
    rows = []
    for name, path in pages:
        for wname, *_ in WIDTHS:
            if widths and wname not in widths:
                continue
            for theme in themes:
                h.errors()
                h.goto(path, wname, theme)
                lay = h.layout()
                row = {"page": name, "path": path, "width": wname,
                       "theme": theme, "layout": lay,
                       "errors": h.errors()}
                if shoot:
                    row["shot"] = str(h.shot("%s-%s-%s" % (name, wname, theme)))
                rows.append(row)
    return rows


def layout_problems(lay, width):
    """Human-readable layout failures from LAYOUT_JS facts."""
    probs = []
    if lay["overflowX"] > 1:
        probs.append("page scrolls sideways by %d px" % lay["overflowX"])
    if lay["offscreen"]:
        probs.append("off-screen: " + "; ".join(lay["offscreen"][:5]))
    if lay["overlaps"]:
        probs.append("overlap: " + "; ".join(lay["overlaps"][:5]))
    if lay["clipped"]:
        probs.append("clipped: " + "; ".join(lay["clipped"][:5]))
    if int(width) >= 1024 and lay["headerRows"] and lay["headerRows"] > 1:
        probs.append("header wraps to %d rows" % lay["headerRows"])
    return probs


def ax_problems(h):
    """Interactive AX nodes without a name, and dialogs without one."""
    interactive = {"button", "link", "textbox", "searchbox", "checkbox",
                   "switch", "radio", "combobox", "menuitem", "tab",
                   "spinbutton", "slider", "listbox", "menuitemcheckbox",
                   "menuitemradio", "dialog", "alertdialog"}
    out, roles = [], {}
    for n in h.ax_nodes():
        if n.get("ignored"):
            continue
        role = (n.get("role") or {}).get("value")
        roles[role] = roles.get(role, 0) + 1
        if role not in interactive:
            continue
        name = ((n.get("name") or {}).get("value") or "").strip()
        if not name:
            out.append("%s %s" % (role, h.describe_backend(
                n.get("backendDOMNodeId"))))
    return out, roles


def tab_walk(h, n=40):
    """Press Tab ``n`` times from the top; the focused elements in order."""
    h.js("document.activeElement && document.activeElement.blur(); "
         "window.scrollTo(0, 0)")
    h.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=1, y=1,
               button="left", clickCount=1)
    h.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=1, y=1,
               button="left", clickCount=1)
    seq = []
    for _ in range(n):
        h.key("Tab")
        seq.append(h.focused())
    return seq


def contrast_check():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" /
                                               "contrast_check.py")],
                          capture_output=True, text=True, timeout=60)
    lines = proc.stdout.splitlines()
    return {"rc": proc.returncode,
            "fails": [ln for ln in lines if ln.startswith("FAIL")],
            "light": sum(1 for ln in lines if " light " in ln),
            "dark": sum(1 for ln in lines if " dark " in ln),
            "summary": lines[-1] if lines else proc.stderr[-300:]}


# ---------------------------------------------------------------- auto-refresh

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CopyServer:
    """A board server running from a COPY of the pmtool package, so a test
    can change its static files without touching the repo."""

    def __init__(self, tmp, db_file):
        self.dir = pathlib.Path(tmp) / "copy"
        shutil.copytree(str(ROOT / "pmtool"), str(self.dir / "pmtool"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.db_file = str(db_file)
        self.port = free_port()
        self.proc = None

    @property
    def static(self):
        return self.dir / "pmtool" / "static"

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.port

    def start(self):
        env = dict(os.environ, PYTHONPATH=str(self.dir), PM_NO_PLUGINS="1",
                   PM_DB=self.db_file)
        code = ("import sys; from pmtool import server; "
                "s = server.BoardServer('127.0.0.1', %d, db_path=%r); "
                "s.quiet = True; s.serve_forever(0.05)" % (self.port,
                                                           self.db_file))
        self.proc = subprocess.Popen([sys.executable, "-c", code],
                                     cwd=str(self.dir), env=env,
                                     stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE,
                                     start_new_session=True)
        proc_guard.watch(self.proc.pid)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            with contextlib.suppress(OSError, ValueError,
                                     http.client.HTTPException):
                return bs.http_json("127.0.0.1", self.port, "/api/info")
            if self.proc.poll() is not None:
                raise QAError("copy server exited: %s"
                              % self.proc.stderr.read()[-500:])
            time.sleep(0.1)
        raise QAError("copy server did not start")

    def build(self):
        return bs.http_json("127.0.0.1", self.port, "/api/build")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.proc.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(5)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.proc.pid, signal.SIGKILL)
        if self.proc and self.proc.stderr:
            self.proc.stderr.close()
        self.proc = None

    def touch_static(self, n):
        css = self.static / "css" / "110-stale.css"
        with open(css, "a", encoding="utf-8") as fh:
            fh.write("\n/* qa change %d */\n" % n)


REFRESH_TIMING = ("window.pmRefreshTiming = {pollMs: 400, retryMs: 300, "
                  "staleMs: 2500, idleMs: 400, safeMs: 300};")


def probe_auto_refresh(h):
    """board-auto-refresh, part 2 (stale.js), against a copy server."""
    facts = {}
    cs = CopyServer(h.tmp, h.db_file)
    script = h.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                        source=REFRESH_TIMING)["identifier"]
    try:
        info1 = cs.start()
        facts["build_before"] = info1["build"]
        h.view("1440", "light")
        h.cdp.call("Page.navigate", url=cs.url + "/?project=" + PROJECT)
        h.wait_rendered()
        h.js("window.scrollTo(0, 0); window.__qaMarker = 1")

        # 1. A static file changes but nothing restarts the server: the
        #    'out of date' banner with the command.
        cs.touch_static(1)
        time.sleep(2.2)
        facts["api_build_after_edit"] = cs.build()
        try:
            h.wait("!!document.querySelector('.stale-banner')", timeout=12)
            facts["stale_banner"] = h.text(".stale-banner")
        except QAError:
            facts["stale_banner"] = None
        facts["shot_banner"] = str(h.shot("auto-refresh-stale-banner"))
        facts["reloaded_on_edit_only"] = h.js("window.__qaMarker !== 1")

        # 2. The server restarts with the new build while the user is
        #    idle: the page reloads itself, keeping the URL.
        url_before = h.js("location.href")
        cs.stop()
        info2 = cs.start()
        facts["build_after_restart"] = info2["build"]
        try:
            h.wait("window.__qaMarker !== 1 && document.readyState === "
                   "'complete'", timeout=20)
            facts["idle_reload"] = True
        except QAError:
            facts["idle_reload"] = False
        time.sleep(1.0)
        facts["url_kept"] = h.js("location.href") == url_before
        facts["banner_after_reload"] = h.exists(".stale-banner")

        # 3. Not idle (a dialog is open): a 'Reload' button instead.
        h.wait_rendered()
        h.js("window.__qaMarker = 2")
        h.open_task("qa-comments")
        cs.touch_static(2)
        cs.stop()
        cs.start()
        try:
            h.wait("!!document.querySelector('.refresh-ready')", timeout=15)
            facts["reload_button"] = h.text(".refresh-ready")
        except QAError:
            facts["reload_button"] = None
        facts["reloaded_while_busy"] = h.js("window.__qaMarker !== 2")
        facts["shot_button"] = str(h.shot("auto-refresh-reload-button"))
        # Sprint 10: can the pointer reach the button with the sheet open?
        facts["button_hit"] = h.js("""(() => {
          const b = document.querySelector('.refresh-ready button');
          if (!b) return null; const r = b.getBoundingClientRect();
          return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; })()""")
        facts["sheet_open_at_click"] = h.js("document.getElementById('detail').open")
        if facts["reload_button"]:
            h.click(".refresh-ready button")
            try:
                h.wait("window.__qaMarker !== 2", timeout=10)
                facts["button_reloads"] = True
            except QAError:
                facts["button_reloads"] = False
        facts["errors"] = h.errors()
    finally:
        h.cdp.call("Page.removeScriptToEvaluateOnNewDocument",
                   identifier=script)
        cs.stop()
        with contextlib.suppress(Exception):
            h.goto("/", "1440", "light")
    return facts


def run_plugin_command(h):
    """``pm qa-probe --json`` with the temp PM_DB/PM_HOME."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "PM_AGENT", "PM_NO_PLUGINS")}
    env.update({"PM_DB": str(h.db_file), "PM_HOME": str(h.home)})
    proc = subprocess.run([sys.executable, str(ROOT / "bin" / "pm"), "-p",
                           PROJECT, "--json", "qa-probe"], cwd=str(h.tmp),
                          env=env, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL)
    return proc.returncode, proc.stdout, proc.stderr


# ---------------------------------------------------------------- Sprint 10

# Projects for the Settings QA switch: "demo" is switched from the board,
# CLI_TWIN with `pm project set --qa` (the same calls, compared), and ADOPT
# already has a squad named "qa" with its own scope and goal.
CLI_TWIN = "cli-twin"
ADOPT = "adopt"
ADOPT_CLI = "adopt-cli"
DEFAULT_QA_SCOPE = ["tests/qa/**", "docs/qa/**", "scripts/qa/**"]  # pmtool/qa.py
ADOPT_SCOPE = ["custom/qa/**"]
ADOPT_GOAL = "Our own QA squad, made before QA was switched on."
S10_PAGES = (("settings-board", "/settings/board"),)

# Plain-text and mixed worker logs (pm worker launch with the codex and
# command runners writes transcript.log, plus exit.json next to it).
ESC = "\x1b"
PLAIN_LINES = [
    ESC + "[1;32mcodex" + ESC + "[0m v0.9 starting in /tmp/demo",
    "Reading AGENTS.md and the task brief.",
    "",
    "$ python3 -m unittest discover -s tests",
    "......",
    "Ran 6 tests in 0.31s",
    ESC + "[32mOK" + ESC + "[0m",
    "",
    "Using key %s for the API." % SECRETS["openai"],
    "Progress: 10%\rProgress: 55%\rProgress: 100%",
]
MIXED_HEAD = ["Runner banner: pm worker wrap v1 (plain text before the JSON)",
              ESC + "[33mwarning:" + ESC + "[0m PATH has no node; continuing"]


def iso_now(delta=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + delta))


def write_lines(path, lines, mode="w"):
    with open(path, mode, encoding="utf-8") as f:
        for ln in lines:
            f.write((json.dumps(ln) if isinstance(ln, dict) else ln) + "\n")


def grow_plain(path, n=3, start=200):
    write_lines(path, ["plain line %d written while the viewer is open" % (start + i)
                       for i in range(n)], mode="a")


def grow_mixed(path, start=300):
    write_lines(path, ["plain line %d between JSON lines" % start,
                       tx_line("text", text="JSON line %d after the plain one."
                               % (start + 1))], mode="a")


def seed_s10(conn, tmp, repo):
    """The Sprint 10 fixtures: QA-switch projects and plain/mixed logs."""
    from pmtool import db, runs, squads
    f = {"tx10": {}}
    db.upsert_project(conn, CLI_TWIN, goal="CLI twin of demo for the QA switch")
    for name in (ADOPT, ADOPT_CLI):
        db.upsert_project(conn, name, goal="Has its own qa squad already")
        squads.add_squad(conn, name, "qa", goal=ADOPT_GOAL, scope=list(ADOPT_SCOPE))
    txdir = pathlib.Path(tmp) / "tx10"
    add = lambda slug, title, **kw: db.add_task(  # noqa: E731
        conn, PROJECT, slug, title, sprint=SPRINT, owner="worker", **kw)

    # A finished codex-style run: plain transcript.log and its exit record.
    d = txdir / "plain-done"
    d.mkdir(parents=True)
    log = d / "transcript.log"
    write_lines(log, PLAIN_LINES)
    add("qa-tx-plain", "Codex run with a plain-text log")
    db.update_task(conn, PROJECT, "qa-tx-plain", status="review")
    runs.start_run(conn, PROJECT, "qa-tx-plain", model="codex",
                   extra={"transcript": str(log), "format": "text"})
    old = time.time() - 120
    os.utime(str(log), (old, old))
    (d / "exit.json").write_text(json.dumps({
        "returncode": 1, "signal": None, "signals_received": [],
        "ended": iso_now(-110), "error": None}))
    runs.finish_run(conn, PROJECT, "qa-tx-plain", "failed")
    f["tx10"]["plain"] = str(log)

    # A running command-runner log that grows while the viewer is open.
    d = txdir / "plain-live"
    d.mkdir()
    log = d / "transcript.log"
    write_lines(log, PLAIN_LINES[:7])
    add("qa-tx-plain-live", "Command runner writing a plain log now",
        priority="P0")
    db.update_task(conn, PROJECT, "qa-tx-plain-live", status="in_progress")
    runs.start_run(conn, PROJECT, "qa-tx-plain-live", model="command",
                   extra={"transcript": str(log), "format": "text"})
    f["tx10"]["plain_live"] = str(log)

    # A mixed log: a plain banner, stream-json, more plain lines.
    d = txdir / "mixed"
    d.mkdir()
    log = d / "transcript.log"
    write_lines(log, MIXED_HEAD + LIVE_LINES[:4] + ["plain stderr: retrying fetch (1/3)"]
                + LIVE_LINES[4:7])
    add("qa-tx-mixed", "Worker log with plain lines among the JSON")
    db.update_task(conn, PROJECT, "qa-tx-mixed", status="in_progress")
    runs.start_run(conn, PROJECT, "qa-tx-mixed", model="opus",
                   extra={"transcript": str(log)})
    f["tx10"]["mixed"] = str(log)

    # A task with no runs at all (the 404 re-test) is any plain task.
    add("qa-no-runs", "A task that never ran")
    conn.commit()
    return f


class Browser(Harness):
    """A second, separate headless Chrome (its own ``--user-data-dir``)
    against the same server and temp DB as ``parent``."""

    def __init__(self, parent, name):
        super().__init__(out=parent.out, chrome=parent.chrome_bin)
        self.parent, self.name = parent, name

    def _start(self):
        p = self.parent
        self.tmp, self.home, self.db_file = p.tmp, p.home, p.db_file
        self.srv, self.base, self.facts = p.srv, p.base, p.facts
        self._open_chrome(self.tmp / ("chrome-profile-%s-%d" % (self.name, time.time() * 1000)))


# Records every localStorage call with the file that made it (the first
# http(s) frame of the stack), before any page script runs.
STORAGE_SPY = r"""(() => {
  const log = window.__qaStorage = [];
  const P = Storage.prototype;
  ['getItem', 'setItem', 'removeItem', 'clear', 'key'].forEach(op => {
    const orig = P[op];
    P[op] = function (...a) {
      try {
        if (this === window.localStorage) {
          const st = (new Error().stack || '').split('\n').slice(2);
          const fr = st.find(l => /https?:\/\//.test(l)) || '';
          const m = fr.match(/(https?:\/\/[^)\s]+?):\d+:\d+/);
          log.push({op: op, key: a.length ? String(a[0]) : null,
                    file: m ? new URL(m[1]).pathname : '(inline) ' + fr.trim().slice(0, 80)});
        }
      } catch (e) { /* never break the page */ }
      return orig.apply(this, a);
    };
  });
})();"""


def storage_spy(h):
    """Install STORAGE_SPY for every page this browser loads; returns its id."""
    return h.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                      source=STORAGE_SPY)["identifier"]


def storage_report(h):
    """{keys: localStorage keys now, calls: [{op,key,file}] since load}."""
    return h.js("({keys: Object.keys(localStorage).sort(), "
                "calls: window.__qaStorage || []})")


def prefs_now(h, project=None):
    q = "/api/prefs" + ("?project=" + project if project else "")
    status, body = h.api("GET", q)
    return body if status == 200 else {}


def project_show(h, project):
    """``pm -p PROJECT --json project show`` against the temp DB."""
    return run_pm(h, project, "project", "show")


def run_pm(h, project, *args):
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "PM_AGENT", "PM_NO_PLUGINS")}
    env.update({"PM_DB": str(h.db_file), "PM_HOME": str(h.home),
                "PM_SECRETS": "file", "PM_INSIGHTS_AUTO": "0"})
    proc = subprocess.run([sys.executable, str(ROOT / "bin" / "pm"), "-p",
                           project, "--json"] + list(args), cwd=str(h.tmp),
                          env=env, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise QAError("pm %s: rc %d %s" % (" ".join(args), proc.returncode,
                                           proc.stderr[-400:]))
    return json.loads(proc.stdout)


def squad_row(h, project, name="qa"):
    conn = h.conn()
    try:
        r = conn.execute("SELECT * FROM squads WHERE project = ? AND name = ?",
                         (project, name)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def open_transcript(h, slug):
    """Open a card's transcript viewer with its Transcript button."""
    sel = h.card_sel(slug) + " .tx-chip"
    h.show_card(slug)
    h.wait("!!document.querySelector(%s)" % json.dumps(sel), what="tx chip " + slug)
    if h.visible(sel):
        h.click(sel)
    else:
        h.js("document.querySelector(%s).click()" % json.dumps(sel))
    h.wait("document.getElementById('transcript').open && "
           "document.querySelectorAll('#transcript .tx-row').length > 0",
           what="viewer " + slug)
    time.sleep(0.5)


TX_ROWS_JS = r"""[...document.querySelectorAll('#transcript .tx-row')].map(li => ({
  tag: (li.querySelector('.tx-tag') || {}).textContent || '',
  text: li.innerText}))"""


def tx_rows(h):
    return h.js(TX_ROWS_JS)


def probe_s10_matrix(h, shoot=True):
    return probe_matrix(h, pages=S10_PAGES, shoot=shoot)


# ---------------------------------------------------------------- Sprint 11

S11_PAGES = (("inbox", "/inbox"), ("settings-milestones", "/settings/milestones"),
             ("settings-server", "/settings/server"))
MILESTONE = "Pages beta"


def seed_s11(conn, tmp, repo):
    """Sprint 10's fixtures plus the Sprint 11 pages ones: QA bugs (a leaf,
    a parent grouping one, a parent whose sub-task is done), a merge in the
    closed sprint (its roll-up carries the sprint_close sentence), a
    milestone on the active sprint (Settings > Milestones' Close asks
    first), and a task for the sheet's event list."""
    from pmtool import db, milestones, relations
    f = seed_s10(conn, tmp, repo)
    add = lambda slug, title, **kw: db.add_task(  # noqa: E731
        conn, PROJECT, slug, title, **kw)
    add("qa-fixes-batch", "Fix the QA bugs of the batch", labels=["qa", "bug"],
        sprint=SPRINT)
    add("qa-bug-logo", "Logo overlaps the menu", labels=["qa", "bug"], sprint=SPRINT)
    relations.set_parent(conn, PROJECT, "qa-bug-logo", "qa-fixes-batch")
    add("qa-fixes-old", "Fix the old QA bugs", labels=["qa", "bug"], sprint=SPRINT)
    add("qa-bug-old-done", "Old bug, fixed", labels=["qa", "bug"], sprint=SPRINT)
    relations.set_parent(conn, PROJECT, "qa-bug-old-done", "qa-fixes-old")
    db.update_task(conn, PROJECT, "qa-bug-old-done", status="done")
    add("qa-bug-alone", "Sheet title clipped at 390", labels=["qa", "bug"],
        sprint=SPRINT)
    # A done task of the closed sprint (board_shots' seed) gets a merge, so
    # the sprint has a roll-up (the closed sprint can't take new tasks).
    tid, slug = conn.execute("SELECT id, slug FROM tasks WHERE project = ? AND sprint = "
                             "'Foundations' ORDER BY slug LIMIT 1", (PROJECT,)).fetchone()
    db.log_event(conn, PROJECT, "merge", tid, {
        "branch": "pm/" + slug, "base": "main", "merge_sha": "a1b2c3d4e5f6",
        "tests": {"returncode": 0}})
    milestones.add_milestone(conn, PROJECT, MILESTONE, goal="The pages ship")
    milestones.set_sprint_milestone(conn, PROJECT, SPRINT, MILESTONE)
    conn.commit()
    f["s11"] = {"leaf_bugs": ["Logo overlaps the menu", "Sheet title clipped at 390"],
                "resolved_bugs": ["Old bug, fixed"],
                "parents": ["Fix the QA bugs of the batch", "Fix the old QA bugs"]}
    return f


# Every Settings button row: the primary (or the confirming danger button
# of a confirm row) must be the last button of its row, left to right.
BUTTON_ROWS_JS = r"""(() => {
  const shown = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && !el.closest('[hidden]'); };
  const out = [];
  const rows = new Set();
  document.querySelectorAll('#settings-view button.primary, #settings-view .model-confirm button.danger,'
                            + ' #settings-view .ms-confirm button.danger').forEach(b => {
    if (shown(b)) rows.add(b.closest('.model-confirm, .ms-confirm') || b.parentElement); });
  rows.forEach(row => {
    const btns = [...row.querySelectorAll(':scope > button, :scope > .ms-actions > button')].filter(shown);
    const vis = btns.slice().sort((a, b) => { const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
      return Math.abs(ra.top - rb.top) > 4 ? ra.top - rb.top : ra.left - rb.left; });
    out.push({row: (row.className || row.tagName).toString(),
              dom: btns.map(b => b.textContent.trim()),
              visual: vis.map(b => b.textContent.trim()),
              confirm: vis.filter(b => b.matches('.primary, .model-confirm .danger, .ms-confirm .danger'))
                          .map(b => b.textContent.trim())});
  });
  return out;
})()"""


def button_rows(h):
    return h.js(BUTTON_ROWS_JS)


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-matrix", action="store_true")
    ap.add_argument("--s11", action="store_true",
                    help="Sprint 11: seed_s11 and the Inbox, Milestones and Server pages too")
    args = ap.parse_args(argv)
    out = pathlib.Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    if bs.find_chrome() is None:
        print(bs.chrome_missing_message(), file=sys.stderr)
        return 2
    results = {}
    with Harness(out=out, log=print, extra_seed=seed_s11 if args.s11 else seed_s10) as h:
        results["mounted"] = h.mounted
        if not args.no_matrix:
            rows = probe_matrix(h, pages=PAGES + S10_PAGES + (S11_PAGES if args.s11 else ()))
            for r in rows:
                r["problems"] = layout_problems(r["layout"], r["width"])
                print("%-10s %-5s %-5s %s %s" % (
                    r["page"], r["width"], r["theme"],
                    "FAIL" if r["problems"] or r["errors"] else "ok",
                    "; ".join(r["problems"]) + (" errors=%s" % r["errors"]
                                                if r["errors"] else "")))
            results["matrix"] = rows
        results["contrast"] = contrast_check()
        results["auto_refresh"] = probe_auto_refresh(h)
        results["plugin_cmd"] = run_plugin_command(h)
    (out / "results.json").write_text(json.dumps(results, indent=1,
                                                 default=str))
    print("wrote %s" % (out / "results.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
