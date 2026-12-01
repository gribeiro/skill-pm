"""status-duplicate-count-and-repeats: the board's small repeats. The
pm status counting rule itself is tested in tests/test_reopened_duplicates.py
(pm status counts by db.count_tasks, as every other count).

- A done duplicate's card says "Duplicate of ..." once (relations.js hides
  pm's own note when the relation line shows it).
- The phone's Filters disclosure lists Roadmap in page order (roadmap.js
  puts its row before Insights; filters-order.js moves it with the other
  page links).
- A Needs you row with no task is named title, badge, question (needs.js).

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1."""
import json
import time
import unittest

from pmtool import db, relations, squad_messages as sm
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read
P = "demo"


class TestRepeatsStatic(unittest.TestCase):
    def test_duplicate_note_hidden_by_the_relation_line(self):
        js = read("relations.js")
        self.assertIn("function hideRepeatedNote(c, t)", js)
        self.assertIn('"Duplicate of " + t.duplicate_of', js)

    def test_roadmap_row_is_a_folded_page_link_before_insights(self):
        self.assertIn("#roadmap-open", read("filters-order.js"))
        self.assertIn('$("insights-open") || $("settings-open")', read("roadmap.js"))

    def test_rows_without_a_task_are_named_like_task_rows(self):
        self.assertIn("function itemName(item)", read("needs.js"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        text = entry("status-duplicate-count-and-repeats")
        self.assertIn("1 duplicate left out", text)
        self.assertIn("Roadmap", text)


def seed(conn):
    S = db.active_sprint(conn, P)["name"]
    db.add_task(conn, P, "dup-a", "Keep the export", sprint=S, priority="P2")
    db.update_task(conn, P, "dup-a", status="done")
    db.add_task(conn, P, "dup-b", "Export again", sprint=S, priority="P2")
    relations.relate(conn, P, "dup-b", "duplicate", "dup-a", force=True)
    sm.ask(conn, P, "web", {"questions": [{"header": "Footer", "question": "Keep the old footer links?",
                                           "options": [{"label": "Keep", "description": "As they are"},
                                                       {"label": "Drop", "description": "Remove them"}]}]})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRepeatsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=seed)

    def test_duplicate_card_says_it_once(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=" + P)
        sel = '.card[data-slug="dup-b"]'
        b.wait("!!document.querySelector(%s + ' .rel-dup')" % json.dumps(sel), 10)
        text = b.js("document.querySelector(%s).innerText" % json.dumps(sel))
        self.assertEqual(text.count("Duplicate of"), 1, text)
        self.assertIn("Duplicate of Keep the export", text)

    def test_phone_filters_list_roadmap_in_page_order(self):
        b = self.b
        b.size(390, 844, touch=True)
        b.open("/?project=" + P)
        b.wait("!document.getElementById('filters-toggle').hidden")
        b.click(*b.center("#filters-toggle"))
        b.wait("document.querySelector('header.top').classList.contains('filters-open')", 5)
        time.sleep(0.3)
        ids = b.js("[...document.querySelectorAll('header.top .bar > *')].filter(n => n.offsetParent)"
                   ".map(n => n.id).filter(id => /-open$/.test(id))")
        self.assertIn("roadmap-open", ids, ids)
        self.assertLess(ids.index("roadmap-open"), ids.index("insights-open"), ids)
        self.assertLess(ids.index("roadmap-open"), ids.index("settings-open"), ids)
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        b.shot("phone-filters-roadmap-390")

    def test_squad_question_row_names_the_squad(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=" + P)
        b.js("sessionStorage.setItem('pm-needs-expanded', '1'), 1")
        b.open("/?project=" + P)
        b.wait("!!document.querySelector('#needs-list .needs-row[data-key=\"squad:web\"]')", 10)
        name = b.js("document.querySelector('#needs-list .needs-row[data-key=\"squad:web\"]').getAttribute('aria-label')")
        self.assertTrue(name.startswith("Squad web, Question, "), name)
        self.assertIn("Keep the old footer links?", name)


if __name__ == "__main__":
    unittest.main()
