"""Design pass 2 on the list surfaces (design-inbox-triage-kb,
docs/design/pass-2.md section 6): one unread mark on an Inbox row (the dot,
read out as "Unread", no "New" word), no visible "Waiting on you (12)" label
under a line that already says it, Knowledge list titles in the text colour,
an entry's facts on one meta line, Triage's "Found during" link quiet in a
row. The Chrome checks need PM_BROWSER_TESTS=1."""
import os
import re
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_plugin_support import REAL_BUILTIN_DIR

KB_STATIC = os.path.join(REAL_BUILTIN_DIR, "kb", "static")


def kb_file(name):
    with open(os.path.join(KB_STATIC, name), encoding="utf-8") as f:
        return f.read()


class Source(unittest.TestCase):
    def test_inbox_has_one_unread_mark(self):
        rows = board_files.read("inbox-rows.js")
        self.assertNotIn('"New"', rows)
        self.assertNotIn('"New: "', rows)
        self.assertNotIn("isNew", rows + board_files.read("inbox-view.js"))
        self.assertEqual(rows.count('el("span", "sr-only", "Unread: ")'), 2)  # an item, a merged task
        self.assertIn('" new"', rows)  # a read roll-up that newer merges joined

    def test_waiting_heading_is_for_screen_readers(self):
        view = board_files.read("inbox-view.js")
        self.assertIn('el("h3", s[0] === "waiting" ? "sr-only" : null)', view)
        self.assertIn('sec.setAttribute("aria-labelledby", sh.id)', view)

    def test_kb_titles_and_meta_line(self):
        css = kb_file("kb.css")
        self.assertRegex(css, r"\.kb-row-title \{[^}]*color: var\(--fg\)")
        self.assertRegex(css, r"\.kb-row-title:hover, \.kb-row-title:focus-visible \{[^}]*color: var\(--accent\)")
        lst = kb_file("kb-list.js")
        self.assertNotIn("badge kb-kind-badge", lst + kb_file("kb-entry.js"))
        entry = kb_file("kb-entry.js")
        self.assertIn('el("p", "meta-line kb-facts")', entry)
        self.assertNotIn('" · "', entry)

    def test_triage_row_link_is_quiet(self):
        css = board_files.read("css/320-triage.css")
        self.assertIn(".triage-row button.triage-task { color: var(--muted); }", css)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InboxInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20)

    def test_one_mark_names_and_one_meta_line(self):
        b = self.b
        for w, h in ((1440, 900), (390, 844)):
            with self.subTest(width=w):
                b.size(w, h, touch=w < 641)
                b.open("/inbox?project=demo")
                b.wait("document.querySelectorAll('#inbox-view .inbox-item[data-unread=true]').length > 0")
                # No "New" word anywhere on a row; "N new" only on a roll-up.
                words = b.js("[...document.querySelectorAll('#inbox-view .inbox-new')].map(n => n.textContent)")
                self.assertFalse([x for x in words if not re.match(r"^\d+ new$", x)], words)
                # The dot is the mark, and it has a name: the row's name starts "Unread: ".
                names = b.js("[...document.querySelectorAll('#inbox-view .inbox-item[data-unread=true] > .inbox-line > .inbox-row')]"
                             ".map(n => n.querySelector('.inbox-title').textContent)")
                self.assertTrue(names and all(n.startswith("Unread: ") for n in names), names)
                dots = b.js("[...document.querySelectorAll('#inbox-view .inbox-item[data-unread=true] > .inbox-line .inbox-dot')]"
                            ".every(d => getComputedStyle(d).backgroundColor !== 'rgba(0, 0, 0, 0)')")
                self.assertTrue(dots)
                # "Waiting on you" names its region but takes no line on screen.
                h = b.js("(() => { const s = document.querySelector('.inbox-sec[data-section=waiting]');"
                         " const h = document.getElementById(s.getAttribute('aria-labelledby'));"
                         " return [h.textContent, h.getBoundingClientRect().height]; })()")
                self.assertRegex(h[0], r"^Waiting on you \(\d+\)$")
                self.assertLessEqual(h[1], 1)
                self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                if w == 1440:
                    # A short sentence and its time share one line.
                    same = b.js("(() => { const r = [...document.querySelectorAll('#inbox-view .inbox-item > .inbox-line .inbox-text')]"
                                ".find(t => t.querySelector('.inbox-summary').textContent.length < 40);"
                                " const a = r.querySelector('.inbox-summary').getBoundingClientRect(),"
                                " m = r.querySelector('.inbox-meta').getBoundingClientRect();"
                                " return Math.abs(a.top - m.top) < 6 && m.left > a.right; })()")
                    self.assertTrue(same)


if __name__ == "__main__":
    unittest.main()
