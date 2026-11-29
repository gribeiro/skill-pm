"""Sprint 14 board QA (qa-s14-board): the seed and helpers shared by
tests/qa/test_board_s14.py and the probes.

``seed_s14`` = Sprint 13's board seed (``s13_board_lib.seed_s13``: the demo
project with milestones and the example plugin ``hello`` enabled, ``fleet``
with 6 milestones and 40 sprints, ``dups``) plus a QA plugin ``qa-panels``
(enabled) that adds what other modules add around the board: a chip on every
card (``qa-field``), a panel on the sprint strip (``.qa-strip-panel``), a
panel above the lanes (``.qa-main-panel``) and a button in the header row
(``#qa-head-btn``). Simple view must hide all of them.

The board server listens on its own fixed port, ``PORT`` (8937; the other
QA workers use other ports and the live board is on 8765), on the temp DB.

Everything lives in the harness's temp dir; the real DB, PM_HOME and the
board on 8765 are never opened.
"""

import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as s12  # noqa: E402
import s13_board_lib as s13  # noqa: E402

PORT = 8937
P = qa.PROJECT
# (name, width, height, scale, mobile/touch)
SIZES = {"390": (390, 844, 2, True), "768": (768, 1024, 1, True),
         "1024": (1024, 768, 1, False), "1440": (1440, 900, 1, False),
         "1920": (1920, 1080, 1, False)}
WIDTHS = ("390", "768", "1024", "1440", "1920")

PANELS_MANIFEST = {
    "manifest": 1, "name": "qa-panels", "version": "1.0.0",
    "description": "QA: a card chip, a strip panel, a main panel, a header button.",
    "pm": ">=0.2.0", "api": 1, "entry": "plugin.py",
    "provides": {"static": ["panels.js"]},
}
PANELS_PY = '"""QA panels plugin."""\n\n\ndef setup(api):\n    pass\n'
PANELS_JS = r'''// QA panels plugin: the extras other modules put around the board.
export function mount(board) {
  board.cardChip(function (task) { return {text: "qa-field", title: "QA plugin card field"}; });
  board.sprintStrip(function (sprint) {
    var strip = document.getElementById("sprint-strip");
    if (!strip) return;
    var p = strip.querySelector(".qa-strip-panel");
    if (!p) { p = board.el("div", "qa-strip-panel", ""); strip.append(p); }
    p.textContent = "QA strip panel: " + (sprint ? sprint.name : "none");
  });
  board.onRender(function () {
    var wrap = document.querySelector("main .wrap"), lay = document.querySelector("main .board-layout");
    if (wrap && lay && !wrap.querySelector(".qa-main-panel")) {
      var s = board.el("section", "qa-main-panel", "QA main panel above the lanes");
      wrap.insertBefore(s, lay);
    }
    var bar = document.querySelector("header.top .bar");
    if (bar && !document.getElementById("qa-head-btn")) {
      var b = board.el("button", "toggle", "QA extra");
      b.id = "qa-head-btn";
      b.type = "button";
      var at = document.getElementById("live");
      if (at && at.parentNode === bar) bar.insertBefore(b, at); else bar.append(b);
    }
  });
}
'''


def install_panels(home):
    root = pathlib.Path(home) / "plugins" / "qa-panels"
    (root / "static").mkdir(parents=True)
    (root / "pm-plugin.json").write_text(json.dumps(PANELS_MANIFEST, indent=2))
    (root / "plugin.py").write_text(PANELS_PY)
    (root / "static" / "panels.js").write_text(PANELS_JS)
    return root


def seed_s14(conn, tmp, repo):
    import os
    from pmtool.plugins import manifest as manifest_mod
    from pmtool.plugins import state as state_mod
    f = s13.seed_s13(conn, tmp, repo)
    root = install_panels(os.environ["PM_HOME"])
    state_mod.enable(conn, manifest_mod.load(str(root), "user"))
    conn.commit()
    return f


