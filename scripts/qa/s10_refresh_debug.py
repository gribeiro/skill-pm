#!/usr/bin/env python3
"""Why doesn't the board reload itself after a restart with a new build?

Sprint 10 QA diagnostic for TestBoardAutoRefresh: starts the Sprint 9
harness (temp DB) and a copy server, changes a static file, restarts the
copy, and prints stale.js's safety checks (re-implemented here, read-only)
every second. Never touches the real DB or port 8765.

    python3 scripts/qa/s10_refresh_debug.py [SHOT_DIR]

Found: stale.js's safeReason() stays "typed" on an idle board because the
Sprint combobox input (#sprint-combo) holds "<sprint> (active)", filled
after the DOMContentLoaded baseline (qa-bug-auto-refresh-idle-blocked-by-sprint-combo).
"""

import json
import sys
import tempfile
import time
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_pages_qa as qa  # noqa: E402

SAFE_JS = r"""(() => {
  const shown = n => !n.hidden && n.getClientRects().length > 0;
  const out = {};
  out.dialog = [...document.querySelectorAll('dialog[open]')].map(d => d.id);
  out.menus = [...document.querySelectorAll('[role="menu"], [role="listbox"]')].filter(shown)
                .map(m => m.id || m.className);
  out.expanded = [...document.querySelectorAll('[aria-haspopup]:not([aria-haspopup="dialog"])[aria-expanded="true"], #filters-toggle[aria-expanded="true"]')]
                .map(m => m.id || m.className);
  try { out.popover = [...document.querySelectorAll(':popover-open')].map(m => m.id); } catch (e) {}
  const a = document.activeElement;
  out.active = a ? (a.tagName + '#' + a.id + ' type=' + a.type) : null;
  out.selection = String(window.getSelection());
  out.saving = !!document.querySelector('.card.saving');
  const t = document.getElementById('undo-toast'); out.undo = !!(t && !t.hidden);
  out.hidden = document.hidden;
  out.marker = window.__qaMarker;
  out.note = (document.querySelector('.refresh-ready, .refresh-note, [class*=refresh]') || {}).className || null;
  out.noteText = (document.querySelector('.refresh-ready, .refresh-note') || {}).textContent || null;
  out.reloadedFor = sessionStorage.getItem('pm-board-reloaded-for');
  out.reason = window.pmBoardRefresh ? window.pmBoardRefresh.safeReason() : '?';
  const TEXT = /^(text|search|email|url|tel|number|password)$/;
  out.fields = [...document.querySelectorAll('input, textarea, [contenteditable]')]
    .filter(f => !f.closest('dialog:not([open])') && shown(f))
    .map(f => [f.tagName + '#' + f.id + '.' + f.className, f.isContentEditable ? f.textContent.trim() :
               (f.tagName === 'INPUT' && !TEXT.test(f.type)) ? null : f.value])
    .filter(x => x[1]);
  return out;
})()"""


def main():
    with qa.Harness() as h:
        cs = qa.CopyServer(h.tmp, h.db_file)
        h.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=qa.REFRESH_TIMING)
        try:
            print("build1", cs.start()["build"])
            h.view("1440", "light")
            h.cdp.call("Page.navigate", url=cs.url + "/?project=" + qa.PROJECT)
            h.wait_rendered()
            h.js("window.scrollTo(0, 0); window.__qaMarker = 1")
            cs.touch_static(1)
            time.sleep(3)
            print("after edit", json.dumps(h.js(SAFE_JS)))
            cs.stop()
            print("build2", cs.start()["build"])
            for i in range(6):
                time.sleep(1)
                print(i, json.dumps(h.js(SAFE_JS)))
            if "--sheet" in sys.argv:
                # Is the Reload button clickable with the detail sheet open?
                h.open_task("qa-comments")
                hit = h.js("""(() => { const b = document.querySelector('.refresh-ready button');
                  const r = b.getBoundingClientRect();
                  const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                  return {hit: e ? e.tagName + '#' + e.id + '.' + e.className : null,
                          isButton: e === b, rect: [r.left, r.top, r.width, r.height]}; })()""")
                print("sheet open, hit test:", hit)
                h.out = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s10-pages"
                h.out.mkdir(parents=True, exist_ok=True)
                h.shot("auto-refresh-reload-under-sheet-1440-light")
                h.click(".refresh-ready button")
                time.sleep(3)
                print("after click: marker", h.js("window.__qaMarker"),
                      "sheet open", h.js("document.getElementById('detail').open"))
                return 0
            if len(sys.argv) > 1:
                # Outline the field stale.js counts as typed, then shoot.
                h.js("document.getElementById('sprint-combo').style.outline = '3px solid red'")
                h.out = pathlib.Path(sys.argv[1])
                h.out.mkdir(parents=True, exist_ok=True)
                print("shot", h.shot("auto-refresh-idle-no-reload-1440-light"))
            print("errors", h.errors())
        finally:
            cs.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
