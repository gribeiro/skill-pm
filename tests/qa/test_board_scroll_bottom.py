"""QA: the board page stops scrolling at its last content
(board-main-scroll-empty-space).

The user reported that scrolling the board's main section went on past the
last card into an empty band at the bottom. The cause was the burn-up's
screen-reader table: it carried .sr-only itself, and a table ignores
height: 1px, so the absolutely positioned table was as tall as its rows (one
per point, up to 49) and stretched the document below the board.

Drives headless Chrome over CDP (scripts/board_shots.py) against a
BoardServer on a temp DB seeded with a sprint that started days ago, so the
burn-up has its full set of points. For each width (1440x900, 1024x768,
390x844 touch), layout (lanes, list, swimlane rows) and theme it checks
that the page scrolls no further than the main section's bottom padding
past the last content, and that a page whose content fits does not scroll.
Skips when Chrome is missing. Never touches the real DB or the live board.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t .
(tests/test_board_scroll_bottom.py also runs it with PM_BROWSER_TESTS=1.)
"""
import importlib.util
import json
import pathlib
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("board_shots", ROOT / "scripts" / "board_shots.py")
shots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shots)

LONG, FEW = "demo", "few"
VIEWPORTS = (("1440", 1440, 900, False), ("1024", 1024, 768, False), ("390", 390, 844, True))
LAYOUTS = {
    "lanes": None,
    "list": {"layout": "list"},
    "swimlanes": {"group": "priority"},
}

# The page's numbers, in document coordinates. "last" is the bottom of the
# lowest visible child of main > .wrap (the board, the list, the rows, or a
# page's own section); "pad" is that .wrap's bottom padding, the only space
# meant to be below it.
MEASURE = r"""(() => {
  const se = document.scrollingElement, wrap = document.querySelector('main > .wrap');
  let last = 0;
  for (const c of wrap.children) {
    const cs = getComputedStyle(c), r = c.getBoundingClientRect();
    if (cs.display === 'none' || cs.visibility === 'hidden' || r.height < 1 || c.classList.contains('sr-only')) continue;
    last = Math.max(last, r.bottom + scrollY);
  }
  const fab = document.getElementById('new-task-fab'), board = document.getElementById('board');
  const fr = fab && getComputedStyle(fab).display !== 'none' && !fab.hidden ? fab.getBoundingClientRect() : null;
  return { sh: se.scrollHeight, ch: se.clientHeight, last: last,
           pad: parseFloat(getComputedStyle(wrap).paddingBottom),
           burnupTable: !!document.querySelector('#burnup-body table'),
           bulkOn: document.body.classList.contains('bulk-on'),
           fabTop: fr ? fr.top : null,
           boardBottom: board && !board.hidden ? board.getBoundingClientRect().bottom : null,
           srOnlyTall: [...document.querySelectorAll('.sr-only')].filter(e => e.getBoundingClientRect().height > 1)
             .map(e => e.tagName + '#' + e.id + ' ' + Math.round(e.getBoundingClientRect().height) + 'px') };
})()"""

H = {}


def _seed(tmp):
    path = shots.prepare_db(tmp, None, 40)  # project "demo": long lanes
    from pmtool import db
    conn = db.connect(path)
    try:
        shots.seed(conn, 6, project=FEW)  # two tasks in its sprint: it all fits
        # Sprints that began three days ago: the burn-up has all its points
        # (and so its screen-reader table all its rows).
        conn.execute("UPDATE sprints SET started = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-3 days') "
                     "WHERE status = 'active'")
        conn.commit()
    finally:
        conn.close()
    return path


def setUpModule():
    if not shots.find_chrome():
        raise unittest.SkipTest(shots.chrome_missing_message())
    from pmtool import server
    tmp = tempfile.mkdtemp(prefix="pm-qa-scroll-")
    H["tmp"] = tmp
    srv = server.BoardServer("127.0.0.1", 0, db_path=_seed(tmp))
    srv.quiet = True
    srv.handle_error = lambda request, address: None  # Chrome dropping a keep-alive socket
    threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
    H["srv"] = srv
    prof = pathlib.Path(tmp) / "prof"
    prof.mkdir()
    chrome = shots.Chrome(shots.find_chrome(), prof)
    H["chrome"] = chrome
    # Chrome ends with this process even if it is SIGKILLed before
    # tearDownModule (qa-test-under-load-leaves-cpu-burners).
    spec = importlib.util.spec_from_file_location(
        "proc_guard", ROOT / "scripts" / "qa" / "proc_guard.py")
    proc_guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proc_guard)
    H["guard"] = proc_guard   # kept: its atexit and group list live here
    proc_guard.watch(chrome.proc.pid)
    chrome.wait_port()
    H["ws"] = shots.WebSocket(chrome.page_ws_url())
    H["cdp"] = shots.CDP(H["ws"])
    H["cdp"].call("Page.enable")
    H["cdp"].call("Page.navigate", url=srv.url)
    shots.wait_rendered(H["cdp"])


