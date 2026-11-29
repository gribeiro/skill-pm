"""Design pass 2 follow-up (design-sheet-dialogs; docs/design/pass-2.md,
section 6): the task sheet's reading order and Model fields, the grouped
shortcuts dialog (keys-help.js) and the command menu's footer copy.
Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1."""
import json
import re
import time
import unittest

from pmtool import board_assets, db
from tests import board_files

read = board_files.read


class TestSheetFields(unittest.TestCase):
    """Model and Size are fields of the sheet's grid, under Status,
    Priority, Owner and Sprint; the routed model is one line, the help a
    disclosure."""

    def test_model_and_size_join_the_field_grid(self):
        js = read("task-model.js")
        self.assertIn('var grid = $("detail-status").closest(".controls");', js)
        self.assertIn("grid.append(m.wrap, z.wrap);", js)
        self.assertIn("grid.after(sec);", js)
        self.assertNotIn('el("h3", null, "Model")', js)
        self.assertNotIn("A model set here wins over the routing rules in Settings > Models.", js)

    def test_how_models_are_chosen(self):
        js = read("task-model.js")
        self.assertIn('el("summary", null, "How models are chosen")', js)
        self.assertIn("First answer wins: a model set on this task; then the first rule in Settings > Models", js)

    def test_status_wears_its_lane_edge(self):
        self.assertIn("statusSel.dataset.status = t.status;", read("detail.js"))
        css = read("css/080-detail.css")
        for st, tok in (("in_progress", "progress"), ("review", "review"), ("blocked", "blocked"),
                        ("done", "done")):
            self.assertIn('#detail-status[data-status="%s"] { --lane-edge: var(--status-%s); }' % (st, tok), css)

    def test_dates_in_figures_not_mono(self):
        self.assertIn('["Created", when(t.created), "fig"]', read("detail.js"))
        self.assertIn(".fields dd.fig { font-family: var(--font-figures);", read("css/080-detail.css"))

    def test_labels_sit_in_the_top_block(self):
        self.assertIn(".sheet section.labels-edit { border-top: 0; padding-top: 0; }", read("css/080-detail.css"))


class TestShortcutGroups(unittest.TestCase):
    """keys-help.js names built-in sections by title: each must exist."""

    def test_every_named_section_exists(self):
        js = read("keys-help.js")
        titles = [t for _, t, _ in board_assets.shortcut_sections()]
        named = re.findall(r'"([^"]+)"', js[js.index("var GROUPS"):js.index("];", js.index("var GROUPS"))])
        groups = {"keys-g-board", "keys-g-cards", "keys-g-pages", "Anywhere and on the board", "Cards",
                  "Pages and dialogs"}
        for name in named:
            if name in groups:
                continue
            with self.subTest(section=name):
                self.assertTrue(any(t == name or t.startswith(name + " (") for t in titles), name)

    def test_module_is_small_and_wired(self):
        js = read("keys-help.js")
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertIn('feature({ name: "keys-help"', js)


class TestCommandMenuFooter(unittest.TestCase):
    def test_footer_copy(self):
        html = read("index.html")
        foot = re.search(r'<p class="cmdk-foot"[^>]*>(.*?)</p>', html).group(1)
        text = re.sub(r"<[^>]+>", "", foot).replace("&uarr;", "↑").replace("&darr;", "↓")
        self.assertEqual(" ".join(text.split()), "↑ ↓ to choose, Enter to run, Esc to close")
        self.assertNotIn("&middot;", foot)


# ------------------------------------------------------------ Chrome

def _browser():
    from tests.test_board_leftovers_4 import BROWSER, Browser
    return BROWSER, Browser


def prepare(conn):
    from pmtool import routing
    active = db.active_sprint(conn, "demo")
    db.add_task(conn, "demo", "steer-me", "Steer me from the sheet", labels=["design", "board"],
                priority="P1", owner="worker", sprint=active["name"] if active else None, size="M",
                detail="\n\n".join(["A long paragraph of detail, line %d, so the brief runs past "
                                    "the first screen of the sheet." % i for i in range(12)]))
    routing.add_rule(conn, "demo", "opus", labels=["design"])


