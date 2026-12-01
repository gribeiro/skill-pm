#!/usr/bin/env python3
"""Sprint 18 design QA (qa-s18-design): the seed, surfaces, in-page probes
and header sweep shared by tests/qa/test_board_s18.py.

What it adds to Sprint 15's harness (s15_board_lib.Harness: temp HOME,
PM_HOME, PM_DB, PM_SECRETS=file, a free port, the real-store guard, Chrome
closed at exit; Sprint 14's seed with the hello and qa-panels plugins):

- ``seed_s18``: the surfaces' data (scripts/surface_shots.py's seed_more: a
  roadmap mid-dialogue, a request waiting on the PM, Triage items, kb
  entries with attempts, Insights history, the ``empty`` project), the
  Sprint 19 squad thread on ``web`` (you, the PM and the lead wrote, the
  lead asks a question), and two header projects: ``LONG`` (a long project,
  squad and sprint name, three-digit Needs you / Inbox / Triage / Requests
  counts) and ``solo`` (no Triage items, no requests: without the optional
  items).
- ``SURFACES``: every surface the design pass touched, each a function that
  opens it with real keys and clicks.
- ``PROBE_JS``: horizontal overflow, ellipses that cut a word, " · " in the
  page text, the page head's rule, uppercase-transformed text.
- keyboard reach (``tab_walk``: real Tab presses through every focusable),
  visible focus, and accessible names from Chrome's AX tree (``ax_names``).
- ``header_state``: the header row at one width, for the sweep.
- ``old_board``: a board server of an older commit (``git archive``) in a
  subprocess on a temp DB, to diff accessible names against.

CLI:
    python3 scripts/qa/s18_board_lib.py tests [--shots DIR] [--results DIR] [unittest args]
        tests/qa/test_board_s18.py with PM_BROWSER_TESTS=1 (QA_SHOTS_DIR=DIR
        with --shots, QA_RESULTS_DIR for s18-results.json with --results).
    python3 scripts/qa/s18_board_lib.py table RESULTS.json
        the report's surface x width x mode table from a test run's
        results (QA_SHOTS_DIR/s18-results.json).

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
import tarfile
import tempfile
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import board_pages_qa as qa  # noqa: E402
import s14_board_lib as s14  # noqa: E402
import s15_board_lib as s15  # noqa: E402

bs = qa.bs
P = qa.PROJECT                     # demo
EMPTY = "empty"
SOLO = "solo"
LONG = "a-project-with-a-name-long-enough-to-crowd-the-header"
LONG_SPRINT = "Sprint 19: a sprint whose name is long enough to need an ellipsis"
LONG_SQUAD = "frontend-and-design-system"
WIDTHS = {"390": (390, 844, 2, True), "1024": (1024, 768, 1, False), "1440": (1440, 900, 1, False)}
MODES = ("light", "dark")
# At least six themes, Gruvbox and Gloaming among them: the default, two the
# brief names, and three that change fonts, sizes or corners the most.
THEMES = ("default", "gruvbox", "gloaming", "greenbar", "foolscap", "sightline")
QUESTION = {"questions": [{"header": "Footer", "question": "Keep the old footer links?",
                           "options": [{"label": "Keep", "description": "as they are"},
                                       {"label": "Drop"}]}]}
SHOTS = ROOT / "docs" / "qa" / "shots" / "s18"


def shots_dir():
    return s15.shots_dir("pm-qa-s18-design")


# ---------------------------------------------------------------- seed

def _load_surface_shots():
    import importlib.util
    spec = importlib.util.spec_from_file_location("surface_shots_s18", ROOT / "scripts" / "surface_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def add_counts(conn, project, sprint, waiting=0, triage=0, requests=0):
    """Three-digit header counts (as board_qa.add_counts): ``waiting``
    tasks in review owned by you, ``triage`` new items, ``requests`` failed
    requests."""
    from pmtool import db, requests_store, triage as tri
    for i in range(waiting):
        slug = "qa-wait-%03d" % i
        db.add_task(conn, project, slug, "Review waiting %d" % i, priority="P2", owner="you", sprint=sprint)
        db.update_task(conn, project, slug, status="in_progress")
        db.update_task(conn, project, slug, status="review")
    for i in range(triage):
        tri.add_item(conn, project, "Finding %d" % i, "Seen while testing %d" % i, source="worker")
    for i in range(requests):
        r = requests_store.add_request(conn, project, "Please look at thing %d" % i)
        requests_store.add_message(conn, project, r["id"], json.dumps(
            {"kind": "failed", "error": "QA: no assistant here"}), "assistant")


def seed_s18(conn, tmp, repo):
    from pmtool import db, squads, squad_messages as sm
    f = s14.seed_s14(conn, tmp, repo)
    _load_surface_shots().seed_more(conn, P)
    # The Sprint 19 squad thread (squad-msg-board).
    sm.say(conn, P, "web", "Do the nav before the footer.", by=sm.YOU)
    sm.say(conn, P, "web", "The user wants this sprint closed by Friday.", by=sm.PM)
    sm.mark_read(conn, P, "web", sm.LEAD)
    sm.say(conn, P, "web", "OK: nav first, footer after. I will move the footer work to the next sprint "
           "and keep the old links until the user decides.", by=sm.LEAD)
    sm.ask(conn, P, "web", QUESTION)
    sm.say(conn, P, "core", "Keep the CLI output stable.", by=sm.PM)
    # Worst case for the header: long names, three-digit counts.
    db.upsert_project(conn, LONG, goal="Worst-case header: long names and three-digit counts", base="main")
    db.add_sprint(conn, LONG, LONG_SPRINT, goal="Every count past 100")
    db.start_sprint(conn, LONG, LONG_SPRINT)
    squads.add_squad(conn, LONG, LONG_SQUAD, goal="A squad with a long name", scope=["web/"])
    for i in range(6):
        db.add_task(conn, LONG, "long-%d" % i, "A task of the long project number %d" % i, sprint=LONG_SPRINT,
                    squad=LONG_SQUAD if i % 2 else None)
    add_counts(conn, LONG, LONG_SPRINT, waiting=120, triage=110, requests=112)
    # Without the optional items: no Triage items, no requests.
    db.upsert_project(conn, SOLO, goal="A small project", base="main")
    db.add_sprint(conn, SOLO, "S1", goal="")
    db.start_sprint(conn, SOLO, "S1")
    squads.add_squad(conn, SOLO, "web", goal="Front end", scope=["web/"])
    for i, st in enumerate(("backlog", "in_progress", "review")):
        db.add_task(conn, SOLO, "solo-%d" % i, "Solo task %d" % i, sprint="S1", squad="web" if i else None)
        if st != "backlog":
            db.update_task(conn, SOLO, "solo-%d" % i, status=st)
    conn.commit()
    f["s18"] = True
    return f


class Harness(s15.Harness):
    """s15_board_lib.Harness on ``seed_s18``."""

    def __init__(self, out=None, **kw):
        kw.setdefault("extra_seed", seed_s18)
        super().__init__(out=out or shots_dir(), **kw)

    def size_px(self, w, hgt=900, touch=False, mobile=None, scheme=None):
        mobile = touch and w <= 640 if mobile is None else mobile
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=int(w), height=int(hgt),
                      deviceScaleFactor=1, mobile=bool(mobile))
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=bool(touch), maxTouchPoints=5 if touch else 1)
        if scheme:
            self.os_scheme(scheme)
        self.width, self.mobile, self.touch = None, bool(touch), bool(touch)

    def size_name(self, name, scheme="light"):
        w, hgt, scale, touch = WIDTHS[str(name)]
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=hgt, deviceScaleFactor=scale,
                      mobile=touch)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)
        self.os_scheme(scheme)
        self.width, self.mobile, self.touch = None, touch, touch

    def nav(self, path, project=P, ready=None, timeout=12, quick=False):
        """Navigate to ``path`` (a ``#hash`` kept after the query), wait for
        ``ready``. ``quick``: loaded and fonts in, not the DOM settling (a
        ticking clock keeps a board changing)."""
        p, _, frag = path.partition("#")
        url = self.base + p + ("&" if "?" in p else "?") + urllib.parse.urlencode({"project": project})
        if frag:
            url += "#" + frag
        self.cdp.call("Page.navigate", url=url)
        if quick:
            time.sleep(0.2)
            self.wait("document.readyState === 'complete' && document.fonts.status === 'loaded'", timeout=15,
                      what="load")
        else:
            self.wait_rendered()
        if ready:
            self.wait(ready, timeout=timeout, what=ready)
        time.sleep(0.35)

    def real_key(self, key, code, vk, mods=0, text=None):
        base = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
                "modifiers": mods}
        down = dict(base, type="keyDown" if text else "rawKeyDown")
        if text:
            down["text"] = text
            down["unmodifiedText"] = text
        self.cdp.call("Input.dispatchKeyEvent", **down)
        self.cdp.call("Input.dispatchKeyEvent", **dict(base, type="keyUp"))

    def tab(self, shift=False):
        self.real_key("Tab", "Tab", 9, mods=8 if shift else 0)

    def shot_small(self, name, height=640, max_w=480):
        """A small PNG of the window's top; a screenshot that times out (a
        throttled machine) is noted, not an error: the probes are the test."""
        try:
            return self.shot_top(name, height=height, max_w=max_w)
        except (OSError, bs.ShotError) as e:
            self.notes.append(("screenshot failed", name, str(e)[:120]))
            return None


# ---------------------------------------------------------------- surfaces

def blur(h):
    h.js("(() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur();"
         " window.scrollTo(0, 0); return 1; })()")
    time.sleep(0.1)


def _board(h, project=P):
    h.nav("/", project, "!!document.querySelector('#board .card')")


def _empty(h):
    h.nav("/", EMPTY, "!!document.querySelector('.board-invite')")


def _band(h):
    _board(h)
    h.js("window.scrollTo(0, 900), 1")
    time.sleep(0.5)


def _sheet(h):
    _board(h)
    sel = h.js("""(() => { const t = [...document.querySelectorAll('#board .card .card-title')]
      .find(n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.top > 0 && r.bottom < innerHeight; });
      return t ? 'article.card[data-id="' + t.closest('.card').dataset.id + '"] .card-title' : null; })()""")
    if not sel:
        raise qa.QAError("no card title in view")
    h.click(sel)
    h.wait("document.getElementById('detail').open", what="task sheet")
    time.sleep(0.4)


def _shortcuts(h):
    _board(h)
    blur(h)
    h.real_key("?", "Slash", 191, mods=8, text="?")
    h.wait("document.getElementById('shortcuts') && document.getElementById('shortcuts').open", what="shortcuts")
    time.sleep(0.4)


def _cmdk(h):
    _board(h)
    blur(h)
    h.real_key("k", "KeyK", 75, mods=2)
    h.wait("document.getElementById('cmdk').open", what="command menu")
    time.sleep(0.4)


def _ask(h):
    _board(h)
    blur(h)
    h.real_key("c", "KeyC", 67, text="c")
    h.wait("(() => { const d = document.getElementById('ask'); return !!d && d.open; })()", what="Ask the PM")
    time.sleep(0.5)


def requests_by_command(h):
    """Ctrl+K, "Show requests to the PM", Enter; whether the panel shows."""
    _cmdk(h)
    h.type("Show requests to the PM")
    time.sleep(0.4)
    h.real_key("Enter", "Enter", 13, text="\r")
    time.sleep(0.8)
    return h.js("""(() => { const p = document.getElementById('requests-panel'), a = document.activeElement;
      return { open: !!p && !p.hidden, drawn: !!p && p.getClientRects().length > 0,
               focus: a ? a.tagName.toLowerCase() + (a.id ? '#' + a.id : '') + ' "' + a.textContent.trim().slice(0, 30) + '"' : null,
               focusDrawn: !!a && a.getClientRects().length > 0,
               ask: !!document.querySelector('dialog#ask[open]') }; })()""")


def _requests(h):
    """The Requests panel through the command menu: Ctrl+K, type, Enter.
    On a phone the requests are on the Ask the PM button (direction.md,
    Header): its box is measured there (the command's own behaviour on a
    phone is test_requests_command_on_a_phone's)."""
    if h.js("innerWidth <= 640"):
        _board(h)
        h.click("#new-task-fab")
        h.wait("(() => { const d = document.getElementById('ask'); return !!d && d.open; })()", what="Ask the PM")
        time.sleep(0.5)
        return
    _cmdk(h)
    h.type("Show requests to the PM")
    time.sleep(0.4)
    h.real_key("Enter", "Enter", 13, text="\r")
    h.wait("(() => { const p = document.getElementById('requests-panel'); return !!p && !p.hidden &&"
           " p.getClientRects().length > 0 && !!p.querySelector('.req-wait'); })()", what="Requests panel")
    time.sleep(0.5)


def _thread(h):
    h.nav("/squads", P, "!!document.querySelector('.squad-card[data-squad=\"web\"] .sq-card-btn')")
    h.click('.squad-card[data-squad="web"] .sq-card-btn')
    h.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')",
           what="squad thread")
    time.sleep(0.5)


