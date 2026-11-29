#!/usr/bin/env python3
"""Check what each board theme actually puts on screen, page by page.

Usage:
    scripts/theme_audit.py [--theme ID ...] [--mode light|dark ...]
                           [--scene NAME ...] [--width PX] [--json FILE]

``scripts/contrast_check.py`` checks a theme's token pairs; this opens the
real pages in headless Chrome, in each theme and mode, and measures the
rendered elements from their computed styles:

- **text**: every visible text against the background really behind it
  (the ancestors' backgrounds composited, opacity applied), 4.5:1, or 3:1
  for large text; placeholders 4.5:1; disabled controls under 3:1 are
  reported as warnings (WCAG exempts them; they do not fail the run);
- **focus**: one element of each kind of focusable (button, link, input,
  select, card, radio, ...) focused from the keyboard: the ring is drawn
  (an outline or a box-shadow) and is 3:1 against what is around it;
- **graphic**: chart marks (lines, bars, arrows, legend swatches) and the
  logo tile 3:1 against their background, the logo's S 3:1 on the tile;
- **state**: a pressed, current, selected or checked control looks
  different from its unpressed sibling (two tokens that happen to match
  would make a state invisible).

Scenes cover the board (plain, hover, task sheet, peek, bulk bar, command
menu, shortcuts, toast, Ask the PM, Simple view), every Settings section,
Inbox, Triage, Insights, Squads, the Knowledge page (list and an entry
with its timeline) and a plugin page (the hello example), on a seeded demo
DB in a temp dir. Each finding names the theme, mode, scene, element and
the two colours. Exits 1 when anything fails, 2 without Chrome.

``scripts/theme_check.py --all --pages`` runs it for every theme; the
Chrome test ``tests/test_theme_shots_qa.py`` runs a sample. Standard
library only.
"""

import argparse
import contextlib
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import board_shots as bs  # noqa: E402
from pmtool import db, themes  # noqa: E402

MODES = ("light", "dark")
# Reported, but not a failure: WCAG exempts disabled controls; the board
# dims them with opacity 0.6 (app.css), a design-wide choice.
WARN_KINDS = ("disabled",)

# The in-page audit: returns {"findings": [...], "counted": {kind: n}}.
HELPERS = r"""
const cv = document.createElement('canvas'); cv.width = cv.height = 1;
const cx = cv.getContext('2d', {willReadFrequently: true});
const memo = new Map();
function rgba(s) {
  if (memo.has(s)) return memo.get(s);
  cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = s; cx.fillRect(0, 0, 1, 1);
  const d = cx.getImageData(0, 0, 1, 1).data, v = [d[0], d[1], d[2], d[3] / 255];
  memo.set(s, v); return v;
}
function over(top, under) {            // top composited over an opaque colour
  const a = top[3];
  return [0, 1, 2].map(i => top[i] * a + under[i] * (1 - a)).concat(1);
}
function lum(c) {
  const f = x => { x /= 255; return x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); };
  return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
}
function ratio(a, b) { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
function hex(c) { return '#' + c.slice(0, 3).map(x => Math.round(x).toString(16).padStart(2, '0')).join(''); }
const pageBg = (() => { const b = rgba(getComputedStyle(document.body).backgroundColor);
  return b[3] > 0.99 ? b : over(b, rgba(getComputedStyle(document.documentElement).backgroundColor)[3] > 0.99
    ? rgba(getComputedStyle(document.documentElement).backgroundColor) : [255, 255, 255, 1]); })();
// The colour behind `n`: its and its ancestors' backgrounds, top to bottom,
// until an opaque one; null when an image or gradient is in the way.
function behind(n) {
  const layers = [];
  let op = 1;
  for (let e = n; e && e.nodeType === 1; e = e.parentElement) {
    const s = getComputedStyle(e);
    op *= parseFloat(s.opacity);
    if (s.backgroundImage && s.backgroundImage !== 'none' && !/^url\(/.test(s.backgroundImage)) return null;
    const c = rgba(s.backgroundColor);
    if (c[3] > 0) layers.push(c);
    if (c[3] > 0.99) break;
    if (e.tagName === 'DIALOG' || s.position === 'fixed' && c[3] > 0.99) break;
  }
  let bg = layers.length && layers[layers.length - 1][3] > 0.99 ? layers.pop() : pageBg;
  while (layers.length) bg = over(layers.pop(), bg);
  return {bg: bg, opacity: op};
}
function shown(n) {
  if (n.closest('[hidden], [inert], [aria-hidden=true] .sr-only')) return false;
  const r = n.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) return false;
  const s = getComputedStyle(n);
  if (s.visibility !== 'visible' || s.display === 'none') return false;
  if (s.clip && s.clip !== 'auto' || s.clipPath && s.clipPath !== 'none' && s.clipPath.indexOf('inset') < 0) return false;
  for (let e = n; e; e = e.parentElement) {
    const t = getComputedStyle(e);
    if (t.opacity === '0' || t.display === 'none' || t.contentVisibility === 'hidden') return false;
    if (e.tagName === 'DIALOG' && !e.open) return false;
    if (e.hasAttribute('popover') && !e.matches(':popover-open')) return false;
    if (e.tagName === 'DETAILS' && !e.open && e !== n && !n.closest('summary')) return false;
  }
  return true;
}
function where(n) {
  const out = [];
  for (let e = n; e && e.nodeType === 1 && out.length < 3; e = e.parentElement) {
    let s = e.tagName.toLowerCase();
    if (e.id) { out.unshift(s + '#' + e.id); break; }
    const c = [...e.classList].slice(0, 2).join('.');
    out.unshift(s + (c ? '.' + c : ''));
  }
  return out.join(' > ');
}
"""

