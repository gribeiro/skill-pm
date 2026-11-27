"""Sprint 12 pages QA (qa-s12-board-pages): the seed and page helpers shared
by tests/qa/test_board_pages_s12.py and scripts/qa/s12_pages_probe.py.

``seed_s12`` = Sprint 11's pages seed (``board_pages_qa.seed_s11``: the demo
project, the milestone "Pages beta" on the active sprint "Board polish",
models local-llama (no key) and gpt-qa (a saved key), the qa-probe plugin)
plus:

- "Pages beta" also holds the closed sprint "Foundations" (1 of 2 closed);
- "Q1 platform", open, target in the past (overdue), with the planned
  sprints "Later", "Platform 1" (2 tasks, 1 done) and "Platform 2";
- "Spare milestone", open, no sprints (Move up/down has three open rows);
- "Shipped launch", closed, no sprints (Reopen);
- the example plugin ``hello`` (examples/plugins/hello) installed in the
  temp PM_HOME and enabled: its page /hello and header link "Hello".

Everything lives in the harness's temp dir; the real DB, PM_HOME and the
board on 8765 are never opened.
"""

import os
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import board_pages_qa as qa  # noqa: E402

P = qa.PROJECT
ROOT = qa.ROOT
OVERDUE = "2026-11-01"
MILESTONES = ("Pages beta", "Q1 platform", "Spare milestone", "Shipped launch")

# Records every non-GET fetch and its status, before the board's modules
# run (Page.addScriptToEvaluateOnNewDocument). api.js's retry after a 403
# shows as a second entry for the same URL.
WRITES_JS = r"""
(function () {
  window.__qaWrites = [];
  var f = window.fetch;
  window.fetch = function (input, init) {
    var m = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    var u = typeof input === 'string' ? input : (input && input.url) || String(input);
    var p = f.apply(this, arguments);
    if (m !== 'GET' && m !== 'HEAD') {
      p.then(function (r) { window.__qaWrites.push({m: m, u: u, s: r.status}); },
             function (e) { window.__qaWrites.push({m: m, u: u, s: 0, e: String(e)}); });
    }
    return p;
  };
})();
"""


def install_hello(home):
    root = pathlib.Path(home) / "plugins" / "hello"
    shutil.copytree(str(ROOT / "examples" / "plugins" / "hello"), str(root),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return root


def seed_s12(conn, tmp, repo):
    from pmtool import db, milestones
    from pmtool.plugins import manifest as manifest_mod
    from pmtool.plugins import state as state_mod
    f = qa.seed_s11(conn, tmp, repo)
    milestones.set_sprint_milestone(conn, P, "Foundations", qa.MILESTONE)
    db.add_sprint(conn, P, "Platform 1", goal="Platform groundwork")
    db.add_sprint(conn, P, "Platform 2", goal="Platform rollout")
    milestones.add_milestone(conn, P, "Q1 platform", goal="The platform is ready",
                             target=OVERDUE)
    for s in ("Later", "Platform 1", "Platform 2"):
        milestones.set_sprint_milestone(conn, P, s, "Q1 platform")
    db.add_task(conn, P, "qa-plat-a", "Platform task A", sprint="Platform 1")
    db.add_task(conn, P, "qa-plat-b", "Platform task B", sprint="Platform 1")
    db.update_task(conn, P, "qa-plat-a", status="done")
    milestones.add_milestone(conn, P, "Spare milestone", goal="")
    milestones.add_milestone(conn, P, "Shipped launch", goal="Already out")
    milestones.close_milestone(conn, P, "Shipped launch")
    root = install_hello(os.environ["PM_HOME"])
    state_mod.enable(conn, manifest_mod.load(str(root), "user"))
    conn.commit()
    f["s12"] = {"milestones": list(MILESTONES)}
    return f


def harness(out, **kw):
    """A pages Harness on ``seed_s12`` with the fake assistant."""
    return qa.Harness(out=out, extra_seed=seed_s12, fake_assistant=True, **kw)


def writes(h):
    return h.js("window.__qaWrites || []") or []


def clear_writes(h):
    h.js("window.__qaWrites = []")


def ms_rows(h):
    """Settings > Milestones as shown: name, progress line, pct, target,
    badge, buttons (left to right), sprints."""
    return h.js(r"""[...document.querySelectorAll('#settings-milestones .ms-row')].map(li => ({
      name: (li.querySelector('.ms-row-name') || {}).textContent || '',
      progress: ((li.querySelector('.ms-row-progress > span') || {}).textContent || ''),
      pct: (li.querySelector('.ms-pct') || {}).textContent || '',
      target: (li.querySelector('.ms-row-target') || {}).textContent || '',
      overdue: !!li.querySelector('.ms-overdue-text'),
      badge: (li.querySelector('.ms-badge') || {}).textContent || '',
      buttons: [...li.querySelectorAll('.ms-row-view > .ms-actions > button')].map(b => b.textContent.trim()),
      sprints: [...li.querySelectorAll('.ms-sprint > span')].map(s => s.textContent),
      bar: (li.querySelector('.ms-bar') || {getAttribute: () => null}).getAttribute('aria-valuetext')}))""")


def ms_button(name, action):
    """A CSS selector for milestone ``name``'s button ``action``."""
    return ("(() => { const li = [...document.querySelectorAll('#settings-milestones .ms-row')]"
            ".find(l => (l.querySelector('.ms-row-name') || {}).textContent === %r);"
            " return li && li.querySelector('[data-action=\"%s\"]'); })()" % (name, action))


def press_enter(h):
    """Enter with its text (the harness's key('Enter') sends a raw key,
    which doesn't activate a button)."""
    import time
    base = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
            "nativeVirtualKeyCode": 13}
    h.cdp.call("Input.dispatchKeyEvent", type="keyDown", text="\r",
               unmodifiedText="\r", **base)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)
    time.sleep(0.15)