def _gallery(h):
    h.nav("/settings/board", P, "!!document.querySelector('.tg-card')")
    h.js("(() => { const g = document.querySelector('.tg-field') || document.querySelector('.tg-card');"
         " g.scrollIntoView({block: 'start'}); return 1; })()")
    time.sleep(0.6)


def _path(path, ready, project=P):
    def go(h):
        h.nav(path, project, ready)
    return go


# (name, title, open, focus scope or None, is a page with a page head)
SURFACES = [
    ("board", "Board", _board, None, False),
    ("board-empty", "Board, empty project", _empty, None, False),
    ("band-pinned", "Board, sprint band pinned while the lanes scroll", _band, None, False),
    ("sheet", "Task sheet", _sheet, "#detail", False),
    ("shortcuts", "Shortcuts dialog", _shortcuts, "#shortcuts", False),
    ("cmdk", "Command menu", _cmdk, "#cmdk", False),
    ("inbox", "Inbox", _path("/inbox", "!!document.querySelector('.inbox-row')"), None, True),
    ("triage", "Triage", _path("/triage", "!!document.querySelector('.triage-pick')"), None, True),
    ("kb", "Knowledge list", _path("/kb", "!!document.querySelector('.kb-row-title')"), None, True),
    ("kb-entry", "Knowledge entry", _path("/kb#entry=flaky-browser-test",
                                          "document.querySelectorAll('.kb-attempt').length > 0"), None, True),
    ("settings", "Settings", _path("/settings/board", "!!document.querySelector('.settings-section:not([hidden])')"),
     None, True),
    ("gallery", "Theme gallery", _gallery, None, True),
    ("roadmap", "Roadmap", _path("/roadmap", "document.body.innerText.includes('Phone layout polish')"), None, True),
    ("requests", "Requests panel and request wait lines", _requests, "#requests-panel", False),
    ("ask", "Ask the PM (its list and wait lines)", _ask, "#ask", False),
    ("squads", "Squads", _path("/squads", "!!document.querySelector('.squad-card')"), None, True),
    ("thread", "Squad thread (Sprint 19)", _thread, "#sq-thread", False),
    # the rebuilt page (insights-page-2, b4f89bf): no charts panel any more;
    # ready when the findings section has loaded
    ("insights", "Insights (as it is)", _path("/insights", "!!document.querySelector('.ins-findings .fnd-body')"),
     None, True),
]
SURFACE = {s[0]: s for s in SURFACES}