AUDIT_JS = "(() => { const SCOPE = %s;" + HELPERS + r"""
const ROOT = SCOPE ? document.querySelector(SCOPE) || document.body : document.body;
const LINE = (() => { const d = document.createElement('div'); d.style.background = 'var(--line)';
  document.body.append(d); const c = rgba(getComputedStyle(d).backgroundColor); d.remove(); return c; })();
const same = (a, b) => a.every((x, i) => Math.abs(x - b[i]) < 2 / (i === 3 ? 255 : 1));
const findings = [], counted = {text: 0, graphic: 0, state: 0, skipped: 0};
function add(kind, n, r, need, fg, bg, extra) {
  const t = (n.getAttribute('aria-label') || n.textContent || n.getAttribute('placeholder') || '').trim().replace(/\s+/g, ' ').slice(0, 40);
  findings.push(Object.assign({kind: kind, where: where(n), text: t, ratio: Math.round(r * 100) / 100, need: need,
                               fg: fg && hex(fg), bg: bg && hex(bg)}, extra || {}));
}
// --- text
const walker = document.createTreeWalker(ROOT, NodeFilter.SHOW_TEXT);
const seenEl = new Set();
for (let t = walker.nextNode(); t; t = walker.nextNode()) {
  if (!t.nodeValue.trim()) continue;
  const n = t.parentElement;
  if (!n || seenEl.has(n) || n.closest('script, style, noscript, template, option, progress, meter')) continue;
  seenEl.add(n);
  if (!shown(n)) continue;
  const s = getComputedStyle(n);
  const isSvg = n instanceof SVGElement;
  let fg = rgba(isSvg ? s.fill : s.color);
  const b = behind(isSvg ? (n.closest('svg').parentElement || n) : n);
  if (!b) { counted.skipped++; continue; }
  fg = over([fg[0], fg[1], fg[2], fg[3] * b.opacity], b.bg);
  const size = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
  const disabled = !!n.closest(':disabled, [aria-disabled=true]');
  const need = disabled ? 3 : (size >= 24 || size >= 18.6 && bold) ? 3 : 4.5;
  counted.text++;
  const r = ratio(fg, b.bg);
  if (r < need) add(disabled ? 'disabled' : 'text', n, r, need, fg, b.bg, {size: size});
}
// --- placeholders
ROOT.querySelectorAll('input[placeholder], textarea[placeholder]').forEach(n => {
  if (!shown(n) || n.value || !n.getAttribute('placeholder').trim()) return;
  const b = behind(n);
  if (!b) return;
  const fg = over(rgba(getComputedStyle(n, '::placeholder').color), b.bg);
  counted.text++;
  const r = ratio(fg, b.bg);
  if (r < 4.5) add('placeholder', n, r, 4.5, fg, b.bg);
});
// --- graphics: chart marks, legend swatches, the logo
const MARKS = 'main svg :is(path, line, polyline, polygon, rect, circle), [class*=legend] [class*=swatch], ' +
              '[class*=legend] [class*=key], .sprint-bar > *, [class*=chart] [class*=bar]:not(svg *)';
ROOT.querySelectorAll(MARKS).forEach(n => {
  if (n.tagName.toLowerCase() === 'svg' || !shown(n) || n.closest('button, a, .icon, [class*=icon], .brand-mark')) return;
  const isSvg = n instanceof SVGElement, s = getComputedStyle(n);
  const host = isSvg ? n.closest('svg') : n.parentElement;
  if (isSvg && (n.closest('svg').getAttribute('aria-hidden') === 'true' && !n.closest('main [class*=chart], main [class*=insight], main [class*=burnup]'))) return;
  const b = behind(host);
  if (!b) return;
  let paint = null;
  if (isSvg) {
    // A pattern fill (url(...)) is drawn by its own marks; of a stroke and a
    // fill, the one that stands out is the mark (a dot's halo is not).
    const st = s.stroke !== 'none' && !/url\(/.test(s.stroke) && parseFloat(s.strokeWidth) >= 1 ? rgba(s.stroke) : null;
    const fl = s.fill !== 'none' && !/url\(/.test(s.fill) ? rgba(s.fill) : null;
    const cands = [st, fl].filter(c => c && c[3] > 0.3);
    paint = cands.length ? cands.reduce((a, c) => ratio(over(c, b.bg), b.bg) > ratio(over(a, b.bg), b.bg) ? c : a) : null;
    // Gridlines and tracks are decoration (--line): only marks must read.
    if (paint && /grid|track|axis-line|guide|area/.test(n.getAttribute('class') || '')) return;
  } else {
    const c = rgba(s.backgroundColor);
    paint = c[3] > 0.3 ? c : null;
    // A swatch outlined by an inset ring: the ring is its boundary.
    const m = /inset/.test(s.boxShadow) && s.boxShadow.match(/(rgba?\([^)]*\)|color\([^)]*\)|#[0-9a-f]+)/i);
    if (m && b && ratio(over(rgba(m[1]), b.bg), b.bg) >= 3) return;
  }
  // --line is decoration by contract (dividers, tracks, the backlog segment).
  if (!paint || same(paint, LINE)) return;
  const fg = over(paint, b.bg);
  counted.graphic++;
  const r = ratio(fg, b.bg);
  if (r < 3) add('graphic', n, r, 3, fg, b.bg, {cls: n.getAttribute('class') || ''});
});
ROOT.querySelectorAll('.brand-mark').forEach(m => {
  if (!shown(m)) return;
  const rect = m.querySelector('rect'), path = m.querySelector('path');
  const b = behind(m.parentElement);
  if (!b || !rect || !path) return;
  const tile = over(rgba(getComputedStyle(rect).fill), b.bg), s = over(rgba(getComputedStyle(path).stroke), tile);
  counted.graphic += 2;
  if (ratio(tile, b.bg) < 3) add('logo', m, ratio(tile, b.bg), 3, tile, b.bg, {part: 'tile on header'});
  if (ratio(s, tile) < 3) add('logo', m, ratio(s, tile), 3, s, tile, {part: 'S on tile'});
});
// --- states: pressed / current / selected / checked vs a sibling without it
const STATES = [['aria-pressed', 'true', 'false'], ['aria-checked', 'true', 'false'], ['aria-selected', 'true', 'false'],
                ['aria-current', null, null]];
function sig(n) {
  const s = getComputedStyle(n), b = behind(n);
  return [b ? hex(b.bg) : '', s.color, s.borderColor, s.boxShadow, s.fontWeight, s.textDecorationLine,
          s.outlineStyle !== 'none' ? s.outlineColor : '', s.backgroundImage].join('|');
}
STATES.forEach(([attr, on, off]) => {
  ROOT.querySelectorAll(on ? '[' + attr + '="' + on + '"]' : '[' + attr + ']:not([aria-current=false])').forEach(n => {
    if (!shown(n) || n.matches(':focus')) return;
    const sib = [...(n.parentElement ? n.parentElement.children : [])].find(x => x !== n && x.tagName === n.tagName &&
      (off ? x.getAttribute(attr) === off : !x.hasAttribute(attr)) && shown(x) && !x.matches(':focus'));
    if (!sib) return;
    counted.state++;
    if (sig(n) === sig(sib)) add('state', n, 1, 1, null, null, {attr: attr});
  });
});
return {findings: findings, counted: counted};
})()"""

