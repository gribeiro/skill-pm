"""qa-s18-tidy: why test_board_s14's Simple view cannot be turned on at
390 px. The s14 harness (temp HOME, PM_DB, PM_HOME, PM_SECRETS=file, a free
port, headless Chrome, the qa-panels plugin), one look at the phone's
Filters disclosure and the Simple view buttons, then a click.

    python3 scripts/qa/s18_tidy_simple_probe.py
"""

import json
import os
import socket
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

import s14_board_lib as lib  # noqa: E402

LOOK = """(() => { const o = id => { const b = document.getElementById(id); if (!b) return null;
  const r = b.getBoundingClientRect(); const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
          pressed: b.getAttribute('aria-pressed'), hiddenAttr: b.hidden, display: getComputedStyle(b).display,
          parent: b.parentElement && (b.parentElement.id || b.parentElement.className),
          atCentre: at ? (at.id || at.tagName + '.' + at.className) : null}; };
  return {simple: document.documentElement.hasAttribute('data-simple'),
          filtersExpanded: (document.getElementById('filters-toggle') || {getAttribute: () => null}).getAttribute('aria-expanded'),
          toggle: o('simple-toggle'), head: o('simple-head'), filterRow: o('filter-row')}; })()"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    out = tempfile.mkdtemp(prefix="qa-s18-tidy-simple-")
    with lib.harness(out, port=free_port()) as h:
        h.open("390", "light")
        print("390 at load:", json.dumps(h.js(LOOK)))
        h.click("#filters-toggle")
        time.sleep(0.4)
        print("390 Filters open:", json.dumps(h.js(LOOK)))
        print("layout:", h.js("""(() => { const hd = document.querySelector('header.top'), s = getComputedStyle(hd);
          const r = hd.getBoundingClientRect(), fr = document.getElementById('filter-row');
          return {header: [s.position, Math.round(r.top), Math.round(r.height)], vh: innerHeight,
                  scrollH: document.scrollingElement.scrollHeight, scrollY: scrollY,
                  rowOverflowY: getComputedStyle(fr).overflowY, rowScrollH: fr.scrollHeight, rowClientH: fr.clientHeight,
                  rowMaxH: getComputedStyle(fr).maxHeight, rowPos: getComputedStyle(fr).position,
                  kids: [...fr.children].filter(n => n.getClientRects().length).map(n => (n.id || n.className) + ' ' + Math.round(n.getBoundingClientRect().top) + '+' + Math.round(n.getBoundingClientRect().height))}; })()"""))
        print("header rows:", h.js("""(() => [...document.querySelectorAll('header.top > *, header.top .bar > *')]
          .filter(n => n.getClientRects().length && n.getBoundingClientRect().height > 0)
          .map(n => (n.id || n.tagName.toLowerCase() + '.' + String(n.className).split(' ')[0]) + ' ' +
               Math.round(n.getBoundingClientRect().top) + '+' + Math.round(n.getBoundingClientRect().height)))()"""))
        h.js("document.getElementById('simple-toggle').scrollIntoView({block: 'center'}); true")
        time.sleep(0.4)
        print("after scrollIntoView:", json.dumps(h.js(LOOK)), "scrollY", h.js("scrollY"))
        st = lib.state(h)
        print("shown toggles:", lib.shown_toggle(st), st["buttons"])
        try:
            print("toggle_by_click ->", lib.toggle_by_click(h))
        except Exception as e:  # noqa: BLE001
            print("toggle_by_click failed:", e)
        print("after the click:", json.dumps(h.js(LOOK)))
        h.key("m")
        time.sleep(0.5)
        print("after M:", json.dumps(h.js(LOOK)))
        print("errors:", h.errors())


if __name__ == "__main__":
    main()