def shot_clip(h, name, sel=None, pad=16):
    """A screenshot of the element ``sel`` (plus ``pad`` px; the window when
    it is missing), so the committed files stay small."""
    import base64
    params = {"format": "png", "fromSurface": True}
    if sel:
        # The clip is in page coordinates: the element's box plus the scroll.
        r = h.js("(() => { const n = document.querySelector(%r); if (!n) return null;"
                 " n.scrollIntoView({block: 'nearest'}); const r = n.getBoundingClientRect();"
                 " return [r.left, r.top, r.width, r.height, innerWidth, innerHeight, scrollX, scrollY]; })()" % sel)
        if r and r[2] > 0 and r[3] > 0:
            x, y = max(0, r[0] - pad), max(0, r[1] - pad)
            w = min(r[4], r[0] + r[2] + pad) - x
            hh = min(r[5], r[1] + r[3] + pad) - y
            params["clip"] = {"x": x + r[6], "y": y + r[7], "width": w, "height": hh, "scale": 1}
    data = h.cdp.call("Page.captureScreenshot", **params)["data"]
    dest = h.out / ("%s.png" % name)
    dest.write_bytes(base64.b64decode(data))
    return dest


# Text contrast of every shown element with its own text inside ROOTS:
# its colour against the first opaque background up its ancestors (alpha
# blended), WCAG ratio, 4.5 (3 for large text). Disabled controls and
# aria-hidden parts are skipped.
CONTRAST_JS = r"""((roots) => {
  const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return [0, 0, 0, 0];
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const over = (top, bot) => { const a = top[3]; return [top[0] * a + bot[0] * (1 - a), top[1] * a + bot[1] * (1 - a), top[2] * a + bot[2] * (1 - a), 1]; };
  const bgOf = el => { const layers = []; for (let n = el; n; n = n.parentElement) {
      const c = parse(getComputedStyle(n).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; } }
    let bg = [255, 255, 255, 1]; if (layers.length && layers[layers.length - 1][3] >= 1) bg = layers.pop();
    for (let i = layers.length - 1; i >= 0; i--) bg = over(layers[i], bg); return bg; };
  const out = []; let n = 0;
  roots.forEach(sel => document.querySelectorAll(sel).forEach(root => root.querySelectorAll('*').forEach(el => {
    if (![...el.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())) return;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || s.visibility === 'hidden' || el.closest('[hidden], [aria-hidden=true], .sr-only, .visually-hidden')) return;
    if (el.disabled || el.closest('[disabled]')) return;
    const fg0 = parse(s.color); const bg = bgOf(el); const fg = over([fg0[0], fg0[1], fg0[2], fg0[3] * parseFloat(s.opacity || '1')], bg);
    const L1 = lum(fg), L2 = lum(bg); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const size = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
    const need = (size >= 24 || (bold && size >= 18.66)) ? 3 : 4.5; n++;
    if (ratio < need) out.push(sel + ' ' + el.tagName.toLowerCase() + '.' + (el.className || '') + ' "' + el.textContent.trim().slice(0, 30) + '" ' + ratio.toFixed(2) + ' < ' + need);
  })));
  return {checked: n, fails: out};
})"""


def contrast(h, roots):
    import json
    return h.js(CONTRAST_JS + "(%s)" % json.dumps(list(roots)))


def mark(h, expr):
    """Give the element ``expr`` evaluates to a data-qa-mark; its selector."""
    tag = h.js("(() => { const n = %s; if (!n) return null; n.dataset.qaMark = String(Math.random()).slice(2);"
               " return n.dataset.qaMark; })()" % expr)
    if not tag:
        raise qa.QAError("nothing at %s" % expr)
    return '[data-qa-mark="%s"]' % tag