# ---------------------------------------------------------------- probes

PROBE_JS = r"""(() => {
const vw = document.documentElement.clientWidth, vh = innerHeight;
const shown = n => {
  if (!n || !n.getClientRects().length) return false;
  if (n.closest('[hidden], .sr-only, .skip-link, [aria-hidden=true]')) return false;
  const s = getComputedStyle(n);
  if (s.visibility === 'hidden' || s.display === 'none' || parseFloat(s.opacity) === 0) return false;
  for (let e = n; e; e = e.parentElement) {
    if (e.tagName === 'DIALOG' && !e.open) return false;
    if (e.tagName === 'DETAILS' && !e.open && !n.closest('summary') && e !== n) return false;
  }
  return true;
};
// Drawn on screen (aria-hidden text is still seen: the gallery's clamped
// description is aria-hidden, its full twin is what a reader hears).
const drawn = n => {
  if (!n || !n.getClientRects().length || n.closest('[hidden], .sr-only, .skip-link')) return false;
  const s = getComputedStyle(n);
  if (s.visibility === 'hidden' || s.display === 'none') return false;
  for (let e = n; e; e = e.parentElement) {
    if (e.tagName === 'DIALOG' && !e.open) return false;
    if (parseFloat(getComputedStyle(e).opacity) === 0) return false;
  }
  return true;
};
const desc = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') +
  (typeof n.className === 'string' && n.className.trim() ? '.' + n.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
const clipped = el => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
  const s = getComputedStyle(p); if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return true; } return false; };
// 1. Horizontal overflow: the page, and anything shown past the window's
// edges that no scroller of its own clips.
const top = document.querySelector('dialog[open]');
const scope = [...document.querySelectorAll('header.top *, main *, dialog[open] *, .requests-panel *, #filter-row *')];
const off = scope.filter(n => {
  if (n instanceof SVGElement && n.tagName !== 'svg') return false;
  const r = n.getBoundingClientRect();
  if (!(r.width > 0 && (r.right > vw + 1 || r.left < -1))) return false;
  return shown(n) && !clipped(n);
}).slice(0, 8).map(n => desc(n) + ' ' + Math.round(n.getBoundingClientRect().left) + '..' + Math.round(n.getBoundingClientRect().right));
// 2. Ellipses: CSS (text-overflow, line-clamp) that truncates, and JS ones
// (a text ending in an ellipsis with its full text elsewhere): where the
// cut falls, between two letters of one word or not.
const W = /[\p{L}\p{N}]/u;
const cv = document.createElement('canvas').getContext('2d');
const cuts = [];
function chars(n) {
  const out = [], tw = document.createTreeWalker(n, NodeFilter.SHOW_TEXT);
  for (let t = tw.nextNode(); t && out.length < 600; t = tw.nextNode()) {
    if (t.parentElement && t.parentElement.closest('.sr-only, [hidden]')) continue;
    for (let i = 0; i < t.nodeValue.length && out.length < 600; i++) out.push([t, i]);
  }
  return out;
}
function cutIndex(n, multi) {
  const box = n.getBoundingClientRect(), s = getComputedStyle(n);
  cv.font = s.font; const ell = cv.measureText('…').width;
  const lh = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.3;
  const cs = chars(n), rg = document.createRange();
  let text = '';
  for (let k = 0; k < cs.length; k++) {
    const [t, i] = cs[k]; text += t.nodeValue[i];
    rg.setStart(t, i); rg.setEnd(t, i + 1);
    const r = rg.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    const last = !multi || r.bottom > box.bottom - lh + 1;
    if (r.bottom > box.bottom + 1 || (last && r.right > box.right - ell + 0.5)) {
      return { k: k, text: cs.map(([t2, j]) => t2.nodeValue[j]).join('') };
    }
  }
  return null;
}
const cand = [...document.querySelectorAll('body *')].filter(n =>
  n.firstChild && !(n instanceof SVGElement) && !/^(SELECT|OPTION|INPUT|TEXTAREA|SCRIPT|STYLE|TEMPLATE)$/.test(n.tagName));
for (const n of cand) {
  if (cuts.length >= 30) break;
  const own = [...n.childNodes].some(c => c.nodeType === 3 && c.nodeValue.trim());
  const ends = own && /…\s*$/.test(n.textContent);
  const s = getComputedStyle(n);
  const clamp = s.webkitLineClamp && s.webkitLineClamp !== 'none' && parseInt(s.webkitLineClamp) > 0;
  const line = s.textOverflow === 'ellipsis' && s.overflowX !== 'visible';
  if (!clamp && !line && !ends) continue;
  if (!drawn(n)) continue;
  const over = clamp ? n.scrollHeight > n.clientHeight + 1 : line ? n.scrollWidth > n.clientWidth + 1 : false;
  if (over) {
    const c = cutIndex(n, clamp);
    if (!c) continue;
    const a = c.text[c.k - 1] || '', b = c.text[c.k] || '';
    cuts.push({ where: desc(n), kind: clamp ? 'line-clamp' : 'text-overflow', mid: W.test(a) && W.test(b),
                shown: c.text.slice(Math.max(0, c.k - 24), c.k) + '…', full: c.text.slice(0, 120),
                named: !!(n.title || n.getAttribute('aria-label') || (n.closest('[title]') && n.closest('[title]').title)) });
  } else if (ends) {
    const t = n.textContent.replace(/\s+/g, ' ').trim();
    if (t.length < 12) continue;
    const ref = n.getAttribute('aria-describedby') || (n.closest('[aria-describedby]') || {getAttribute: () => null}).getAttribute('aria-describedby');
    const fullEl = ref ? document.getElementById(ref.split(' ')[0]) : null;
    const full = fullEl ? fullEl.textContent.replace(/\s+/g, ' ').trim() : (n.title || '');
    if (!full || full.length <= t.length - 1) continue;
    const pre = t.slice(0, -1).replace(/[\s,.;:]+$/, '');
    if (!full.startsWith(pre)) continue;
    const a = pre[pre.length - 1] || '', b = full[pre.length] || '';
    cuts.push({ where: desc(n), kind: 'script', mid: W.test(a) && W.test(b), shown: t.slice(-30), full: full.slice(0, 120),
                named: true });
  }
}
// 3. " · " in the page's text (document titles are not page text).
const txt = document.body.innerText + '\n' + document.body.textContent;
const dots = [];
let i = txt.indexOf(' · ');
while (i >= 0 && dots.length < 6) { dots.push(txt.slice(Math.max(0, i - 30), i + 30).replace(/\s+/g, ' ')); i = txt.indexOf(' · ', i + 3); }
// 4. The page head (css/820-page-head.css).
const vis = n => !!n && n.getClientRects().length > 0;
const heads = [...document.querySelectorAll('.page .page-head h2, main .wrap > #crumb #crumb-name')].filter(vis);
let head = null;
if (heads.length) {
  const h = heads[0], bar = document.querySelector('header.top').getBoundingClientRect();
  const cs = getComputedStyle(h), ph = h.closest('.page-head, #crumb');
  const sub = ph && (ph.querySelector('.page-head-sub') || (ph.nextElementSibling && ph.nextElementSibling.id === 'goal' ? ph.nextElementSibling : null));
  head = { n: heads.length, text: h.textContent, size: cs.fontSize, weight: cs.fontWeight, family: cs.fontFamily,
           tracking: cs.letterSpacing, above: Math.round(h.getBoundingClientRect().top - bar.bottom + scrollY),
           sub: vis(sub) ? getComputedStyle(sub).fontSize : null, subColor: vis(sub) ? getComputedStyle(sub).color : null,
           // What sits between the header and the title (when the gap is off).
           between: [...document.querySelectorAll('main *, header.top ~ *')].filter(n => {
             if (!vis(n) || n.contains(h)) return false; const r = n.getBoundingClientRect();
             return r.height > 2 && r.bottom > bar.bottom + 1 && r.top < h.getBoundingClientRect().top - 1; })
             .slice(0, 5).map(n => desc(n) + ' ' + Math.round(n.getBoundingClientRect().height)) };
}
// 5. Text drawn in capitals by CSS (pass 2, A1): read aloud letter by letter.
const caps = [];
const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
for (let t = tw.nextNode(); t && caps.length < 10; t = tw.nextNode()) {
  const n = t.parentElement, v = t.nodeValue.trim();
  if (!n || v.length < 4 || !/[a-z]{3}/.test(v)) continue;
  if (getComputedStyle(n).textTransform === 'uppercase' && shown(n)) caps.push(desc(n) + ' "' + v.slice(0, 30) + '"');
}
// 6. The sprint band while the lanes scroll (pinned under the header).
const band = document.getElementById('sprint-bar'), hdr = document.querySelector('header.top');
let pin = null;
if (band && vis(band) && scrollY > 100) {
  const b = band.getBoundingClientRect(), hb = hdr.getBoundingClientRect();
  pin = { scrollY: Math.round(scrollY), bandTop: Math.round(b.top), bandBottom: Math.round(b.bottom),
          headerBottom: Math.round(hb.bottom), visible: b.bottom > hb.bottom && b.top < innerHeight,
          under: b.top >= hb.bottom - 1, near: b.top - hb.bottom };
}
return { vw: vw, scrollW: document.documentElement.scrollWidth, bodyW: document.body.scrollWidth, off: off,
         cuts: cuts, dots: dots, head: head, caps: caps, pin: pin, dialog: top ? top.id : null,
         theme: document.documentElement.getAttribute('data-theme-name') || 'default',
         mode: document.documentElement.getAttribute('data-theme') || 'system' };
})()"""