# Focus each kind of focusable once (after a real Tab, so script focus is
# keyboard focus) and read its ring: drawn (an outline or a box-shadow) and
# 3:1 against what is behind it (the parent's background; the element's
# own for an inset ring). Returns [{kind, where, ...}] and the findings.
FOCUS_JS = "(() => { const SCOPE = %s;" + HELPERS + r"""
const SEL = 'a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]';
const root = SCOPE ? document.querySelector(SCOPE) : document;
const all = root ? [...root.querySelectorAll(SEL)].filter(n => !n.disabled && n.tabIndex >= 0 && shown(n)) : [];
const kinds = new Map();
for (const n of all) {
  const k = n.tagName.toLowerCase() + (n.type && n.tagName !== 'BUTTON' ? '[' + n.type + ']' : '') +
    (n.getAttribute('role') ? '[role=' + n.getAttribute('role') + ']' : '') + ([...n.classList][0] ? '.' + n.classList[0] : '');
  if (!kinds.has(k)) kinds.set(k, n);
}
const rows = [], findings = [];
for (const [k, n] of kinds) {
  // An SVG mark draws its ring on a child (.ins-mark:focus-visible .hit).
  const kids = n instanceof SVGElement ? [...n.querySelectorAll('*')] : [];
  const before = kids.map(c => getComputedStyle(c).stroke);
  n.focus({preventScroll: true});
  if (document.activeElement !== n) continue;
  const s = getComputedStyle(n);
  let ring = null;
  if (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) ring = s.outlineColor;
  else if (s.boxShadow && s.boxShadow !== 'none') {
    const m = s.boxShadow.match(/(rgba?\([^)]*\)|color\([^)]*\)|okl(?:ch|ab)\([^)]*\)|#[0-9a-f]+)/i);
    if (m) ring = m[1];
  }
  let host = n;
  // A ring drawn by a near ancestor (.card:has(.card-title:focus-visible)).
  for (let e = n.parentElement, i = 0; !ring && e && i < 3; e = e.parentElement, i++) {
    const t = getComputedStyle(e);
    if (t.outlineStyle !== 'none' && parseFloat(t.outlineWidth) > 0) { ring = t.outlineColor; host = e; }
  }
  if (!ring) kids.forEach((c, i) => { const st = getComputedStyle(c).stroke;
    if (!ring && st !== before[i] && st !== 'none') { ring = st; host = n.closest('svg') || n; } });
  const inset = parseFloat(getComputedStyle(host).outlineOffset) < 0;
  const b = behind(inset ? host : (host.parentElement || host));
  rows.push({kind: k, where: where(n), visible: n.matches(':focus-visible'), ring: ring});
  if (!ring) { findings.push({kind: 'focus', where: where(n), text: k, ratio: 0, need: 3, fg: null, bg: null,
                              why: 'no outline or box-shadow when focused'}); continue; }
  if (!b) continue;
  const c = over(rgba(ring), b.bg), r = ratio(c, b.bg);
  if (r < 3) findings.push({kind: 'focus', where: where(n), text: k, ratio: Math.round(r * 100) / 100, need: 3,
                            fg: hex(c), bg: hex(b.bg)});
}
if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
return {rows: rows, findings: findings};
})()"""