class Harness(qa.Harness):
    """board_pages_qa.Harness on ``seed_s14``, its server on ``PORT``, and
    the five widths of this QA (``size``)."""

    def __init__(self, out=None, port=PORT, **kw):
        kw.setdefault("extra_seed", seed_s14)
        kw.setdefault("fake_assistant", True)
        super().__init__(out=out, **kw)
        self.port = port

    def _start(self):
        from pmtool import server
        orig = server.BoardServer
        port = self.port

        def fixed(host, _port, *a, **kw):
            return orig(host, port, *a, **kw)
        server.BoardServer = fixed
        try:
            super()._start()
        finally:
            server.BoardServer = orig

    def size(self, width, theme="light"):
        w, hgt, scale, touch = SIZES[str(width)]
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=hgt,
                      deviceScaleFactor=scale, mobile=str(width) == "390")
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch,
                      maxTouchPoints=5 if touch else 1)
        self.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme}])
        self.width, self.theme, self.mobile = None, theme, touch
        self.touch = touch

    def open(self, width="1440", theme="light", path="/", project=P):
        self.size(width, theme)
        self.goto(path, project=project)
        self.wait("!!document.querySelector('#board .card') || location.pathname !== '/'", what="cards")
        # The plugins mount after the first render, and a plugin's
        # board.onRender runs only at the board's next render
        # (qa-bug-plugin-render-hook-waits-for-next-render, found by
        # qa-s18-report): on a board that renders once, qa-panels' panel and
        # header button come only with the next refetch, 15-35 s later. The
        # old 4 s wait gave up silently, so test_every_width_and_theme now
        # and then compared a board drawn before the plugin's parts with one
        # drawn after. When qa-panels is mounted, render the board by hand
        # (core.js ui.render, as tests/test_insights_page.py does) until its
        # parts are in, then let the header row settle (nav-room.js lets
        # items give way once the button is in). The bug's own test is
        # test_board_s14.PluginRenderHook, which never renders by hand.
        if path == "/":
            if self.qa_panels_mounted():
                self.wait_qa_panels()
            self.settle_header()
        time.sleep(0.5)

    QA_PARTS_JS = ("(!!document.querySelector('.qa-main-panel') || !document.querySelector('main .board-layout'))"
                   " && (!!document.getElementById('qa-head-btn') || !document.querySelector('header.top .bar'))")

    def wait_qa_panels(self, timeout=20.0):
        """qa-panels' parts in, each where its anchor is (the panel needs
        the lanes, the button the header row: PANELS_JS's onRender)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.js(self.QA_PARTS_JS):
                return
            self.js("import('/core.js').then(m => m.ui.render()), 1")
            time.sleep(0.5)
        raise qa.QAError("timed out waiting for qa-panels panel and header button")

    def qa_panels_mounted(self):
        status, val = self.api("GET", "/api/plugins")
        rows = val.get("plugins", []) if status == 200 and isinstance(val, dict) else []
        return any(p.get("name") == "qa-panels" and p.get("status") == "mounted" for p in rows)

    def settle_header(self, timeout=5.0):
        """Until the header row's shown items and their give-way marks read
        the same twice in a row, 0.3 s apart."""
        sig = ("(() => { const b = document.querySelector('header.top .bar'); if (!b) return '';"
               " return [...b.querySelectorAll('*')].filter(n => n.getClientRects().length)"
               ".map(n => (n.id || n.tagName) + (n.dataset.room || '')).join(','); })()")
        end = time.monotonic() + timeout
        last = self.js(sig)
        while time.monotonic() < end:
            time.sleep(0.3)
            now = self.js(sig)
            if now == last:
                return
            last = now


def harness(out, **kw):
    return Harness(out=out, **kw)


# ---------------------------------------------------------------- Simple view

# What Simple view leaves on screen, and what it must not.
STATE_JS = r"""(() => {
  const shown = n => !!n && n.isConnected && n.getClientRects().length > 0 && getComputedStyle(n).visibility !== 'hidden';
  const sig = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') +
    (typeof n.className === 'string' && n.className.trim() ? '.' + n.className.trim().split(/\s+/).filter(c => !/^(is-|has-|focus|drop)/.test(c)).join('.') : '');
  const vw = document.documentElement.clientWidth;
  const cardParts = c => {
    const out = [];
    [...c.children].forEach(k => {
      if (!shown(k)) return;
      if (k.classList.contains('head') || k.classList.contains('meta')) {
        [...k.children].forEach(g => { if (shown(g)) out.push(k.className.split(' ')[0] + '>' + sig(g).replace(/\[.*$/, '')); });
      } else out.push(sig(k));
    });
    const before = getComputedStyle(c, '::before').content;
    if (before && before !== 'none' && before !== 'normal' && before !== '""') out.push('::before ' + before.slice(0, 20));
    return out;
  };
  const cards = [...document.querySelectorAll('#board .card')].filter(shown);
  const buttons = ['simple-toggle', 'simple-head'].map(id => { const b = document.getElementById(id); if (!b) return {id: id, missing: true};
    const r = b.getBoundingClientRect();
    return {id: id, shown: shown(b), pressed: b.getAttribute('aria-pressed'), text: b.textContent.trim(),
            rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]}; });
  const kids = sel => { const p = document.querySelector(sel); return p ? [...p.children].filter(shown).map(sig) : null; };
  // Shown things past the right edge that no scroller of theirs clips.
  const clipped = el => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p); if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return true; } return false; };
  const off = [...document.querySelectorAll('header.top *, main *')].filter(n => {
    if (!shown(n) || n.closest('svg')) return false; const r = n.getBoundingClientRect();
    return r.width > 0 && (r.right > vw + 1 || r.left < -1) && !clipped(n); }).slice(0, 8).map(n => sig(n) + ' ' + Math.round(n.getBoundingClientRect().left) + '..' + Math.round(n.getBoundingClientRect().right));
  return {on: document.documentElement.hasAttribute('data-simple'), buttons: buttons,
          cards: cards.length, parts: [...new Set(cards.flatMap(cardParts))].sort(),
          titles: cards.map(c => (c.querySelector('h3') || c).textContent.trim()).slice(0, 400),
          bar: kids('header.top .bar'), row: kids('#filter-row'), wrap: kids('main .wrap'), layout: kids('main .board-layout'),
          strip: kids('#sprint-strip'), headerKids: kids('header.top'),
          rail: shown(document.getElementById('activity')),
          panels: {strip: shown(document.querySelector('.qa-strip-panel')), main: shown(document.querySelector('.qa-main-panel')),
                   head: shown(document.getElementById('qa-head-btn')),
                   navLink: shown(document.querySelector('a.plugin-nav')), navRow: shown(document.querySelector('a.plugin-nav-row')),
                   chip: [...document.querySelectorAll('#board .card')].some(c => [...c.querySelectorAll('*')].some(n => shown(n) && /^(qa-field|hello)$/.test(n.textContent.trim())))},
          board: Object.fromEntries([...document.getElementById('board').attributes].map(a => [a.name, a.value])),
          vw: vw, scrollW: document.documentElement.scrollWidth, bodyW: document.body.scrollWidth, off: off,
          focus: document.activeElement ? sig(document.activeElement) : null,
          focusShown: shown(document.activeElement)};
})()"""

# Card parts Simple view keeps (css/660-simple-view.css): the title, the
# priority, the sprint, the labels; and the grip, Move and the bulk box.
KEEP = {"head>h3", "head>span.pri", "meta>span.labels", "meta>span.sprint-tag", "meta>button.move",
        "meta>span.drag-handle", "head>input.bulk-pick", "head>label.bulk-pick"}


def state(h):
    return h.js(STATE_JS)


def part_ok(p):
    if p in KEEP:
        return True
    base = p.split(".")[0] if p.startswith(("head>", "meta>")) else p
    return any(p.startswith(k) for k in KEEP) or base in ("head>h3",)


def extra_parts(st):
    """Card parts shown in Simple view that are not title, priority, sprint,
    labels (or the grip, Move, the bulk box)."""
    return [p for p in st["parts"] if not part_ok(p)]


def shown_toggle(st):
    return [b for b in st["buttons"] if b.get("shown")]


def overflow(st):
    probs = []
    if st["scrollW"] > st["vw"] + 1:
        probs.append("page %d px wide on a %d px screen" % (st["scrollW"], st["vw"]))
    if st["off"]:
        probs.append("past the edge: %r" % st["off"])
    return probs


def display(h):
    """display.js's live options (getDisplay())."""
    return h.js("import('/display.js').then(m => m.getDisplay())")


