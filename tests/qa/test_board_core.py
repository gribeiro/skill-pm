"""QA of Sprint 9's board core surfaces in a real (headless) browser.

Run from the repo root:

    python3 -m unittest discover -s tests/qa -t .

Every test drives headless Chrome over the DevTools protocol through
``scripts/qa/board_qa.py``: a throwaway PM_DB seeded with realistic data,
``pmtool.server.BoardServer`` on a free port, and the fake assistant
(``tests/fake_assistant.py``) or none at all. The real DB and the live
board on 8765 are never opened, and no model is ever called. The whole
module skips when Chrome is not installed.

Tests marked ``@unittest.expectedFailure`` are bugs filed by this QA task;
each names its bug slug. Once a bug is fixed on main the marker is removed
and a comment names the bug and the fix commit (all six board-core bugs
were fixed in 76df6bc, qa-fixes-s9-a). One test per delivered task's main path, plus an
edge case; the layout sweep (every surface x width x theme) is
``board_qa.py sweep`` and its results are in docs/qa/sprint-9/board-core.md.
"""

import json
import pathlib
import re
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_qa as qa  # noqa: E402

CHROME = qa.chrome_path()
P = qa.PROJECT


def setUpModule():
    if CHROME is None:
        raise unittest.SkipTest("Chrome is not installed: browser QA skipped")


class BoardCase(unittest.TestCase):
    """One seeded board + Chrome for the whole class."""

    offline = False
    b = None

    @classmethod
    def setUpClass(cls):
        if CHROME is None:
            raise unittest.SkipTest("Chrome is not installed")
        cls.b = qa.Board(offline=cls.offline)
        cls.b.__enter__()

    @classmethod
    def tearDownClass(cls):
        if cls.b is not None:
            cls.b.__exit__(None, None, None)
            cls.b = None

    def fresh(self, path="/", width=1440, theme="light", touch=None):
        b = self.b
        b.open("/", width=width, theme=theme, touch=touch, clear=True)
        if path != "/":
            b.open(path)
        b.wait("document.querySelector('.card') || document.querySelector('.inbox-view')")
        return b

    def blur(self):
        self.b.js("document.activeElement && document.activeElement.blur(); true")

    def lane_count(self, status):
        return int(self.b.js("(function(){var l=document.querySelector('.lane[data-status=\"%s\"]');"
                             "var c=l&&l.querySelector('h2 > span');return c?c.textContent.trim():'-1'})()"
                             % status))

    def painted(self, sel):
        """Whether ``sel`` is visible to the eye: shown, not clipped away
        by a visually-hidden ancestor, and topmost at its centre."""
        return bool(self.b.js("""(function(){var n=document.querySelector(%s);
          if(!n||!__qa.shown(n))return false;var r=n.getBoundingClientRect();
          for(var p=n.parentElement;p;p=p.parentElement){var q=p.getBoundingClientRect(),s=getComputedStyle(p);
            if(s.overflow!=='visible'&&(q.width<2||q.height<2))return false;}
          var t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
          return !!t&&(n.contains(t)||t.contains(n)||n.closest('a,button')===t.closest('a,button'));})()"""
                              % json.dumps(sel)))

    def no_page_errors(self):
        # Sprint 10 ignored "ResizeObserver loop completed with undelivered
        # notifications" here (seen once in test_saved_views, triage #37).
        # resizeobserver-loop-warning is fixed (1943a81, qa-fixes-s10-b
        # 384e0a8), so Sprint 11 QA removed the ignore: every window error
        # fails the test again.
        self.assertEqual(self.b.js("window.__qaErrors || []"), [])

    def assertNoOverflow(self, what=""):
        o = self.b.js("__qa.overflow()")
        self.assertLessEqual(o["page"], o["width"] + 1,
                             "%s overflows: %r" % (what, o["offenders"][:4]))