class Page:
    """The CDP page plus the few input helpers the scenes need."""

    def __init__(self, cdp, base):
        self.cdp, self.base = cdp, base.rstrip("/")

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.05)
        raise bs.ShotError("timed out waiting for: " + expr)

    def open(self, path):
        sep = "&" if "?" in path.split("#")[0] else "?"
        p, _, h = path.partition("#")
        self.cdp.call("Page.navigate", url=self.base + p + sep + "project=demo" + ("#" + h if h else ""))
        time.sleep(0.15)
        try:
            bs.wait_rendered(self.cdp)
        except bs.ShotError:
            # A ticking clock ("3m 38s so far", "running 1m") never lets the
            # DOM size settle when the machine is slow: loaded is enough.
            self.wait("document.readyState === 'complete' && document.fonts.status === 'loaded'", 10)
            time.sleep(0.5)

    def key(self, key, code=None, vk=0, text=None, kind="keyDown", repeat=False):
        p = {"type": kind, "key": key, "code": code or key, "windowsVirtualKeyCode": vk, "autoRepeat": repeat}
        if text and kind == "keyDown":
            p["text"] = text
        self.cdp.call("Input.dispatchKeyEvent", **p)

    def press(self, key, code=None, vk=0, text=None):
        self.key(key, code, vk, text)
        self.key(key, code, vk, None, "keyUp")

    def tab(self):
        self.press("Tab", "Tab", 9)

    def mouse(self, x, y):
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def click_sel(self, sel):
        r = self.js("(() => { const n = document.querySelector(%s); if (!n) return null; n.scrollIntoView({block: 'nearest'});"
                    " const r = n.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()"
                    % json.dumps(sel))
        if not r:
            raise bs.ShotError("no element " + sel)
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.cdp.call("Input.dispatchMouseEvent", type=t, x=r[0], y=r[1], button="left", clickCount=1)


