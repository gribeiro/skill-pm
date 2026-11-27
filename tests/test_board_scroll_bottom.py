"""The board page stops scrolling at its last content
(board-main-scroll-empty-space).

The burn-up's screen-reader table carried .sr-only itself; a table ignores
height: 1px, so it kept its rows' height and stretched the page into an
empty band below the board. The static checks pin the rules that keep the
page's height to its content; the Chrome checks live in
tests/qa/test_board_scroll_bottom.py and run here with PM_BROWSER_TESTS=1
(they start Chrome).

On a phone (qa-bug-phone-board-empty-band, qa-bug-phone-swimlanes-empty-
cells) the five lanes sit side by side in the board's horizontal scroller,
so the board was as tall as the tallest lane, hidden or not: the page
scrolled into an empty band under a shorter lane's last card, and in
swimlane rows an empty cell stretched to the row's tallest hidden cell.
phone.js names the lane in view in #board[data-phone-lane] and
css/510-qa-fixes-s10-b.css gives the other lanes size containment, so only
the shown lane sets the height. TestPhoneLaneSetsHeightInChrome checks it
at 390x844 (touch) in both themes."""
import os
import pathlib
import re
import unittest

from tests import board_files

ROOT = pathlib.Path(__file__).resolve().parent.parent


def board_scripts():
    """Every JS file the board can load: its own modules and the plugins'."""
    pm = ROOT / "pmtool"
    return sorted(pm.joinpath("static").glob("*.js")) + sorted(pm.joinpath("plugins").glob("**/static/*.js"))


class TestNoTallHiddenBoxes(unittest.TestCase):
    def test_sr_only_is_a_one_pixel_box(self):
        css = board_files.css()
        rule = re.search(r"(?m)^\.sr-only \{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        for decl in ("position: absolute", "width: 1px", "height: 1px", "overflow: hidden"):
            self.assertIn(decl, rule.group(1))

    def test_no_table_is_sr_only_itself(self):
        # height: 1px doesn't hold a table (or its rows) down; put the table
        # in an .sr-only box instead.
        bad = re.compile(r'el\(\s*"(table|thead|tbody|tr)"\s*,\s*"[^"]*\bsr-only\b'
                         r'|<(table|thead|tbody|tr)\b[^>]*class="[^"]*\bsr-only\b')
        found = []
        for path in board_scripts():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if bad.search(line):
                    found.append("%s:%d" % (path.relative_to(ROOT), n))
        found += ["index.html"] if bad.search(board_files.page()) else []
        self.assertEqual(found, [])

    def test_burnup_table_sits_in_an_sr_only_box(self):
        js = (ROOT / "pmtool/plugins/builtin/burnup/static/burnup.js").read_text(encoding="utf-8")
        self.assertIn('var box = el("div", "sr-only"), t = el("table");', js)
        self.assertIn("  box.append(t);\n", js)
        self.assertIn("  return box;\n}", js)

    def test_bulk_padding_only_while_the_bar_shows(self):
        # The bulk bar's extra bottom padding (so the last cards scroll clear
        # of it) applies only while body.bulk-on is set.
        css = board_files.read("css/360-board-bulk-edit.css")
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if re.search(r"(?<![-\w])(scroll-)?padding-bottom\s*:", body) and "bulk-sheet" not in sel:
                self.assertIn("bulk-on", sel, sel.strip())

    def test_bottom_padding_of_main(self):
        css = board_files.css()
        self.assertIn("main .wrap { padding-block: var(--space-4) var(--space-10); }", css)
        # The phone's room for the floating "Ask the PM" button (48 px tall,
        # 16 px off the bottom) plus a gap: no more.
        self.assertIn("main .wrap { padding-bottom: 88px; }", css)
        self.assertNotRegex(css, r"(?m)^(html|body|main)\s*\{[^}]*min-height:\s*100(vh|dvh)")


PHONE_LANES = ("backlog", "in_progress", "review", "blocked", "done")


class TestPhoneOnlyShownLaneSetsHeight(unittest.TestCase):
    def test_phone_js_names_the_lane_in_view(self):
        js = (ROOT / "pmtool/static/phone.js").read_text(encoding="utf-8")
        self.assertIn("boardEl.dataset.phoneLane = status;", js)
        self.assertIn('boardEl.removeAttribute("data-phone-lane");', js)

    def test_other_lanes_are_size_contained_on_the_phone(self):
        css = board_files.read("css/510-qa-fixes-s10-b.css")
        self.assertIn("@media (max-width: 640px) {", css)
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css.split("@media (max-width: 640px) {", 1)[1])
        lanes = [r for r in rules if "> .swimlane" not in r[0]]
        cells = [r for r in rules if "> .swimlane" in r[0]]
        self.assertEqual(len(lanes), 1)
        self.assertEqual(len(cells), 1)
        for s in PHONE_LANES:
            self.assertIn('#board:not([data-layout="list"])[data-phone-lane="%s"] > .lane:not(.%s)' % (s, s),
                          lanes[0][0])
            self.assertIn('#board:not([data-layout="list"])[data-phone-lane="%s"] > .swimlane > .lane:not(.%s)'
                          % (s, s), cells[0][0])
        self.assertIn("contain: size", lanes[0][1])
        self.assertIn("align-self: stretch", lanes[0][1])
        self.assertIn("contain: size", cells[0][1])
        self.assertIn("overflow: clip", cells[0][1])