def stored(h, project=P):
    """The stored board.display and board.simple of ``project`` (merged
    prefs) and the project's own."""
    st, body = h.api("GET", "/api/prefs?project=" + project)
    prefs = (body or {}).get("prefs", {}) if st == 200 else {}
    return {"display": prefs.get("board.display"), "simple": prefs.get("board.simple")}


def put_pref(h, key, value, project=P):
    body = ({"scope": "project", "project": project, "key": key, "value": value} if project
            else {"scope": "global", "key": key, "value": value})
    return h.api("PUT", "/api/prefs", body)


def clear_prefs(h, project=P):
    for k in ("board.display", "board.simple", "board.view"):
        put_pref(h, k, None, project)
        put_pref(h, k, None, None)
    h.js("(() => { try { Object.keys(localStorage).filter(k => /display|simple|view/.test(k)).forEach(k => localStorage.removeItem(k)); } catch (e) {} })()")


def toggle_by_click(h):
    """Click the Simple view button that shows (on a phone the search row's
    is in the Filters disclosure: opened first when needed)."""
    st = state(h)
    vis = shown_toggle(st)
    if not vis and h.exists("#filters-toggle") and h.attr("#filters-toggle", "aria-expanded") != "true":
        h.click("#filters-toggle")
        time.sleep(0.3)
        vis = shown_toggle(state(h))
    if not vis:
        raise qa.QAError("no Simple view button shows: %r" % st["buttons"])
    h.click("#" + vis[0]["id"])
    time.sleep(0.5)
    return vis[0]["id"]