def _board(pg):
    pg.open("/")
    pg.wait("!!document.querySelector('#board .card')")


def _hover(pg):
    _board(pg)
    r = pg.js("(() => { const r = document.querySelector('#board .card').getBoundingClientRect(); return [r.left + 20, r.top + 10]; })()")
    pg.mouse(*r)
    time.sleep(0.2)


def _sheet(pg):
    _board(pg)
    pg.click_sel("#board .card .card-title")
    pg.wait("document.getElementById('detail').open")
    time.sleep(0.3)


class SkipScene(Exception):
    """The scene does not exist at this width (peek on a phone)."""


def _peek(pg):
    _board(pg)
    if pg.js("innerWidth < 641"):
        raise SkipScene()
    pg.js("(() => { const c = document.querySelector('#board .card .card-title'); c.focus(); return 1; })()")
    pg.key(" ", "Space", 32, " ")
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        time.sleep(0.05)
        pg.key(" ", "Space", 32, " ", repeat=True)
    pg.wait("(() => { const p = document.getElementById('card-peek'); return !!p && !p.hidden; })()", 3)


def _peek_end(pg):
    pg.key(" ", "Space", 32, None, "keyUp")


def _bulk(pg):
    _board(pg)
    pg.js("(() => { const c = document.querySelector('#board .card .card-title'); c.focus(); return 1; })()")
    pg.press("x", "KeyX", 88, "x")
    pg.wait("(() => { const b = document.getElementById('bulk-bar'); return !!b && !b.hidden && b.getBoundingClientRect().height > 0; })()", 3)


def _cmdk(pg):
    _board(pg)
    # A click on the header button (inside the Filters disclosure on a phone).
    pg.js("document.getElementById('cmdk-open').click(), 1")
    pg.wait("document.getElementById('cmdk').open")
    time.sleep(0.2)


def _shortcuts(pg):
    _board(pg)
    pg.js("import('/keys.js').then(m => (m.showHelp(), 1))")
    pg.wait("document.getElementById('shortcuts').open")