def tearDownModule():
    for key, stop in (("ws", lambda x: x.close()), ("chrome", lambda x: x.close()),
                      ("srv", lambda x: (x.shutdown(), x.server_close()))):
        if key in H:
            try:
                stop(H.pop(key))
            except Exception:
                pass
    if "tmp" in H:
        shutil.rmtree(H.pop("tmp"), True)


def open_page(path, project, vp, theme="light", display=None):
    cdp = H["cdp"]
    _, w, h, mobile = vp
    cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    cdp.call("Emulation.setTouchEmulationEnabled", enabled=mobile)
    cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": theme}])
    cdp.call("Page.navigate", url=shots.page_url(H["srv"].url, path, project))
    shots.wait_rendered(cdp)
    if path == "/":
        cdp.evaluate("import('/display.js').then(m => m.setDisplay(%s))" % json.dumps(display))
        # The burn-up unfolded (its table is what stretched the page).
        cdp.evaluate("(() => { const b = document.getElementById('burnup-toggle');"
                     " if (b && b.getAttribute('aria-expanded') !== 'true') b.click(); })()")
        end = time.monotonic() + 10
        while time.monotonic() < end and not cdp.evaluate("!!document.querySelector('#burnup-body table')"):
            time.sleep(0.1)
        shots.wait_rendered(cdp)
    return cdp.evaluate(MEASURE)


def set_rail(shown):
    """Settings > Board's Activity rail switch (a pref, saved to the
    server); takes effect on the next page load."""
    H["cdp"].evaluate("import('/activity-rail.js').then(m => m.setActivityRail(%s))" % json.dumps(shown))
    time.sleep(0.5)  # the pref's PUT


def to_bottom():
    cdp = H["cdp"]
    cdp.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")
    time.sleep(0.2)
    return cdp.evaluate("(() => { const m = %s; m.y = scrollY; return m; })()" % MEASURE)


class Base(unittest.TestCase):
    def assertNoEmptyBand(self, m, what):
        # 1 px for sub-pixel rounding of scrollHeight.
        self.assertLessEqual(m["sh"], max(m["ch"], m["last"] + m["pad"]) + 1,
                             "%s: page scrolls %d px past its content (only %d px of padding is meant"
                             " to be there): %s" % (what, m["sh"] - m["last"], m["pad"], m))


class TestBoardScrollsToItsContent(Base):
    def test_long_board_every_width_and_layout(self):
        for vp in VIEWPORTS:
            for name, display in LAYOUTS.items():
                with self.subTest(width=vp[0], layout=name):
                    m = open_page("/", LONG, vp, display=display)
                    self.assertTrue(m["burnupTable"], "the burn-up table should be on the page")
                    self.assertFalse(m["bulkOn"])
                    self.assertNoEmptyBand(m, "%s %s" % (vp[0], name))
                    b = to_bottom()
                    # At the very bottom the last content ends just above the
                    # window's bottom edge: at most the padding below it.
                    gap = b["ch"] - (b["last"] - b["y"])
                    self.assertLessEqual(gap, b["pad"] + 1, "empty band of %d px at the bottom" % gap)
                    self.assertGreaterEqual(gap, -1)

    def test_bottom_in_both_themes(self):
        for vp in (VIEWPORTS[0], VIEWPORTS[2]):
            for theme in ("light", "dark"):
                with self.subTest(width=vp[0], theme=theme):
                    open_page("/", LONG, vp, theme=theme)
                    b = to_bottom()
                    self.assertNoEmptyBand(b, "%s %s" % (vp[0], theme))
                    if vp[3]:
                        # The phone's floating button keeps clear of the
                        # board's last card at the very bottom.
                        self.assertIsNotNone(b["fabTop"], "the phone button should show")
                        self.assertLessEqual(b["boardBottom"], b["fabTop"] + 1)

    def test_board_that_fits_does_not_scroll(self):
        # Beside the Activity rail, and with the rail hidden (Settings > Board).
        for rail in ("shown", "hidden"):
            with self.subTest(rail=rail):
                set_rail(rail == "shown")
                try:
                    m = open_page("/", FEW, VIEWPORTS[0])
                    self.assertEqual(H["cdp"].evaluate(
                        "document.documentElement.classList.contains('activity-rail-hidden')"), rail == "hidden")
                finally:
                    set_rail(True)
                self.assertTrue(m["burnupTable"])
                self.assertLessEqual(m["boardBottom"] + m["pad"], m["ch"], "the small board should fit: %s" % m)
                self.assertEqual(m["sh"], m["ch"], "a board that fits must not scroll: %s" % m)

    def test_screen_reader_only_boxes_take_no_room(self):
        # .sr-only text is a 1 px box; a taller one (a table ignores
        # height: 1px) stretches the page with nothing to see.
        for vp in VIEWPORTS:
            with self.subTest(width=vp[0]):
                m = open_page("/", LONG, vp)
                self.assertTrue(m["burnupTable"])
                self.assertEqual(m["srOnlyTall"], [])

    def test_other_pages(self):
        for path in ("/squads", "/inbox", "/triage", "/settings"):
            for vp in (VIEWPORTS[0], VIEWPORTS[2]):
                with self.subTest(page=path, width=vp[0]):
                    self.assertNoEmptyBand(open_page(path, LONG, vp), path)


if __name__ == "__main__":
    unittest.main()