if os.environ.get("PM_BROWSER_TESTS") == "1":
    import time

    from tests.qa import test_board_scroll_bottom as _qa

    setUpModule = _qa.setUpModule
    tearDownModule = _qa.tearDownModule
    TestBoardScrollsToItsContentInChrome = _qa.TestBoardScrollsToItsContent

    PHONE = ("390", 390, 844, True)
    # The shown lane (or, in swimlane rows, each row's shown cell) against
    # the board, the other lanes and the window, in document coordinates.
    PHONE_MEASURE = r"""(() => {
      const b = document.getElementById('board'), cur = b.dataset.phoneLane || null;
      const box = n => n.getBoundingClientRect();
      const shown = n => box(n).left >= -1 && box(n).right <= innerWidth + 1;
      const lanes = [...b.querySelectorAll(':scope > .lane')];
      const lane = lanes.filter(shown)[0] || null;
      const cards = lane ? [...lane.querySelectorAll('.card')] : [];
      const rows = [...b.querySelectorAll(':scope > .swimlane')].map(r => {
        const cells = [...r.querySelectorAll(':scope > .lane')];
        const c = cells.filter(shown)[0];
        return { key: r.dataset.groupKey, status: c && c.dataset.status, cards: c ? c.querySelectorAll('.card').length : 0,
                 h: c ? box(c).height : 0, maxOther: Math.max(0, ...cells.filter(x => x !== c).map(x => box(x).height)) };
      });
      const tab = document.querySelector('.lane-tab[aria-current="true"]');
      const se = document.scrollingElement;
      return { cur: cur, tab: tab && tab.dataset.status, status: lane && lane.dataset.status,
               laneH: lane ? box(lane).height : null, boardH: box(b).height,
               maxOther: Math.max(0, ...lanes.filter(l => l !== lane).map(l => box(l).height)),
               lastCard: cards.length ? Math.max(...cards.map(n => box(n).bottom)) : null,
               rows: rows, sh: se.scrollHeight, ch: se.clientHeight,
               pad: parseFloat(getComputedStyle(document.querySelector('main > .wrap')).paddingBottom) };
    })()"""

    def _phone(project, theme="light", display=None):
        _qa.open_page("/", project, PHONE, theme=theme, display=display)

    def _pick(status):
        cdp = _qa.H["cdp"]
        cdp.evaluate("document.querySelector('.lane-tab[data-status=\"%s\"]').click()" % status)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            m = cdp.evaluate(PHONE_MEASURE)
            if m["cur"] == status and (m["status"] == status if not m["rows"]
                                       else all(r.get("status") == status for r in m["rows"])):
                break
            time.sleep(0.1)
        time.sleep(0.3)
        cdp.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")
        time.sleep(0.2)
        return cdp.evaluate(PHONE_MEASURE)

    class TestPhoneLaneSetsHeightInChrome(unittest.TestCase):
        def test_board_is_as_tall_as_the_shown_lane(self):
            for theme in ("light", "dark"):
                _phone(_qa.LONG, theme)
                for status in ("in_progress",) + PHONE_LANES:
                    with self.subTest(theme=theme, lane=status):
                        m = _pick(status)
                        self.assertEqual((m["cur"], m["tab"], m["status"]), (status,) * 3, m)
                        # The board's own bottom padding, no more; no other
                        # lane is taller than the shown one.
                        self.assertLessEqual(m["boardH"] - m["laneH"], 12, m)
                        self.assertLessEqual(m["maxOther"], m["laneH"] + 1, m)
                        if m["sh"] > m["ch"] and m["lastCard"] is not None:
                            # Scrolled to the very bottom: the shown lane's
                            # last card, then the room for Ask the PM.
                            self.assertLessEqual(m["ch"] - m["lastCard"], m["pad"] + 40, m)

        def test_a_shorter_lane_does_not_leave_an_empty_band(self):
            # The seed's Review lane is shorter than the others (which
            # reach the lanes' own max height).
            _phone(_qa.LONG)
            m = _pick("review")
            self.assertLess(m["laneH"], 640, "the seed's Review lane should be the short one: %s" % m)
            self.assertGreater(m["sh"], m["ch"], m)
            self.assertLessEqual(m["ch"] - m["lastCard"], m["pad"] + 40, m)

        def test_swiping_moves_the_height_with_the_lane(self):
            _phone(_qa.LONG)
            _pick("in_progress")
            cdp = _qa.H["cdp"]
            cdp.evaluate("(() => { const b = document.getElementById('board'),"
                         " l = b.querySelector(':scope > .lane.review');"
                         " b.scrollLeft += l.getBoundingClientRect().left - b.getBoundingClientRect().left; })()")
            time.sleep(0.5)
            m = cdp.evaluate(PHONE_MEASURE)
            self.assertEqual((m["cur"], m["status"]), ("review", "review"), m)
            self.assertLessEqual(m["boardH"] - m["laneH"], 12, m)

        def test_swimlane_rows_take_the_shown_cells_height(self):
            for theme in ("light", "dark"):
                for project, status in ((_qa.FEW, "done"), (_qa.FEW, "backlog"), (_qa.LONG, "review")):
                    with self.subTest(theme=theme, project=project, lane=status):
                        _phone(project, theme, {"group": "priority"})
                        m = _pick(status)
                        self.assertTrue(m["rows"], m)
                        for r in m["rows"]:
                            self.assertEqual(r["status"], status, r)
                            self.assertLessEqual(r["maxOther"], r["h"] + 1, r)
                            if not r["cards"]:
                                self.assertLess(r["h"], 60, "a tall empty cell: %s" % r)
            # The FEW seed has a row with no Done card but a Backlog one:
            # the case that showed a tall empty box.
            _phone(_qa.FEW, display={"group": "priority"})
            self.assertTrue(any(not r["cards"] for r in _pick("done")["rows"]))

        def test_list_layout_is_unchanged(self):
            # Stacked lanes, each as tall as its cards: none contained.
            _phone(_qa.LONG, display={"layout": "list"})
            contained = _qa.H["cdp"].evaluate(
                "[...document.querySelectorAll('#board .lane')].filter(l => getComputedStyle(l).contain !== 'none')"
                ".map(l => l.dataset.status)")
            self.assertEqual(contained, [])


if __name__ == "__main__":
    unittest.main()