def probe(h):
    return h.js(PROBE_JS)


def problems(p):
    """{"overflow": [...], "midword": [...], "dots": [...], "caps": [...]}
    from one PROBE_JS result."""
    out = {"overflow": [], "midword": [], "dots": list(p["dots"]), "caps": list(p["caps"])}
    if p["scrollW"] > p["vw"] + 1:
        out["overflow"].append("page %d px wide in a %d px window" % (p["scrollW"], p["vw"]))
    out["overflow"] += ["past the edge: " + x for x in p["off"]]
    out["midword"] = ["%s (%s): %r of %r" % (c["where"], c["kind"], c["shown"], c["full"]) for c in p["cuts"] if c["mid"]]
    return out


# ---------------------------------------------------------------- keyboard

MARK_JS = r"""((scopeSel) => {
const root = scopeSel ? document.querySelector(scopeSel) : document.body;
document.querySelectorAll('[data-qa-k]').forEach(n => n.removeAttribute('data-qa-k'));
if (!root) return [];
const SEL = 'a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]';
const shown = n => {
  if (!n.getClientRects().length) return false;
  const r = n.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return false;
  if (n.closest('[hidden], [inert]')) return false;
  for (let e = n; e; e = e.parentElement) {
    const s = getComputedStyle(e);
    if (s.visibility === 'hidden' || s.display === 'none') return false;
    if (e.tagName === 'DIALOG' && !e.open) return false;
    if (e.tagName === 'DETAILS' && !e.open && !n.closest('summary')) return false;
  }
  const open = document.querySelector('dialog[open]');
  if (open && !open.contains(n) && document.querySelector('dialog[open]:modal')) return false;
  return true;
};
const desc = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') +
  (typeof n.className === 'string' && n.className.trim() ? '.' + n.className.trim().split(/\s+/)[0] : '') +
  (n.getAttribute('aria-label') ? '[' + n.getAttribute('aria-label').slice(0, 30) + ']' :
   ' "' + (n.textContent || n.value || '').trim().replace(/\s+/g, ' ').slice(0, 30) + '"');
const out = [];
[...root.querySelectorAll(SEL)].forEach((n, i) => {
  if (n.disabled || n.tabIndex < 0 || !shown(n)) return;
  // A radio group is one stop: its checked radio (or its first).
  if (n.type === 'radio' && n.name) {
    const g = [...document.querySelectorAll('input[type=radio][name="' + n.name + '"]')].filter(shown);
    const stop = g.find(x => x.checked) || g[0];
    if (stop !== n) return;
  }
  n.setAttribute('data-qa-k', String(i));
  out.push([String(i), desc(n)]);
});
return out;
})(%s)"""