def toggle_by_key(h):
    h.js("document.activeElement && document.activeElement.blur()")
    h.key("m")
    time.sleep(0.5)


def run_command(h, text, click_first=False):
    """Ctrl+K, type ``text``, Enter on the highlighted row (or, with
    ``click_first``, a click on the first row: Enter can run a recently
    used command that still matches instead of the top match,
    qa-bug-cmdk-enter-runs-recent-not-top-match). Returns the rows the menu
    listed; ``h.last_active`` is the highlighted row's label."""
    h.key("k", "ctrl")
    h.wait("document.getElementById('cmdk').open", what="command menu")
    h.type(text)
    time.sleep(0.4)
    rows = h.js("[...document.querySelectorAll('#cmdk .cmdk-item .cmdk-label')].map(n => n.textContent)")
    h.last_active = h.js("(document.querySelector('#cmdk .cmdk-item[aria-selected=true] .cmdk-label') || {}).textContent || null")
    if click_first:
        h.click("#cmdk .cmdk-item")
    else:
        s12.press_enter(h)
    time.sleep(0.6)
    return rows


def close_filters(h):
    if h.exists("#filters-toggle") and h.attr("#filters-toggle", "aria-expanded") == "true":
        h.js("document.getElementById('filters-toggle').click()")
        time.sleep(0.3)


def ax_name(h, sel):
    """Chrome's accessible name and role of the element ``sel``."""
    nid = h.cdp.call("DOM.getDocument", depth=0)["root"]["nodeId"]
    try:
        n = h.cdp.call("DOM.querySelector", nodeId=nid, selector=sel)["nodeId"]
    except Exception:  # noqa: BLE001
        return None
    if not n:
        return None
    ax = h.cdp.call("Accessibility.getPartialAXTree", nodeId=n, fetchRelatives=False).get("nodes", [])
    if not ax:
        return None
    a = ax[0]
    props = {p["name"]: p.get("value", {}).get("value") for p in a.get("properties", [])}
    return {"role": (a.get("role") or {}).get("value"), "name": (a.get("name") or {}).get("value"),
            "ignored": a.get("ignored", False), "pressed": props.get("pressed"),
            "keyshortcuts": props.get("keyshortcuts")}