def _toast(pg):
    _board(pg)
    pg.js("(() => { document.getElementById('undo-text').textContent = 'Moved Board favicon to Review.';"
          " document.getElementById('undo-toast').hidden = false; return 1; })()")


def _ask(pg):
    _board(pg)
    pg.press("c", "KeyC", 67, "c")
    pg.wait("(() => { const d = document.getElementById('ask'); return !!d && d.open; })()", 3)
    time.sleep(0.2)


def _simple(pg):
    _board(pg)
    pg.js("import('/simple-view.js').then(m => (m.setSimpleView(true, true), 1))")
    pg.wait("document.documentElement.hasAttribute('data-simple')")
    time.sleep(0.3)


def _simple_end(pg):
    pg.js("import('/simple-view.js').then(m => (m.setSimpleView(false, true), 1))")


def _path(path, ready):
    def go(pg):
        pg.open(path)
        pg.wait(ready, 10)
        time.sleep(0.3)
    return go


SETTINGS_READY = "!!document.querySelector('.settings-section:not([hidden])')"
# (name, setup, teardown, focus scope or None)
SCENES = [
    ("board", _board, None, None),
    ("board-hover", _hover, None, None),
    ("sheet", _sheet, None, "#detail"),
    ("peek", _peek, _peek_end, None),
    ("bulk", _bulk, None, ".bulk-bar"),
    ("cmdk", _cmdk, None, "#cmdk"),
    ("shortcuts", _shortcuts, None, "#shortcuts"),
    ("toast", _toast, None, "#undo-toast"),
    ("ask", _ask, None, "#ask"),
    ("simple", _simple, _simple_end, None),
    ("inbox", _path("/inbox", "!!document.querySelector('.inbox-row, .inbox-empty, [class*=inbox] li')"), None, None),
    ("triage", _path("/triage", "!!document.querySelector('[class*=triage] li, .triage-empty, .triage-item, .tr-row')"), None, None),
    ("insights", _path("/insights", "!!document.querySelector('#insights-view[data-caps=\"known\"] .fnd-body > *')"), None, None),
    ("squads", _path("/squads", "!!document.querySelector('.squad-card, #squads-empty:not([hidden])')"), None, None),
    ("kb", _path("/kb", "document.querySelectorAll('.kb-row, .kb-empty').length > 0"), None, None),
    ("kb-entry", _path("/kb#entry=flaky-browser-test", "document.querySelectorAll('.kb-attempt').length > 0"), None, None),
    ("hello", _path("/hello", "!!document.querySelector('a.plugin-nav[data-plugin=hello]')"), None, None),
]
SETTINGS = ("project", "milestones", "board", "models", "server", "plugins")
for _s in SETTINGS:
    SCENES.append(("settings-" + _s, _path("/settings/" + _s, SETTINGS_READY), None, None))
SCENE_NAMES = [s[0] for s in SCENES]


def seed_extras(conn, project=bs.DEMO_PROJECT):
    """What the scenes need on top of board_shots.seed(): Insights history
    (board_shots.seed_history), a Triage item and Knowledge entries with a timeline of attempts in every outcome."""
    from pmtool import kb, text_mask, triage
    bs.seed_history(conn, project)
    tasks = db.list_tasks(conn, project)
    triage.add_item(conn, project, "Found in old work", "Detail.", source="worker", from_task=tasks[0]["slug"])
    prov = {"writer": text_mask.AGENT, "author": "worker", "host": "claude-code"}
    kb.add_entry(conn, project, "merge-lock-timeout", "Merge times out on a stale index.lock",
                 summary="A crashed git process leaves .git/index.lock behind.", tags=["git", "merge"],
                 writer=text_mask.AGENT, prov=prov)
    kb.add_entry(conn, project, "flaky-browser-test", "A browser test that fails one run in ten",
                 summary="Timing: the poll races the render.", tags=["tests", "flaky"],
                 writer=text_mask.AGENT, prov=prov)
    for i, st in enumerate(("failed", "worked", "mixed", "unknown", None)):
        kb.add_attempt(conn, project, "flaky-browser-test", "Change number %d to the wait." % (i + 1),
                       rationale="Reason %d." % (i + 1), predicted="Passes %d of 10." % (i + 6),
                       outcome=st, observed="Saw %d of 10." % (i + 5) if st else "",
                       writer=text_mask.AGENT, prov=prov)