FOCUS_NOW_JS = r"""(() => {
const n = document.activeElement;
if (!n || n === document.body) return { k: null, body: true };
const r = n.getBoundingClientRect(), s = getComputedStyle(n);
// A box-shadow counts as a ring only when an unfocused element of the same
// kind does not have the same one (a card's resting shadow is no ring).
const twin = e => { const c = typeof e.className === 'string' && e.className.trim() ? '.' + CSS.escape(e.className.trim().split(/\s+/)[0]) : '';
  return [...document.querySelectorAll(e.tagName.toLowerCase() + c)].find(x => x !== e && !x.contains(document.activeElement) && x.getClientRects().length); };
const ringOf = e => { const t = getComputedStyle(e);
  if (t.outlineStyle !== 'none' && parseFloat(t.outlineWidth) > 0 && !/rgba\(\d+, \d+, \d+, 0\)/.test(t.outlineColor)) return 'outline';
  if (t.boxShadow && t.boxShadow !== 'none') { const o = twin(e); if (!o || getComputedStyle(o).boxShadow !== t.boxShadow) return 'shadow'; }
  return null; };
let ring = ringOf(n);
for (let e = n.parentElement, i = 0; !ring && e && i < 3; e = e.parentElement, i++) { const g = ringOf(e); if (g === 'outline') ring = 'parent outline'; }
if (!ring && n instanceof SVGElement) ring = 'svg';
const desc = n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') +
  (typeof n.className === 'string' && n.className.trim() ? '.' + n.className.trim().split(/\s+/)[0] : '') +
  ' "' + (n.getAttribute('aria-label') || n.textContent || n.value || '').trim().replace(/\s+/g, ' ').slice(0, 30) + '"';
return { k: n.getAttribute('data-qa-k'), desc: desc, ring: ring, fv: n.matches(':focus-visible'),
         size: [Math.round(r.width), Math.round(r.height)], shown: r.width > 0 && r.height > 0 && s.visibility !== 'hidden' };
})()"""