class BoardCore(BoardCase):

    # ------------------------------------------------ board-hide-closed-sprints

    def test_hide_closed_sprints(self):
        b = self.fresh()
        opts = b.js("Array.from(document.querySelectorAll('#sprint option')).map(o=>o.value)")
        self.assertNotIn("s:Sprint 1", opts)
        self.assertNotIn("s:Sprint 2", opts)
        self.assertIn("s:Sprint 3", opts)
        self.assertTrue(b.visible("#closed-note"))
        self.assertEqual(b.text("#closed-note-text"), "2 closed sprints hidden")
        # All sprints: the closed sprints' tasks stay hidden (lanes, search)
        b.js("var s=document.getElementById('sprint');s.value='';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.settle(0.4)
        self.assertFalse(b.js("!!document.querySelector('.card[data-id=\"%s\"]')"
                              % b.tid("s1-product-catalog")))
        self.assertTrue(b.js("!!document.querySelector('.card[data-id=\"%s\"]')"
                             % b.tid("payment-retry")))
        # Show closed (mouse): options and tasks come back, choice persisted
        done_before = self.lane_count("done")
        b.click("#closed-toggle")
        b.settle(0.4)
        opts = b.js("Array.from(document.querySelectorAll('#sprint option')).map(o=>o.value)")
        self.assertIn("s:Sprint 1", opts)
        # the Done lane gets the 7 tasks of the two closed sprints back
        self.assertEqual(self.lane_count("done"), done_before + 7)
        # Sprint 10 (board-prefs-server): the choice is a server-side pref
        # (prefs table, board.show-closed), no longer localStorage.
        self.assertEqual(self.show_closed_pref(), "true")
        self.assertTrue(b.visible("#closed-note") is False)
        b.reload()
        b.wait("document.querySelector('.card')")
        self.assertTrue(b.js("document.getElementById('closed-toggle').checked"))
        # Edge: a closed sprint is selected and closed ones get hidden again:
        # the picker falls back to the active sprint.
        b.js("var s=document.getElementById('sprint');s.value='s:Sprint 1';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.settle(0.4)
        b.click("#closed-toggle")
        b.settle(0.4)
        self.assertEqual(b.js("document.getElementById('sprint').value"), "s:Sprint 3")
        self.assertIn(self.show_closed_pref(want=(None, "false")), (None, "false"))
        self.no_page_errors()

    def show_closed_pref(self, want=("true",), timeout=6):
        """board.show-closed in the prefs table (None when unset), waiting
        up to ``timeout`` for the debounced PUT to bring one of ``want``."""
        deadline = time.monotonic() + timeout
        while True:
            rows = self.b.sql("SELECT value FROM prefs WHERE key='board.show-closed'")
            val = rows[0]["value"] if rows else None
            if val in want or time.monotonic() > deadline:
                return val
            time.sleep(0.2)

    # ------------------------------------------------ board-command-menu

    def test_command_menu_keyboard_only(self):
        b = self.fresh()
        b.update("checkout-summary", priority="P1")
        b.reload()
        b.wait("document.querySelector('.card')")
        b.focus_card("checkout-summary")
        b.key("k", "ctrl")
        b.wait("document.getElementById('cmdk').open")
        self.assertEqual(b.active()["id"], "cmdk-q")
        self.assertIn("Order summary panel", b.text("#cmdk-target"))
        b.wait("document.activeElement.id === 'cmdk-q'")
        b.type("priority P0")
        b.wait("document.getElementById('cmdk-q').value === 'priority P0'")
        b.settle(0.3)
        first = b.js("document.getElementById(document.getElementById('cmdk-q')"
                     ".getAttribute('aria-activedescendant')).textContent")
        self.assertIn("Set priority to P0", first)
        b.key("Enter")
        b.wait("!document.getElementById('cmdk').open")
        b.wait("document.activeElement && document.activeElement.dataset.id === %s"
               % json.dumps(b.tid("checkout-summary")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and b.task("checkout-summary")["priority"] != "P0":
            time.sleep(0.1)
        self.assertEqual(b.task("checkout-summary")["priority"], "P0")
        # Recent command first when empty (on a task where it still applies:
        # the menu hides "Set priority to P0" for a P0 task)
        b.update("payment-retry", priority="P1")
        b.wait("(function(){var n=document.querySelector('.card[data-id=\"%s\"] .pri');"
               "return n && /P1/.test(n.textContent)})()" % b.tid("payment-retry"), timeout=10)
        b.focus_card("payment-retry")
        b.key("k", "ctrl")
        b.wait("document.getElementById('cmdk').open")
        rows = b.js("Array.from(document.querySelectorAll('#cmdk-list [role=option]')).map(n=>n.textContent)")
        self.assertIn("Set priority to P0", rows[0])
        b.key("Escape")
        b.wait("!document.getElementById('cmdk').open")
        b.focus_card("checkout-summary")
        # Arrow keys move the active row
        b.key("k", "ctrl")
        b.wait("document.getElementById('cmdk').open")
        before = b.js("document.getElementById('cmdk-q').getAttribute('aria-activedescendant')")
        b.key("ArrowDown")
        after = b.js("document.getElementById('cmdk-q').getAttribute('aria-activedescendant')")
        self.assertNotEqual(before, after)
        # Edge: Esc closes without running anything, focus goes back
        b.key("Escape")
        b.wait("!document.getElementById('cmdk').open")
        self.assertEqual(b.active()["dataId"], b.tid("checkout-summary"))
        self.assertEqual(b.task("checkout-summary")["priority"], "P0")
        # Go to Squads from the menu, keyboard only
        b.key("k", "ctrl")
        b.wait("document.getElementById('cmdk').open")
        b.type("go to squads")
        b.settle(0.2)
        b.key("Enter")
        b.wait("location.pathname.indexOf('/squads') === 0")
        self.no_page_errors()

    def test_command_menu_phone_button(self):
        b = self.fresh(width=390)
        b.click("#filters-toggle")
        b.settle(0.3)
        self.assertTrue(b.visible("#cmdk-open"))
        b.click("#cmdk-open")
        b.wait("document.getElementById('cmdk').open")
        self.assertEqual(b.js("__qa.outside('#cmdk .cmdk')"), [])
        b.key("Escape")
        b.wait("!document.getElementById('cmdk').open")

    # ------------------------------------------------ board-quick-edits

    def test_quick_edits_keyboard_and_undo(self):
        b = self.fresh()
        b.update("newsletter-signup", priority="P2", status="backlog")
        b.reload()
        b.wait("document.querySelector('.card')")
        b.focus_card("newsletter-signup")
        b.key("p")
        b.wait("!document.getElementById('quick-menu').hidden")
        checked = b.js("Array.from(document.querySelectorAll('#quick-menu [aria-checked=true]')).map(n=>n.dataset.value)")
        self.assertEqual(checked, ["P2"])
        b.key("1")
        b.wait("!document.getElementById('undo-toast').hidden")
        self.assertEqual(b.task("newsletter-signup")["priority"], "P0")
        self.assertIn("to P0", b.text("#undo-text"))
        self.assertEqual(b.active()["dataId"], b.tid("newsletter-signup"))
        b.key("z", "ctrl")
        b.settle(0.8)
        self.assertEqual(b.task("newsletter-signup")["priority"], "P2")
        # S + arrows + Enter
        b.focus_card("newsletter-signup")
        b.key("s")
        b.wait("!document.getElementById('quick-menu').hidden")
        b.key("ArrowDown")
        b.key("Enter")
        b.settle(0.8)
        self.assertEqual(b.task("newsletter-signup")["status"], "in_progress")
        b.key("z", "ctrl")
        b.settle(0.8)
        self.assertEqual(b.task("newsletter-signup")["status"], "backlog")
        # Edge: Shift+F10 menu, Esc closes it and focus goes back to the card
        b.focus_card("newsletter-signup")
        b.key("F10", "shift")
        b.wait("!document.getElementById('quick-menu').hidden")
        acts = b.js("Array.from(document.querySelectorAll('#quick-menu [role^=menuitem]')).map(n=>n.dataset.act)")
        for a in ("open", "status", "priority", "owner", "copy"):
            self.assertIn(a, acts)
        b.key("Escape")
        b.wait("document.getElementById('quick-menu').hidden")
        self.assertEqual(b.active()["dataId"], b.tid("newsletter-signup"))
        self.no_page_errors()

    def test_quick_edits_mouse_right_click_and_undo_button(self):
        b = self.fresh()
        b.update("stock-alerts", status="backlog", owner="pm")
        b.reload()
        b.wait("document.querySelector('.card')")
        b.click(b.card_sel("stock-alerts", part=".meta"), button="right")
        b.wait("!document.getElementById('quick-menu').hidden")
        self.assertEqual(b.js("__qa.outside('#quick-menu')"), [])
        b.click('#quick-menu [data-act="owner"]')
        b.wait("document.getElementById('quick-menu').dataset.kind === 'owner'")
        b.click('#quick-menu [data-value="worker"]')
        b.wait("!document.getElementById('undo-toast').hidden")
        self.assertEqual(b.task("stock-alerts")["owner"], "worker")
        b.click("#undo-btn")
        b.settle(0.8)
        self.assertEqual(b.task("stock-alerts")["owner"], "pm")
        # Edge: hover + key acts on the card under the pointer
        self.blur()
        b.hover(b.card_sel("stock-alerts", part=".meta"))
        b.key("a")
        b.wait("!document.getElementById('quick-menu').hidden")
        self.assertEqual(b.js("document.getElementById('quick-menu').dataset.kind"), "owner")
        b.key("Escape")
        self.no_page_errors()

    # ------------------------------------------------ sprint-burnup

    def test_burnup_graph(self):
        b = self.fresh()
        b.wait("!document.getElementById('burnup').hidden")
        summary = b.text("#burnup-summary")
        self.assertRegex(summary, r"\d+ of \d+ done")
        svg = b.js("(function(){var s=document.querySelector('#burnup-body svg');"
                   "return s?[s.getAttribute('role'),s.getAttribute('aria-labelledby'),"
                   "s.querySelectorAll('path').length]:null})()")
        self.assertIsNotNone(svg)
        self.assertEqual(svg[0], "img")
        self.assertEqual(svg[1], "burnup-summary")
        self.assertGreaterEqual(svg[2], 3)
        # closed sprint: the whole sprint
        b.click("#closed-toggle")
        b.js("var s=document.getElementById('sprint');s.value='s:Sprint 1';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.wait("/4 of 4 done/.test(document.getElementById('burnup-summary').textContent)")
        # Edge: phone folds the strip, no overflow
        b.open("/", width=390)
        self.assertNoOverflow("phone board with the burn-up")
        self.no_page_errors()

    # qa-bug-burnup-strip-count-mismatch, fixed in 76df6bc
    def test_burnup_counts_match_sprint_strip(self):
        b = self.fresh()
        b.wait("!document.getElementById('burnup').hidden")
        strip = re.search(r"(\d+)/(\d+) done", b.text("#sprint-strip"))
        burn = re.search(r"(\d+) of (\d+) done", b.text("#burnup-summary"))
        self.assertEqual(strip.groups(), burn.groups(),
                         "strip %s vs burn-up %s" % (strip.group(0), burn.group(0)))

    # ------------------------------------------------ board-new-task

    def test_new_task_form(self):
        b = self.fresh()
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        self.assertEqual(b.active()["id"], "create-title")
        self.assertEqual(b.js("document.getElementById('create-sprint').value"), "Sprint 3")
        b.type("Add a size guide to product pages")
        b.settle(0.2)
        self.assertEqual(b.js("document.getElementById('create-slug').value"),
                         "add-a-size-guide-to-product-pages")
        b.key("Enter", "ctrl")
        b.wait("!document.getElementById('create').open")
        t = b.task("add-a-size-guide-to-product-pages")
        self.assertIsNotNone(t)
        self.assertEqual((t["status"], t["sprint"]), ("backlog", "Sprint 3"))
        ev = b.sql("SELECT data FROM events WHERE kind='task_add' AND task_id=?",
                   (t["id"],))
        self.assertEqual(json.loads(ev[0]["data"]).get("source"), "local-board")
        b.wait("!!document.querySelector('.card[data-id=\"%s\"]')" % t["id"])
        # Edge: Esc after typing asks first; Discard closes, nothing created
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        b.type("Something I will throw away")
        b.key("Escape")
        b.wait("!document.getElementById('create-confirm').hidden")
        self.assertTrue(b.js("document.getElementById('create').open"))
        b.click("#create-discard")
        b.wait("!document.getElementById('create').open")
        self.assertIsNone(b.task("something-i-will-throw-away"))
        # Edge: empty title shows an inline error
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        b.key("Enter", "ctrl")
        b.wait("!document.getElementById('create-title-err').hidden")
        b.key("Escape")
        b.wait("!document.getElementById('create').open", quiet=True)
        self.no_page_errors()

    # ------------------------------------------------ board-request-assistant

    def test_ask_the_pm_with_fake_assistant(self):
        b = self.fresh()
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask') && document.getElementById('ask').open")
        self.assertEqual(b.active()["id"], "ask-text")
        order = b.js("Array.from(document.querySelectorAll('#ask .ask-actions button')).map(n=>n.id)")
        self.assertEqual(order[-1], "ask-send", "primary button last")
        b.type("Add dark mode to the order history page")
        b.key("Enter", "ctrl")
        b.wait("document.getElementById('ask-result-h')", timeout=20)
        reqs = b.sql("SELECT * FROM requests ORDER BY id DESC LIMIT 1")
        self.assertEqual(reqs[0]["body"], "Add dark mode to the order history page")
        slugs = json.loads(reqs[0]["task_slugs"])
        self.assertEqual(len(slugs), 1)
        self.assertIsNotNone(b.task(slugs[0]))
        text = b.js("document.getElementById('ask').innerText")
        self.assertIn("What happens next".upper(), text.upper())
        # Undo deletes the filed (untouched) task
        b.click("#ask-undo")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and b.task(slugs[0]) is not None:
            time.sleep(0.2)
        self.assertIsNone(b.task(slugs[0]))
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")
        # Edge: "Write the task myself" carries the text to the New task form
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask').open")
        b.type("Gift wrap option at checkout")
        b.click("#ask-myself")
        b.wait("document.getElementById('create').open")
        self.assertIn("Gift wrap option at checkout",
                      b.js("document.getElementById('create-title').value + ' ' + "
                           "document.getElementById('create-detail').value"))
        b.click("#create-cancel")
        b.wait("document.getElementById('create-confirm') && "
               "(!document.getElementById('create').open || "
               "!document.getElementById('create-confirm').hidden)")
        if b.js("document.getElementById('create').open"):
            b.click("#create-discard")
        self.no_page_errors()

    # qa-bug-ask-result-sprint-sprint, fixed in 76df6bc
    def test_ask_result_says_sprint_once(self):
        b = self.fresh()
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask').open")
        b.type("Add a returns page")
        b.key("Enter", "ctrl")
        b.wait("document.getElementById('ask-result-h')", timeout=20)
        text = b.js("document.getElementById('ask').innerText")
        b.key("Escape")
        self.assertNotIn("Sprint Sprint", text)

    # ------------------------------------------------ task-labels

    def test_labels_chips_filter_and_edit(self):
        b = self.fresh()
        chips = b.js("Array.from(document.querySelectorAll('.card[data-id=\"%s\"] .label-chip'))"
                     ".map(n=>n.textContent)" % b.tid("long-names"))
        self.assertIn("bug", chips)
        self.assertTrue(b.js("!!document.querySelector('.card[data-id=\"%s\"] .label-more')"
                             % b.tid("long-names")))
        # filter from the URL
        b.open("/?label=payments")
        b.settle(0.4)
        ids = b.js("Array.from(document.querySelectorAll('.card')).map(n=>n.dataset.id)")
        self.assertTrue(ids)
        for i in ids:
            slug = i.split("--", 1)[1]
            self.assertIn("payments", b.task(slug)["labels"], slug)
        self.assertEqual(b.js("document.getElementById('filter-label').value"), "payments")
        # add a label in the detail sheet (keyboard)
        b.open("/", clear=True)
        b.focus_card("refund-flow")
        b.key("Enter")
        b.wait("document.getElementById('detail').open")
        b.js("document.getElementById('detail-label-new').focus();true")
        b.type("Support")
        b.key("Enter")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and "support" not in b.task("refund-flow")["labels"]:
            time.sleep(0.1)
        self.assertIn("support", b.task("refund-flow")["labels"])  # lowercased
        b.key("Escape")
        # Edge: a long label is truncated inside the card, not overflowing it
        over = b.js("(function(){var n=Array.from(document.querySelectorAll('.label-chip'))"
                    ".find(x=>x.textContent===%s);var c=n.closest('.card').getBoundingClientRect();"
                    "return n.getBoundingClientRect().right - c.right})()" % json.dumps(qa.LONG_LABEL))
        self.assertLessEqual(over, 0)
        self.no_page_errors()

    # qa-bug-label-chip-no-ellipsis, fixed in 76df6bc
    def test_long_label_chip_shows_ellipsis(self):
        b = self.fresh()
        r = b.js("(function(){var n=Array.from(document.querySelectorAll('.card .label-chip'))"
                 ".find(x=>x.textContent===%s);var s=getComputedStyle(n);"
                 "return [n.scrollWidth>n.clientWidth+1, s.display]})()" % json.dumps(qa.LONG_LABEL))
        truncated, display = r
        self.assertTrue(truncated, "the long label fits: nothing to check")
        # text-overflow: ellipsis does nothing on a flex container's text
        self.assertNotIn("flex", display, "truncated without an ellipsis")

    # ------------------------------------------------ board-display-options

    def test_display_options(self):
        b = self.fresh()
        self.blur()
        b.key("V", "shift")
        b.wait("!document.getElementById('display-pop').hidden")
        b.js("var s=document.getElementById('display-group');s.value='priority';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.wait("document.querySelectorAll('.swimlane').length >= 3")
        # "Show empty groups" is enabled now: readable
        self.assertFalse(b.js("document.getElementById('display-empty').disabled"))
        self.assertEqual(b.js("__qa.contrast('#display-pop')"), [])
        b.key("Escape")
        # stored server-side, applied after a reload with no local cache
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not b.sql("SELECT * FROM prefs WHERE project=?", (P,)):
            time.sleep(0.1)
        rows = b.sql("SELECT value FROM prefs WHERE project=?", (P,))
        self.assertTrue(rows)
        self.assertIn('"priority"', rows[0]["value"])
        b.js("localStorage.clear();true")
        b.reload()
        b.wait("document.querySelectorAll('.swimlane').length >= 3")
        # Ctrl+B: list layout and back
        self.blur()
        b.key("b", "ctrl")
        b.wait("document.getElementById('board').dataset.layout === 'list'")
        b.key("b", "ctrl")
        b.wait("!document.getElementById('board').dataset.layout")
        # keyboard move still works while grouped
        b.focus_card("checkout-coupon-field")
        b.key("s")
        b.wait("!document.getElementById('quick-menu').hidden")
        b.key("Escape")
        # Edge: Reset to default
        self.blur()
        b.key("V", "shift")
        b.wait("!document.getElementById('display-pop').hidden")
        b.click("#display-pop .display-reset")
        b.wait("document.querySelectorAll('.swimlane').length === 0")
        b.key("Escape")
        self.no_page_errors()

    # ------------------------------------------------ board-saved-views

    def test_saved_views(self):
        b = self.fresh()
        self.blur()
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        names = b.js("Array.from(document.querySelectorAll('#views-pop .views-item')).map(n=>n.textContent)")
        for n in ("Needs me", "Running now", "Recently done"):
            self.assertTrue(any(n in x for x in names), n)
        # pick "Running now": only the running task
        b.js("Array.from(document.querySelectorAll('#views-pop .views-item'))"
             ".find(n=>/Running now/.test(n.textContent)).click();true")
        b.settle(0.6)
        ids = b.js("Array.from(document.querySelectorAll('.card')).map(n=>n.dataset.id)")
        self.assertEqual(ids, [b.tid("payment-retry")])
        # save the current filters as a view
        b.open("/?label=payments", clear=True)
        self.blur()
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        b.js("Array.from(document.querySelectorAll('#views-pop .views-act'))"
             ".find(n=>/Save current/.test(n.textContent)).click();true")
        b.wait("document.querySelector('#views-pop .views-form input')")
        b.js("document.querySelector('#views-pop .views-form input').focus();true")
        b.type("Payments")
        b.key("Enter")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not b.sql("SELECT * FROM views WHERE name='Payments'"):
            time.sleep(0.1)
        v = b.sql("SELECT * FROM views WHERE name='Payments'")
        self.assertTrue(v)
        self.assertIn("payments", v[0]["definition"])
        b.key("Escape")
        # Edge: the view is in the URL (bookmarkable): a fresh tab gets it
        url = b.js("location.pathname + location.search")
        b.open("/", clear=True)
        b.open(url)
        b.settle(0.4)
        self.assertEqual(b.js("document.getElementById('filter-label').value"), "payments")
        self.no_page_errors()

    # ------------------------------------------------ board-inbox

    def test_inbox(self):
        b = self.fresh("/inbox")
        b.wait("document.querySelector('.inbox-row')")
        # Sprint 10 (inbox-important-only): the line reads "N waiting on
        # you · M unread"; what waits on you can't be marked read.
        # PM decision (comment #24 on qa-bug-inbox-badge-counts-waiting-
        # only): the header badge and the tab title count only what waits
        # on the user, not the unread items. Sprint 11 QA: asserted
        # exactly (badge == the API's waiting == the Waiting section's
        # items), not just "contains the digits".
        sub = b.js("document.querySelector('.inbox-sub').textContent")
        m = re.search(r"(\d+) unread", sub)
        self.assertTrue(m, sub)
        n = int(m.group(1))
        w = re.match(r"(\d+) waiting on you", sub)
        st, data = b.api("GET", "/api/inbox?project=%s" % P)
        self.assertEqual(st, 200)
        waiting = int(w.group(1)) if w else 0
        self.assertEqual(waiting, data["waiting"])
        badge = b.js("(function(){var c=document.querySelector('#inbox-open .count');"
                     "return c && !c.hidden && c.textContent.trim() ? Number(c.textContent) : 0})()")
        self.assertEqual(badge, data["waiting"], "badge %r vs waiting %r (unread %r)"
                         % (badge, data["waiting"], data["unread"]))
        self.assertEqual(badge, len([i for i in data["items"] if i.get("section") == "waiting"]))
        title = re.match(r"\((\d+)\) ", b.js("document.title"))
        self.assertEqual(int(title.group(1)) if title else 0, data["waiting"])
        if data["unread"] != data["waiting"]:
            self.assertNotEqual(badge, data["unread"])
        # (the row's actions show on hover)
        b.hover(".inbox-sec:not([data-section=waiting]) .inbox-item .inbox-row")
        b.settle(0.3)
        b.click(".inbox-sec:not([data-section=waiting]) .inbox-item .inbox-act")
        b.wait("(document.querySelector('.inbox-sub').textContent.match(/(\\d+) unread/)||[0,0])[1] == %d" % (n - 1))
        self.assertEqual(len(b.sql("SELECT * FROM inbox_state WHERE read_at IS NOT NULL")), 1)
        # H snoozes (keyboard)
        b.js("document.querySelector('.inbox-row').focus();true")
        b.key("h")
        b.wait("document.querySelector('.inbox-menu') && __qa.shown(document.querySelector('.inbox-menu'))")
        b.key("Enter")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not b.sql("SELECT * FROM inbox_state WHERE snoozed_until IS NOT NULL"):
            time.sleep(0.1)
        self.assertTrue(b.sql("SELECT * FROM inbox_state WHERE snoozed_until IS NOT NULL"))
        # Edge: mark all read empties the count and the title
        b.click(".inbox-all")
        b.wait("!/unread/.test(document.querySelector('.inbox-sub').textContent)")
        # reading everything leaves the badge alone: it counts what waits
        st, data = b.api("GET", "/api/inbox?project=%s" % P)
        self.assertEqual(b.js("(function(){var c=document.querySelector('#inbox-open .count');"
                              "return c && !c.hidden && c.textContent.trim() ? Number(c.textContent) : 0})()"),
                         data["waiting"])
        if not w:
            self.assertEqual(b.text(".inbox-sub"), "All read")
            self.assertNotRegex(b.js("document.title"), r"^\(\d+\)")
        self.no_page_errors()

    # ------------------------------------------------ board-bulk-edit

    def test_bulk_edit(self):
        b = self.fresh()
        for s in ("checkout-coupon-field", "stock-alerts"):
            b.update(s, priority="P2")
        b.reload()
        b.wait("document.querySelector('.card')")
        b.focus_card("checkout-coupon-field")
        b.key("x")
        b.focus_card("stock-alerts")
        b.key("x")
        b.wait("!document.getElementById('bulk-bar').hidden")
        self.assertIn("2 selected", b.text("#bulk-bar .bulk-count"))
        b.key("p")
        b.wait("!document.getElementById('quick-menu').hidden || "
               "!document.getElementById('bulk-menu').hidden")
        b.key("1")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and b.task("stock-alerts")["priority"] != "P0":
            time.sleep(0.1)
        self.assertEqual([b.task(s)["priority"] for s in ("checkout-coupon-field", "stock-alerts")],
                         ["P0", "P0"])
        # one undo reverts the whole batch
        b.key("z", "ctrl")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and b.task("stock-alerts")["priority"] != "P2":
            time.sleep(0.1)
        self.assertEqual([b.task(s)["priority"] for s in ("checkout-coupon-field", "stock-alerts")],
                         ["P2", "P2"])
        # Edge: Esc clears the selection
        b.focus_card("stock-alerts")
        b.key("Escape")
        b.wait("document.getElementById('bulk-bar').hidden")
        self.no_page_errors()

    # ------------------------------------------------ task-relations

    def test_relations_ui(self):
        b = self.fresh()
        card = b.js("document.querySelector('.card[data-id=\"%s\"]').innerText"
                    % b.tid("checkout-redesign"))
        self.assertIn("1 of 3 done", card)
        self.assertTrue(b.js("!!document.querySelector('.card[data-id=\"%s\"] .rel-bar')"
                             % b.tid("checkout-redesign")))
        kid = b.js("document.querySelector('.card[data-id=\"%s\"]').innerText"
                   % b.tid("checkout-summary"))
        self.assertIn("Redesign the checkout", kid)
        b.click(b.card_sel("checkout-redesign"))
        b.wait("document.getElementById('detail').open")
        b.wait("document.querySelector('#detail .rel')")
        rel = b.js("document.querySelector('#detail .rel').innerText")
        for t in ("Address form with validation", "Order summary panel", "Coupon code field"):
            self.assertIn(t, rel)
        self.assertEqual(b.js("__qa.outside('#detail')"), [])
        b.key("Escape")
        # Edge: the duplicate is done and points at the original
        dup = b.js("document.querySelector('.card[data-id=\"%s\"]').innerText"
                   % b.tid("cart-count-badge"))
        self.assertIn("Duplicate of", dup)
        self.assertEqual(b.card_lane("cart-count-badge"), "done")
        self.no_page_errors()

    # ------------------------------------------------ header-icons, design-xs

    def test_header_icons_distinct(self):
        b = self.fresh()
        for w in (1440, 1024, 390):
            with self.subTest(width=w):
                b.open("/", width=w)
                if w == 390:
                    b.click("#filters-toggle")
                    b.settle(0.3)
                ids = ["inbox-open", "triage-open"] + (["requests-toggle"] if w > 640 else [])
                icons = [b.js("(function(){var n=document.getElementById('%s');"
                              "var s=n&&n.querySelector('svg');return s?s.innerHTML:null})()" % i)
                         for i in ids]
                self.assertTrue(all(icons), dict(zip(ids, icons)))
                self.assertEqual(len(set(icons)), len(icons), "icons not distinct")
                names = [b.js("(function(){var n=document.getElementById('%s');"
                              "return (n.title||'')+'|'+(n.getAttribute('aria-label')||'')})()" % i)
                         for i in ids]
                self.assertEqual(len(set(names)), len(names))
                for i in ids:
                    self.assertTrue(b.visible("#" + i), i)
                    r = b.rect("#" + i)
                    self.assertGreaterEqual(min(r["w"], r["h"]), 24, i)

    def test_dialogs_primary_button_last(self):
        b = self.fresh()
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        order = b.js("Array.from(document.querySelectorAll('#create-form button'))"
                     ".filter(n=>__qa.shown(n)).map(n=>n.id)")
        self.assertLess(order.index("create-cancel"), order.index("create-save"))
        b.key("Escape")

    # ------------------------------------------------ servicepm-logo

    def test_logo_desktop(self):
        b = self.fresh()
        for th in ("light", "dark"):
            with self.subTest(theme=th):
                b.open("/", width=1440, theme=th)
                self.assertTrue(self.painted("header.top h1 svg"))
                self.assertIn("SkillPM", b.text("header.top h1"))
                fill = b.js("getComputedStyle(document.querySelector('header.top h1 svg rect')).fill")
                bg = b.js("getComputedStyle(document.body).backgroundColor")
                self.assertNotEqual(fill, bg)
        st, _ = 200, None
        icon = b.js("document.querySelector('link[rel~=icon]').getAttribute('href')")
        self.assertTrue(icon.endswith(".svg"), icon)
        st = b.js("fetch(%s).then(r=>r.status+' '+r.headers.get('content-type'))" % json.dumps(icon))
        self.assertTrue(st.startswith("200 image/svg"), st)

    def test_logo_on_phone(self):
        # qa-bug-logo-hidden-on-phone, fixed in 76df6bc. PM decision: the
        # phone header row has no room for the mark (direction.md); it heads
        # the open Filters disclosure instead, as a 44 px row linking home.
        # Sprint 10 QA: checks exactly that decision, in both themes: the
        # closed phone row has no mark; the open disclosure shows the mark
        # and the name, and they are its first row (above every control the
        # disclosure brings).
        rows_js = ("Array.from(document.querySelectorAll('header.top .bar > *'))"
                   ".filter(n=>__qa.shown(n) && n.getBoundingClientRect().width>2)"
                   ".map(n=>({tag:n.tagName, id:n.id, top:Math.round(n.getBoundingClientRect().top),"
                   " bottom:Math.round(n.getBoundingClientRect().bottom)}))")
        for th in ("light", "dark"):
            with self.subTest(theme=th):
                b = self.fresh(width=390, theme=th)
                self.assertFalse(self.painted("header.top h1 svg"),
                                 "the closed phone row should stay without the mark")
                closed = {(n["tag"], n["id"]) for n in b.js(rows_js)}
                b.click("#filters-toggle")
                b.settle(0.3)
                self.assertEqual(b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')"), "true")
                self.assertTrue(self.painted("header.top h1 svg"), "no mark in the phone Filters disclosure")
                self.assertTrue(self.painted("header.top h1 .brand-name"), "no name in the phone Filters disclosure")
                self.assertEqual(b.text("header.top h1 .brand-name"), "SkillPM")
                # Sprint 11 QA: mark and name share that one row
                mark, name = b.rect("header.top h1 svg"), b.rect("header.top h1 .brand-name")
                self.assertLess(abs(mark["y"] - name["y"]), 6, "mark and name on different rows: %r %r" % (mark, name))
                self.assertLess(mark["x"], name["x"])
                brought = [n for n in b.js(rows_js) if (n["tag"], n["id"]) not in closed]
                h1 = [n for n in brought if n["tag"] == "H1"]
                self.assertTrue(h1, "the mark row should come with the disclosure: %r" % brought)
                others = [n for n in brought if n["tag"] != "H1"]
                self.assertTrue(others)
                # 14a2aaa (Filters disclosure about one screen): the mark and
                # the page links share the first, wrapping row, so nothing
                # the disclosure brings sits above the mark (was: the mark's
                # row alone, above every control). qa-s19-tidy.
                self.assertLessEqual(h1[0]["top"], min(n["top"] for n in others) + 1,
                                     "mark and name are not on the disclosure's first row: %r" % brought)
                h = b.js("document.querySelector('header.top h1 a').getBoundingClientRect().height")
                self.assertGreaterEqual(h, 43.5, "phone logo row under 44 px")
                fill = b.js("getComputedStyle(document.querySelector('header.top h1 svg rect')).fill")
                self.assertNotEqual(fill, b.js("getComputedStyle(document.body).backgroundColor"))
                b.shot("logo-phone-filters-390-%s" % th)

    # ------------------------------------------------ design-header, touch

    def test_header_one_row_no_overflow(self):
        b = self.fresh()
        cases = [(1440, False), (1024, False), (1024, True), (1280, True)]
        for w, touch in cases:
            for th in ("light", "dark"):
                for path in ("/", "/squads", "/inbox"):
                    with self.subTest(width=w, touch=touch, theme=th, path=path):
                        b.open(path, width=w, theme=th, touch=touch)
                        rows = b.js("__qa.rows('header.top .bar')")
                        self.assertEqual(rows["rows"], 1, rows)
                        self.assertNoOverflow(path)
                        self.assertEqual(b.js("__qa.overlaps('header.top .bar')"), [])
                        if touch:
                            # the controls (the home logo link: its own test)
                            self.assertEqual(self.small_header_targets(exclude_logo=True), [],
                                             "touch targets under 44 px")
        for th in ("light", "dark"):
            with self.subTest(width=390, theme=th):
                b.open("/", width=390, theme=th, touch=True)
                self.assertNoOverflow("phone header")

    def small_header_targets(self, exclude_logo=False):
        return self.b.js(
            "Array.from(document.querySelectorAll('header.top .bar button, header.top .bar a, header.top .bar select'))"
            ".filter(n=>__qa.shown(n) && n.getBoundingClientRect().width>2)"
            ".filter(n=>!%s || !n.closest('h1'))"
            ".filter(n=>n.getBoundingClientRect().height<43.5)"
            ".map(n=>n.id||n.className||n.closest('h1')&&'h1 logo link'||n.tagName)"
            % ("true" if exclude_logo else "false"))

    # qa-bug-touch-logo-link-24px, fixed in 76df6bc
    def test_touch_header_logo_link_44px(self):
        b = self.fresh(width=1024, touch=True)
        self.assertEqual(self.small_header_targets(), [], "touch targets under 44 px")

    # ------------------------------------------------ design-cards

    def test_cards_focus_ring_and_targets(self):
        b = self.fresh()
        b.focus_card("payment-retry")
        ring = b.js("(function(){var s=getComputedStyle(document.activeElement);"
                    "return [s.outlineStyle, parseFloat(s.outlineWidth)]})()")
        ring_card = b.js("(function(){var c=document.activeElement.closest('.card');var s=getComputedStyle(c);"
                         "return [s.outlineStyle, s.boxShadow]})()")
        self.assertTrue(ring[0] != "none" and ring[1] > 0 or ring_card[0] != "none"
                        or ring_card[1] != "none", (ring, ring_card))
        small = b.js("Array.from(document.querySelectorAll('.card button')).filter(n=>__qa.shown(n))"
                     ".filter(n=>{var r=n.getBoundingClientRect();return r.height<24 && r.width<24})"
                     ".map(n=>n.className)")
        self.assertEqual(small, [])

    # qa-bug-phone-move-button-40px, fixed in 76df6bc
    def test_cards_phone_targets_44px(self):
        b = self.fresh(width=390)
        small = b.js("Array.from(document.querySelectorAll('.card button.move'))"
                     ".filter(n=>__qa.shown(n)).filter(n=>n.getBoundingClientRect().height<44)"
                     ".map(n=>n.className)")
        self.assertEqual(small, [])

    # ------------------------------------------------ design-sheet / phone

    def test_sheet_full_screen_on_phone(self):
        b = self.fresh(width=390)
        b.click('.lane-tab[data-status="in_progress"]')
        b.settle(0.3)
        b.click(b.card_sel("checkout-redesign"))
        b.wait("document.getElementById('detail').open")
        b.settle(0.3)
        r = b.rect("#detail")
        self.assertGreaterEqual(r["w"], 388)
        self.assertEqual(b.js("__qa.outside('#detail')"), [])
        self.assertNoOverflow("phone detail sheet")
        b.key("Escape")

    def test_phone_fab_leaves_room(self):
        b = self.fresh(width=390)
        self.assertTrue(b.visible("#new-task-fab"))
        b.js("window.scrollTo(0, document.documentElement.scrollHeight);true")
        b.settle(0.3)
        gap = b.js("(function(){var f=document.getElementById('new-task-fab').getBoundingClientRect();"
                   "var cs=Array.from(document.querySelectorAll('.card')).filter(__qa.shown);"
                   "var last=cs[cs.length-1].getBoundingClientRect();return f.top - last.bottom})()")
        self.assertGreaterEqual(gap, 0, "the FAB covers the last card")

    # ------------------------------------------------ conflict-free-lists

    def test_modules_load_without_errors(self):
        b = self.fresh()
        self.assertEqual(b.js("document.querySelectorAll('.lane').length"), 5)
        st = b.js("fetch('/modules.js').then(r=>r.status)")
        self.assertEqual(st, 200)
        sheets = b.js("Array.from(document.styleSheets).length")
        self.assertGreater(sheets, 5)
        for path in ("/", "/squads", "/inbox", "/triage", "/settings"):
            with self.subTest(path=path):
                b.open(path)
                b.settle(0.3)
                self.no_page_errors()
                self.assertFalse(b.js("!!document.querySelector('#notice:not([hidden])') && "
                                      "/error|failed/i.test(document.getElementById('notice-text').textContent)"))


class BoardAssistantOffline(BoardCase):
    """board-request-assistant with no claude binary: the request is still
    stored for the PM and the board says so."""

    offline = True

    def test_request_stored_when_assistant_missing(self):
        b = self.fresh()
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask') && document.getElementById('ask').open")
        b.type("Stop work on the wishlist")
        b.key("Enter", "ctrl")
        b.wait("document.querySelector('#ask .ask-status') && "
               "!/sending/i.test(document.querySelector('#ask .ask-status').textContent)",
               timeout=15)
        b.settle(1.5)
        rows = b.sql("SELECT * FROM requests")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["body"], "Stop work on the wishlist")
        text = b.js("document.getElementById('ask').innerText")
        self.assertRegex(text, r"(?i)PM")
        self.assertRegex(text, r"(?i)(stored|saved|kept|as you wrote|as written|couldn)")
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")
        # Requests panel lists it with its state
        b.click("#requests-toggle")
        b.wait("!document.getElementById('requests-panel').hidden")
        self.assertIn("Stop work on the wishlist", b.text("#requests-panel"))
        self.no_page_errors()


if __name__ == "__main__":
    unittest.main()