@contextlib.contextmanager
def served_board(n_tasks=30, hello=True):
    """A seeded board (demo data, extras, the hello plugin) and a Chrome
    page: yields (cdp, base url). Everything lives in a temp dir."""
    from pmtool import server
    with contextlib.ExitStack() as st:
        tmp = st.enter_context(tempfile.TemporaryDirectory(prefix="pm-theme-audit-"))
        old = {k: os.environ.get(k) for k in ("PM_DB", "PM_HOME", "PM_NO_PLUGINS")}

        def restore():
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        st.callback(restore)
        home = pathlib.Path(tmp) / "home"
        home.mkdir()
        os.environ["PM_HOME"] = str(home)
        os.environ["PM_DB"] = str(pathlib.Path(tmp) / "unused.db")
        os.environ.pop("PM_NO_PLUGINS", None)
        from pmtool.plugins import kernel as kernel_mod
        kernel_mod.reset()
        st.callback(kernel_mod.reset)
        path = bs.prepare_db(tmp, None, n_tasks)
        os.environ["PM_DB"] = str(path)
        conn = db.connect(path)
        try:
            seed_extras(conn)
            if hello:
                from pmtool.plugins import manifest as manifest_mod, state as state_mod
                root = home / "plugins" / "hello"
                shutil.copytree(str(ROOT / "examples" / "plugins" / "hello"), str(root),
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                state_mod.enable(conn, manifest_mod.load(str(root), "user"))
        finally:
            conn.close()
        srv = server.BoardServer("127.0.0.1", 0, db_path=path)
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        st.callback(srv.server_close)
        st.callback(srv.shutdown)
        chrome_bin = bs.find_chrome()
        if not chrome_bin:
            raise bs.ShotError(bs.chrome_missing_message())
        prof = pathlib.Path(tmp) / "prof"
        prof.mkdir()
        chrome = bs.Chrome(chrome_bin, prof)
        st.callback(chrome.close)
        chrome.wait_port()
        ws = bs.WebSocket(chrome.page_ws_url())
        st.callback(ws.close)
        cdp = bs.CDP(ws)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        # The theme under test is this device's pick, set before each
        # document's first paint (like tests/theme_env.py).
        cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "try { var t = sessionStorage.getItem('audit-theme');"
            " if (t) localStorage.setItem('pm-theme-name', t); } catch (e) {}"))
        yield cdp, srv.url


def set_theme(pg, theme_id, mode):
    pg.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
    pg.js("(() => { try { sessionStorage.setItem('audit-theme', %s); localStorage.setItem('pm-theme-name', %s); }"
          " catch (e) {} return 1; })()" % (json.dumps(theme_id), json.dumps(theme_id)))


def audit_scene(pg, scene):
    name, setup, teardown, scope = scene
    setup(pg)
    try:
        # Dialogs and toasts fade in: measure once they have settled.
        with contextlib.suppress(bs.ShotError):
            pg.wait("document.getAnimations().every(a => a.playState !== 'running' || a.effect &&"
                    " a.effect.getComputedTiming().iterations === Infinity)", 3)
        res = pg.js(AUDIT_JS % json.dumps(scope))
        pg.tab()
        foc = pg.js(FOCUS_JS % json.dumps(scope)) or {"rows": [], "findings": []}
        res["findings"] += foc["findings"]
        res["focus"] = foc["rows"]
        return res
    finally:
        if teardown:
            with contextlib.suppress(bs.ShotError):
                teardown(pg)