def tab_walk(h, scope=None, extra=20):
    """Real Tab presses from the top of the page (or inside an open
    dialog / panel ``scope``): which marked focusables are reached, and for
    each focus stop whether a ring shows. Returns {"cands", "missed",
    "noring", "hidden", "steps"}."""
    cands = h.js(MARK_JS % json.dumps(scope))
    keys = {k: d for k, d in cands}
    reached, noring, hidden, steps = set(), [], [], 0
    if scope and not h.js("!!document.querySelector('dialog[open]:modal')"):
        # A non-modal panel: start on its first stop (script focus), then Tab.
        h.js("(() => { const n = document.querySelector('[data-qa-k]'); if (n) n.focus(); return 1; })()")
        f = h.js(FOCUS_NOW_JS)
        if f.get("k"):
            reached.add(f["k"])
    elif not scope:
        blur(h)
    else:
        # A modal dialog opened with focus on its first control.
        f = h.js(FOCUS_NOW_JS)
        if f.get("k"):
            reached.add(f["k"])
    limit = len(cands) + extra
    seen_twice = 0
    strays = []   # focus stops that were not marked (appeared after marking)
    while steps < limit and len(reached) < len(keys):
        h.tab()
        steps += 1
        f = h.js(FOCUS_NOW_JS)
        if f.get("body"):
            strays.append("(body)")
            continue
        if f.get("k") is None:
            strays.append(f.get("desc", "?"))
        k = f.get("k")
        if not f["shown"]:
            hidden.append(f["desc"])
        elif not f["ring"] or not f["fv"]:
            noring.append(f["desc"] + (" (no :focus-visible)" if not f["fv"] else ""))
        if k is not None:
            if k in reached:
                seen_twice += 1
                if seen_twice > 3 and scope:
                    break
            reached.add(k)
        elif scope:
            # Focus left the panel.
            break
    missed = [keys[k] for k in keys if k not in reached]
    return {"cands": len(keys), "missed": missed, "noring": sorted(set(noring)), "hidden": sorted(set(hidden)),
            "steps": steps, "strays": strays[:40]}


# ---------------------------------------------------------------- names

INTERACTIVE = {"button", "link", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "menuitem",
               "menuitemradio", "menuitemcheckbox", "tab", "option", "slider", "spinbutton", "listbox",
               "radiogroup", "dialog", "togglebutton", "PopUpButton"}
ACRONYM = re.compile(r"^(?:[A-Z0-9]{1,3}|PM|CLI|API|URL|ID|OK|QA|UI|README|SHA|LLM|MCP|JSON|HTTP|AI)$")


def ax_names(h, scope=None):
    """Interactive nodes of Chrome's AX tree (in ``scope`` when given): the
    ones with no name, and the names spelled in capitals (A1)."""
    nodes = h.cdp.call("Accessibility.getFullAXTree").get("nodes", [])
    by_id = {n["nodeId"]: n for n in nodes}
    allowed = None
    if scope:
        nid = h.cdp.call("DOM.getDocument", depth=0)["root"]["nodeId"]
        q = h.cdp.call("DOM.querySelector", nodeId=nid, selector=scope)["nodeId"]
        if q:
            sub = h.cdp.call("Accessibility.getPartialAXTree", nodeId=q, fetchRelatives=False).get("nodes", [])
            root = sub[0]["nodeId"] if sub else None
            allowed = set()
            stack = [root] if root else []
            while stack:
                x = by_id.get(stack.pop())
                if not x or x["nodeId"] in allowed:
                    continue
                allowed.add(x["nodeId"])
                stack.extend(x.get("childIds", []))
    unnamed, capital, named = [], [], []
    for n in nodes:
        if n.get("ignored") or (allowed is not None and n["nodeId"] not in allowed):
            continue
        role = (n.get("role") or {}).get("value")
        if role not in INTERACTIVE:
            continue
        props = {p["name"]: p.get("value", {}).get("value") for p in n.get("properties", [])}
        if props.get("hidden") or props.get("disabled") is True and role == "option":
            continue
        name = ((n.get("name") or {}).get("value") or "").strip()
        where = h.describe_backend(n["backendDOMNodeId"]) if n.get("backendDOMNodeId") else "?"
        if not name:
            if role in ("dialog", "option", "listbox", "radiogroup"):
                continue
            unnamed.append("%s %s" % (role, where))
            continue
        named.append((role, where, name))
        words = [w for w in re.findall(r"[A-Za-z]{4,}", name)]
        if words and all(w.isupper() and not ACRONYM.match(w) for w in words):
            capital.append("%s %s %r" % (role, where, name))
    return {"unnamed": unnamed, "capital": capital, "named": named}


ID_NAMES_JS = r"""(() => {
const out = {};
const name = n => (n.getAttribute('aria-label') || (n.getAttribute('aria-labelledby') || '').split(' ').map(i => {
  const e = document.getElementById(i); return e ? e.textContent : ''; }).join(' ') ||
  (n.labels && n.labels[0] && n.labels[0].textContent) || n.innerText || n.textContent || n.title || n.value || '').replace(/\s+/g, ' ').trim();
document.querySelectorAll('[id]').forEach(n => {
  if (!n.matches('a[href], button, input, select, textarea, [role=button], [role=tab], [role=group], [role=radiogroup], summary')) return;
  out[n.id] = name(n);
});
return out;
})()"""


# ---------------------------------------------------------------- header