def shot_small(h, name, height=720, max_w=960):
    """The top of the window, at most ``max_w`` px wide in the file (wider
    windows scaled down; a phone's 2x screen at 1x), so committed PNGs stay
    small."""
    import base64
    r = h.js("[innerWidth, innerHeight, scrollX, scrollY, devicePixelRatio]")
    w, vh, sx, sy, dpr = r
    scale = min(1.0, float(max_w) / w) / (dpr or 1)
    clip = {"x": sx, "y": sy, "width": w, "height": min(vh, height), "scale": scale}
    data = h.cdp.call("Page.captureScreenshot", format="png", fromSurface=True, clip=clip)["data"]
    dest = h.out / ("%s.png" % name)
    dest.write_bytes(base64.b64decode(data))
    return dest


def open_first_task(h):
    """Open the sheet of the first card in view (its title button)."""
    sel = h.js("""(() => { const t = [...document.querySelectorAll('#board .card .card-title')].find(n => n.getClientRects().length);
      return t ? t.closest('.card').dataset.id : null; })()""")
    if not sel:
        raise qa.QAError("no card in view")
    h.js("document.querySelector(%s).click()" % json.dumps('article.card[data-id="%s"] .card-title' % sel))
    h.wait("document.getElementById('detail').open", what="sheet")
    time.sleep(0.4)
    return sel


# ---------------------------------------------------------------- planner mode

def plan_goal(h, sprint, tasks, project=P, timeout=60):
    """request-planner-mode's main case on the temp DB: ``pm request add``
    with a big goal (tests/fake_assistant.py's [goal]), then the PM's steps
    from SKILL.md (ack, sprint add, task add --sprint --request --dep
    --label from-user, reply, close --status planned --sprint). Returns the
    id. ``--request`` ties each task to the request: since fixes-s14
    (5696e5a, 8e5e84c) a plan without it is refused."""
    r = qa.run_pm(h, project, "request", "add", "Make the board work offline [goal]")
    rid = (r.get("request") or r).get("id")
    end = time.monotonic() + timeout
    v = None
    races = 0
    while time.monotonic() < end:
        try:
            v = qa.run_pm(h, project, "request", "show", str(rid))
        except qa.QAError as e:
            # pm request show and the assistant's runner both write
            # requests/<p>/<id>.json through the same "<id>.json.tmp":
            # one can rename the other's temp file away
            # (qa-bug-request-state-tmp-file-race). Read again.
            if ".json.tmp" not in str(e):
                raise
            races += 1
            h.notes.append(("request state tmp race", str(e)[-200:]))
            time.sleep(0.3)
            continue
        if v.get("phase") == "done" and v.get("goal") and not (v.get("request") or {}).get("pid"):
            break
        time.sleep(0.5)
    else:
        raise qa.QAError("the goal request didn't settle: %r" % (v,))
    qa.run_pm(h, project, "request", "ack", str(rid), "Planning this.")
    qa.run_pm(h, project, "sprint", "add", sprint, "--goal", "Offline mode")
    prev = None
    for slug, title in tasks:
        argv = ["task", "add", slug, title, "--sprint", sprint, "--request", str(rid),
                "--label", "from-user", "--detail", "Build it. Done when the test passes."]
        if prev:
            argv += ["--dep", prev]
        qa.run_pm(h, project, *argv)
        prev = slug
    qa.run_pm(h, project, "request", "reply", str(rid), "Planned it.")
    qa.run_pm(h, project, "request", "close", str(rid), "--status", "planned", "--sprint", sprint)
    return rid


# ---------------------------------------------------------------- probes

def main(argv):
    """python3 scripts/qa/s14_board_lib.py OUTDIR py:FILE [py:FILE...]:
    exec each FILE with ``h`` (the Harness on seed_s14), ``qa``, ``lib``
    (this module), ``s12``, ``s13``, ``json`` and ``time``."""
    if len(argv) < 2:
        print(main.__doc__)
        return 2
    out = pathlib.Path(argv[0]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with harness(out) as h:
        h.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=s12.WRITES_JS)
        for what in argv[1:]:
            kind, _, rest = what.partition(":")
            if kind != "py":
                print("unknown:", what)
                continue
            code = pathlib.Path(rest).read_text()
            exec(compile(code, rest, "exec"), {"h": h, "qa": qa, "lib": sys.modules[__name__], "s12": s12,
                                               "s13": s13, "json": json, "time": time})
        print("errors:", h.errors())
        for n in h.notes:
            print("note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