def run(theme_ids, modes, scene_names, width=1440, log=print):
    """Audit every theme x mode x scene; returns the list of findings (each
    with theme, mode and scene) and the totals."""
    scenes = [s for s in SCENES if s[0] in scene_names]
    found, totals, seen = [], {}, {}
    with served_board() as (cdp, base):
        pg = Page(cdp, base)
        cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=900, deviceScaleFactor=1, mobile=False)
        pg.open("/")
        for tid in theme_ids:
            for mode in modes:
                set_theme(pg, tid, mode)
                n_bad = 0
                for sc in scenes:
                    try:
                        res = audit_scene(pg, sc)
                    except SkipScene:
                        continue
                    except bs.ShotError as e:
                        found.append({"theme": tid, "mode": mode, "scene": sc[0], "kind": "scene", "where": "",
                                      "text": str(e)[:200], "ratio": 0, "need": 0, "fg": None, "bg": None})
                        n_bad += 1
                        continue
                    got = pg.js("document.documentElement.getAttribute('data-theme-name') || 'default'")
                    if got != tid:
                        found.append({"theme": tid, "mode": mode, "scene": sc[0], "kind": "scene", "where": "html",
                                      "text": "theme on the page is %s" % got, "ratio": 0, "need": 0,
                                      "fg": None, "bg": None})
                    for k, v in res["counted"].items():
                        totals[k] = totals.get(k, 0) + v
                    totals["focus-kinds"] = totals.get("focus-kinds", 0) + len(res["focus"])
                    for f in res["findings"]:
                        # The same element in several scenes (the board
                        # under a dialog) is one finding, listing them all.
                        key = (tid, mode, f["kind"], f["where"], f.get("fg"), f.get("bg"))
                        if key in seen:
                            if sc[0] not in seen[key]["scene"].split(","):
                                seen[key]["scene"] += "," + sc[0]
                            continue
                        f.update(theme=tid, mode=mode, scene=sc[0])
                        seen[key] = f
                        found.append(f)
                        n_bad += 1
                log("%-12s %-5s %s" % (tid, mode, "ok" if not n_bad else "%d findings" % n_bad))
    return found, totals


def fmt(f):
    if f["kind"] in ("state", "scene") or f["kind"] == "focus" and not f.get("fg"):
        return "FAIL %-12s %-5s %-16s %-11s %s %s %s" % (f["theme"], f["mode"], f["scene"], f["kind"], f["where"],
                                                         repr(f["text"]), f.get("why", f.get("attr", "")))
    return "FAIL %-12s %-5s %-16s %-11s %5.2f:1 (min %s) %s on %s  %s %r" % (
        f["theme"], f["mode"], f["scene"], f["kind"], f["ratio"], f["need"], f["fg"], f["bg"], f["where"], f["text"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--theme", action="append", default=[], help="theme id (repeatable; default: every theme)")
    ap.add_argument("--mode", action="append", default=[], choices=MODES, help="light or dark (default both)")
    ap.add_argument("--scene", action="append", default=[], choices=SCENE_NAMES, help="one scene (repeatable)")
    ap.add_argument("--width", type=int, default=1440, help="window width (default 1440)")
    ap.add_argument("--json", help="write every finding to this file")
    args = ap.parse_args(argv)
    known = [themes.DEFAULT_ID] + themes.theme_ids()
    for t in args.theme:
        if t not in known:
            ap.error("no theme %r" % t)
    if not bs.find_chrome():
        print(bs.chrome_missing_message(), file=sys.stderr)
        return bs.EXIT_NO_CHROME
    found, totals = run(args.theme or known, args.mode or list(MODES), args.scene or SCENE_NAMES, args.width)
    fails = [f for f in found if f["kind"] not in WARN_KINDS]
    for f in found:
        print(fmt(f) if f in fails else "WARN" + fmt(f)[4:])
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(found, indent=1))
    print("theme audit: %s measured (%s), %d failed" % (
        sum(v for k, v in totals.items() if k != "skipped"),
        ", ".join("%s %d" % kv for kv in sorted(totals.items())), len(fails))
          + (", %d warnings (disabled controls under 3:1: WCAG exempts them)" % (len(found) - len(fails))
             if len(found) > len(fails) else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