HEADER_JS = r"""(() => {
const vw = Math.min(innerWidth, document.documentElement.clientWidth);
const head = document.querySelector('header.top'), bar = head && head.querySelector('.bar');
if (!bar) return null;
const shown = n => { if (!n || !n.getClientRects().length) return false; const r = n.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) return false; const s = getComputedStyle(n);
  return s.visibility !== 'hidden' && s.display !== 'none' && !n.closest('[hidden]'); };
const clipped = el => { for (let p = el.parentElement; p && p !== head; p = p.parentElement) {
  const s = getComputedStyle(p); if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return true; } return false; };
const name = n => (n.getAttribute('aria-label') || (n.getAttribute('aria-labelledby') || '').split(' ').map(i => {
  const e = document.getElementById(i); return e ? e.textContent : ''; }).join(' ') ||
  (n.labels && n.labels[0] && n.labels[0].textContent) || n.textContent || n.title || '').replace(/\s+/g, ' ').trim();
const kids = [...bar.children].filter(k => shown(k) && !/(absolute|fixed)/.test(getComputedStyle(k).position));
const rects = kids.map(k => k.getBoundingClientRect());
let rows = 0, bottom = -1e9;
[...rects].sort((a, b) => a.top - b.top).forEach(r => { if (r.top >= bottom - 2) { rows++; bottom = r.bottom; } else bottom = Math.max(bottom, r.bottom); });
const off = [...head.querySelectorAll('*')].filter(n => !(n instanceof SVGElement) && shown(n) && !n.closest('.filters-panel, #filters-panel, [role=dialog], .requests-panel, .sr-only') && !clipped(n))
  .filter(n => { const r = n.getBoundingClientRect(); return r.right > vw + 1 || r.left < -1; })
  .slice(0, 6).map(n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + ' ' + Math.round(n.getBoundingClientRect().left) + '..' + Math.round(n.getBoundingClientRect().right));
const ctl = [...bar.querySelectorAll('a[href], button, select, input')].filter(n => shown(n) && !n.closest('.filters-panel, #filters-panel, .requests-panel'));
const unnamed = ctl.filter(n => !name(n)).map(n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : ''));
const word = (btn, sel) => { const b = document.getElementById(btn); if (!b || !shown(b)) return null;
  const w = b.querySelector(sel); return !!w && shown(w) && w.getBoundingClientRect().width > 4; };
const links = [...bar.querySelectorAll('nav.views > a')].map(a => ({ id: a.id || a.getAttribute('data-plugin') || a.textContent.trim(),
  text: a.textContent.trim(), shown: shown(a), left: Math.round(a.getBoundingClientRect().left),
  current: a.getAttribute('aria-current') === 'page', fit: a.hasAttribute('data-nav-fit') }));
const views = bar.querySelector('nav.views');
const br = bar.getBoundingClientRect();
return { vw: vw, scrollW: document.documentElement.scrollWidth, headW: head.scrollWidth, barW: Math.round(br.width),
         barH: Math.round(br.height), rows: rows, off: off, unnamed: unnamed,
         words: { inbox: word('inbox-open', '.inbox-label'), triage: word('triage-open', '.triage-open-text'),
                  requests: word('requests-toggle', '.requests-label') },
         links: links, viewsLeft: views ? Math.round(views.getBoundingClientRect().left) : null,
         room: bar.getAttribute('data-room') || '', path: location.pathname,
         items: kids.map(k => k.id || k.className.split(' ')[0] || k.tagName.toLowerCase()) };
})()"""

SWEEP_WIDTHS = (320, 360, 390, 414, 480, 560, 600, 640, 641, 700, 767, 768, 820, 900, 1000, 1023,
                1024, 1279, 1280, 1439, 1440, 1599, 1600, 1920)
# (name, path, ready) of every view with a header; {squad} is the project's.
VIEWS = (("board", "/", "!!document.getElementById('board').children.length"),
         ("roadmap", "/roadmap", "!!document.querySelector('.rm-head, .page-head')"),
         ("squads", "/squads", "!!document.querySelector('.squad-card')"),
         ("squad-board", "/squad/{squad}", "!document.getElementById('crumb').hidden"),
         ("inbox", "/inbox", "!!document.querySelector('#inbox-view .page-head')"),
         ("triage", "/triage", "!!document.querySelector('#triage-view .page-head')"),
         ("settings", "/settings/board", "!!document.querySelector('.settings-section:not([hidden])')"),
         ("kb", "/kb", "!!document.querySelector('.kb-row-title, .kb-empty, .page-head')"),
         ("hello", "/hello", "!!document.querySelector('a.plugin-nav[data-plugin=hello]')"),
         ("insights", "/insights", "!!document.querySelector('.ins-head, .page-head')"))
SQUAD_OF = {LONG: LONG_SQUAD, SOLO: "web", P: "web"}


def settle_frame(h, extra=0.15):
    h.js("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(1))))")
    time.sleep(extra)


def header_rules(st, w, touch):
    """The header rule's breaches at one width (docs/design/direction.md,
    Header; conv-header-and-search-row)."""
    bad = []
    if st is None:
        return ["no header row"]
    if st["scrollW"] > st["vw"] + 1 or st["headW"] > st["vw"] + 1:
        bad.append("wider than the window: page %d, header %d, window %d" % (st["scrollW"], st["headW"], st["vw"]))
    if st["off"]:
        bad.append("past the edge: %s" % ", ".join(st["off"]))
    if w >= 641 and st["rows"] != 1:
        bad.append("%d rows" % st["rows"])
    if w <= 640 and st["rows"] > 2:
        bad.append("%d rows on a phone" % st["rows"])
    if st["unnamed"]:
        bad.append("controls with no name: %s" % ", ".join(st["unnamed"]))
    words = [v for v in st["words"].values() if v is not None]
    if words and any(words) and not all(words):
        bad.append("Inbox / Triage / Requests words disagree: %r" % st["words"])
    cur = [l for l in st["links"] if l["current"]]
    if cur and not cur[0]["shown"] and w > 640:
        bad.append("the current page's link %s is hidden" % cur[0]["id"])
    if 641 <= w <= 1023 and st["room"]:
        bad.append("a step taken in the fold range: data-room=%r" % st["room"])
    if w >= 1024:
        fit = [l for l in st["links"] if l["fit"]]
        hidden = [l for l in fit if not l["shown"]]
        if hidden and len(st["room"].split()) < 7:
            bad.append("%s hidden with steps left (data-room=%r)" % ([l["id"] for l in hidden], st["room"]))
        # The last in the views gives way first: a hidden link has no shown
        # link after it (but the current page's).
        seen_hidden = False
        for l in fit:
            if not l["shown"]:
                seen_hidden = True
            elif seen_hidden and not l["current"]:
                bad.append("%s shows after a hidden link (order of giving way)" % l["id"])
    if w <= 640:
        extra = [l["id"] for l in st["links"] if l["shown"] and l["fit"] and not l["current"]]
        if extra:
            bad.append("view links in a phone row: %s" % extra)
    return bad


# ---------------------------------------------------------------- old board

LAUNCH = r'''
import os, sys
root, db_path, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, root)
sys.path.insert(0, os.path.join(root, "scripts"))
import board_shots as bs
from pmtool import db, server
conn = db.connect(db_path)
bs.seed(conn, 30, "demo")
conn.close()
srv = server.BoardServer("127.0.0.1", port, db_path=db_path)
srv.quiet = True
srv.handle_error = lambda *a: None
print("READY " + srv.url, flush=True)
srv.serve_forever(0.05)
'''