OPEN = ("(() => { const n = document.querySelector('.card-title[data-id=\"demo--steer-me\"]');"
        " n.scrollIntoView({block: 'center'}); return 1; })()")
BOTTOM = "(sel => { const n = document.querySelector(sel); return n ? n.getBoundingClientRect().bottom : 1e9; })(%s)"


@unittest.skipUnless(_browser()[0], "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = _browser()[1](cls, n_tasks=12, prepare=prepare)

    def scheme(self, s):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": s}])

    def open_sheet(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("!!document.querySelector('.card-title[data-id=\"demo--steer-me\"]')")
        b.js(OPEN)
        b.click(*b.center('.card-title[data-id="demo--steer-me"]'))
        b.wait("document.getElementById('detail').open")
        b.wait("document.getElementById('detail-route-why').textContent.startsWith('Model: opus')", 8)

    def test_first_screen_at_1440(self):
        b = self.b
        b.size(1440, 900)
        self.scheme("light")
        self.open_sheet()
        for sel in ("#detail-status", "#detail-priority", "#detail-owner", "#detail-sprint-wrap", "#detail-model",
                    "#detail-size", "#detail-route-why", "#detail-labels", "#detail-label-new"):
            with self.subTest(sel=sel):
                self.assertLessEqual(b.js(BOTTOM % json.dumps(sel)), 900)
        # The reading order is the keyboard order.
        order = b.js("[...document.querySelectorAll('#detail select, #detail summary, #detail input, "
                     "#detail textarea')].map(n => n.id || n.tagName)")
        want = ["detail-status", "detail-priority", "detail-owner", "detail-sprint", "detail-model",
                "detail-size", "SUMMARY", "detail-label-new", "detail-notes"]
        self.assertEqual([x for x in order if x in want], want)
        self.assertEqual(b.js("document.getElementById('detail-status').dataset.status"), "backlog")

    def test_edit_in_progress_survives_a_poll(self):
        b = self.b
        b.size(1440, 900)
        self.scheme("dark")
        self.open_sheet()
        b.js("document.querySelector('#detail-route summary').click(), 1")
        b.js("(() => { const i = document.getElementById('detail-label-new'); i.focus();"
             " i.value = 'half-typ'; return 1; })()")
        conn = db.connect(b.db_path)
        try:
            db.update_task(conn, "demo", "steer-me", owner="you")
        finally:
            conn.close()
        b.wait("document.getElementById('detail-owner').value === 'you'", 15)
        self.assertEqual(b.js("document.getElementById('detail-label-new').value"), "half-typ")
        self.assertEqual(b.js("document.activeElement.id"), "detail-label-new")
        self.assertTrue(b.js("document.querySelector('#detail-route details').open"))
        b.key("Escape")

    def test_shortcuts_fit_and_group(self):
        b = self.b
        for w, h in ((1440, 900), (390, 844)):
            for s in ("light", "dark"):
                with self.subTest(width=w, scheme=s):
                    b.size(w, h)
                    self.scheme(s)
                    b.open("/?project=demo")
                    b.js("document.activeElement && document.activeElement.blur(), 1")
                    b.key("?", shift=True)
                    b.wait("document.getElementById('shortcuts').open")
                    time.sleep(0.3)
                    r = b.js("(() => { const r = document.getElementById('shortcuts').getBoundingClientRect();"
                             " return [r.top, r.bottom, document.documentElement.scrollWidth - innerWidth]; })()")
                    self.assertGreaterEqual(r[0], 0)
                    self.assertLessEqual(r[1], h)
                    self.assertLessEqual(r[2], 0)
                    heads = b.js("[...document.querySelectorAll('#shortcuts .keys-group-h')].map(n => n.textContent)")
                    self.assertEqual(heads, ["Anywhere and on the board", "Cards", "Pages and dialogs"])
                    if w == 1440:
                        # The first group, Anywhere and on the board, is whole on the first screen.
                        self.assertLessEqual(b.js(BOTTOM % json.dumps("#keys-g-board")), h)
                    text = b.js("document.getElementById('shortcuts').innerText")
                    self.assertRegex(text, r"M\s*\n?\s*Simple view on or off")
                    b.key("Escape")
                    time.sleep(0.3)


if __name__ == "__main__":
    unittest.main()