class OldBoard:
    """A board server of commit ``rev`` (``git archive`` of pmtool/ and
    scripts/board_shots.py into a temp dir) in a subprocess, on its own
    temp HOME / PM_HOME / PM_DB, seeded with board_shots.seed (30 tasks).
    ``rev=None`` serves this checkout the same way (the like-for-like
    comparison)."""

    def __init__(self, rev, tmp):
        self.rev, self.tmp = rev, pathlib.Path(tmp)
        self.proc = None

    def start(self):
        base = self.tmp / (self.rev or "head")
        base.mkdir(parents=True)
        if self.rev:
            tar = base / "src.tar"
            subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "-o", str(tar), self.rev,
                            "pmtool", "scripts/board_shots.py"], check=True, capture_output=True, timeout=60)
            with tarfile.open(str(tar)) as t:
                t.extractall(str(base / "src"))
            src = base / "src"
        else:
            src = ROOT
        launch = base / "launch.py"
        launch.write_text(LAUNCH)
        env = s15.temp_env(base / "env")
        env = dict(os.environ, **env)
        env["PM_NO_PLUGINS"] = "1"
        env["PM_CLAUDE_BIN"] = str(base / "no-such-claude")
        for k in ("CLAUDECODE", "PM_AGENT"):
            env.pop(k, None)
        s15.refuse_real(env["PM_DB"], env["PM_HOME"], env["HOME"])
        port = qa.free_port()
        self.proc = subprocess.Popen([sys.executable, "-I", str(launch), str(src), env["PM_DB"], str(port)],
                                     cwd=str(base), env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, start_new_session=True)
        atexit.register(self.stop)
        qa.proc_guard.watch(self.proc.pid)   # atexit does not run on SIGKILL
        line = self.proc.stdout.readline()
        if not line.startswith("READY "):
            self.stop()
            raise qa.QAError("old board %s did not start: %r" % (self.rev, line))
        self.url = line.split(" ", 1)[1].strip().rstrip("/")
        return self.url

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.proc and self.proc.stdout:
            self.proc.stdout.close()
        self.proc = None


# ---------------------------------------------------------------- report

BUG_OF = (("h2#sprint-name", "qa-bug-phone-sprint-name-cut-mid-word"),
          ("su-text", "qa-bug-ellipsis-cuts-words-in-update-and-triage"),
          ("triage-task-name", "qa-bug-ellipsis-cuts-words-in-update-and-triage"))


def table(data):
    """The report's rows from a run's s18-results.json: surface x width x
    mode in the default theme, the five other themes in the same mode,
    and the keyboard and names results of the surface at that width."""
    surf = data.get("surfaces", [])
    keys = {(k["surface"], k["width"]): k for k in data.get("keyboard", [])}
    rows = ["| Surface | Width | Mode | Overflow | Ellipsis | ' · ' | Caps | Page head | 5 other themes | "
            "Keyboard and names (light) | Evidence |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]

    def cut(xs):
        if not xs:
            return "ok"
        bugs = sorted({b for x in xs for s, b in BUG_OF if s in x})
        return "**fail** (%s)" % ", ".join("`%s`" % b for b in bugs) if bugs else "**fail**: " + xs[0][:80]
    for r in surf:
        if r["theme"] != "default":
            continue
        pr = r["problems"]
        head = r.get("head")
        hd = "n/a" if not head else "%s/%s, %d px, sentence %s" % (head["size"], head["weight"], head["above"],
                                                                    head["sub"] or "none")
        others = [o for o in surf if o["surface"] == r["surface"] and o["width"] == r["width"]
                  and o["mode"] == r["mode"] and o["theme"] != "default"]
        bad = {}
        for o in others:
            for c in ("overflow", "midword", "dots", "caps"):
                if o["problems"][c]:
                    bad.setdefault(c, []).append(o["theme"])
        oth = "ok (%d)" % len(others) if not bad else "; ".join("%s: %s" % (c, ", ".join(t)) for c, t in bad.items())
        k = keys.get((r["surface"], r["width"]))
        if k and r["mode"] == "light":
            kb = "%d stops, %d missed, %d without ring, %d unnamed of %d named" % (
                k["stops"], len(k["missed"]), len(k["noring"]), len(k["unnamed"]), k["named"])
        else:
            kb = "(light row)" if k else "-"
        ev = ("[%s](../shots/s18/%s)" % (r["shot"], r["shot"])) if r.get("shot") else "probe"
        rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["title"], r["width"], r["mode"], "ok" if not pr["overflow"] else "**fail**: " + pr["overflow"][0][:60],
            cut(pr["midword"]), "ok" if not pr["dots"] else "**fail**", "ok" if not pr["caps"] else "**fail**",
            hd, oth, kb, ev))
    return "\n".join(rows)


def main(argv):
    if argv[:1] == ["table"] and len(argv) == 2:
        print(table(json.loads(pathlib.Path(argv[1]).read_text())))
        return 0
    if argv[:1] == ["probe"] and len(argv) >= 2:
        # Exec each FILE with ``h`` (the Harness), ``lib`` and ``json``.
        with Harness() as h:
            for f in argv[1:]:
                code = pathlib.Path(f).read_text()
                exec(compile(code, f, "exec"), {"h": h, "lib": sys.modules[__name__], "json": json, "time": time,
                                                "qa": qa})
        return 0
    if argv[:1] == ["tests"]:
        rest = argv[1:]
        env = dict(os.environ, PM_BROWSER_TESTS="1", QA_PROGRESS="1")
        for k in ("CLAUDECODE", "PM_AGENT"):
            env.pop(k, None)
        for flag, var in (("--shots", "QA_SHOTS_DIR"), ("--results", "QA_RESULTS_DIR")):
            if rest[:1] == [flag]:
                where = pathlib.Path(rest[1]).expanduser().resolve()
                s15.refuse_real(where)
                env[var] = str(where)
                rest = rest[2:]
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests" / "qa"), "-t", str(ROOT),
               "-p", "test_board_s18.py"] + (rest or ["-v"])
        print("$ PM_BROWSER_TESTS=1 " + " ".join(cmd), flush=True)
        return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
