"""QA of Sprint 11's board core in a real (headless) browser.

Run from the repo root:

    python3 -m unittest discover -s tests/qa -t . -p test_board_s11.py

Like tests/qa/test_board_s10.py: every test drives headless Chrome over
the DevTools protocol through ``scripts/qa/board_qa.py`` (a throwaway
PM_DB, ``pmtool.server.BoardServer`` on a free port, the fake assistant).
The real DB and the live board on 8765 are never opened and no model is
called. The module skips when Chrome is not installed.

Covers board-peek (keyboard only: Space held with ``Board.hold``),
board-closed-leftovers (Squads page, All projects, a closed sprint picked
by a view, long names in the header), board-leftovers-4's items with a
board-visible effect (its sub-tasks leftovers-from-board-leftovers-3,
leftovers-from-the-first-qa-fix-batch, settings-dialogs-..., inbox-follow-
ups, more-activity-feed-noise-..., plugin-test-...-touch-header), and
resizeobserver-loop-warning. The two qa-fixes-s10-b phone bugs are
re-tested in test_board_s10.py (ScrollEmptySpace).

Tests marked ``@unittest.expectedFailure`` are open bugs filed by this QA
task (qa-s11-board-core); each names its slug. Report:
docs/qa/sprint-11/board-core.md.
"""

import contextlib
import io
import json
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_qa as qa  # noqa: E402

CHROME = qa.chrome_path()
P = qa.PROJECT
WT = [(w, th) for w in (390, 1024, 1440) for th in ("light", "dark")]
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s11-core-shots"

PEEK = """(function(){var p=document.getElementById('card-peek');
  if(!p||p.hidden||!__qa.shown(p))return null;var r=p.getBoundingClientRect();
  return {text:p.innerText, aria:p.getAttribute('aria-hidden'), side:p.dataset.side,
          left:r.left, top:r.top, right:r.right, bottom:r.bottom}})()"""


def setUpModule():
    if CHROME is None:
        raise unittest.SkipTest("Chrome is not installed: browser QA skipped")


class S11Case(unittest.TestCase):
    """One seeded board + Chrome for the whole class."""

    seed_fn = None
    b = None

    @classmethod
    def setUpClass(cls):
        if CHROME is None:
            raise unittest.SkipTest("Chrome is not installed")
        # screenshots outlive the temp DB, for the report (never the repo)
        cls.b = qa.Board(seed_fn=cls.seed_fn, shots=SHOTS)
        cls.b.__enter__()

    @classmethod
    def tearDownClass(cls):
        if cls.b is not None:
            cls.b.__exit__(None, None, None)
            cls.b = None

    def fresh(self, path="/", width=1440, theme="light", touch=None, height=None):
        b = self.b
        b.open("/", width=width, theme=theme, touch=touch, clear=True, height=height)
        if path != "/":
            b.open(path)
        b.wait("document.querySelector('.card') || document.querySelector('.inbox-view') "
               "|| document.querySelector('.squads-view, #squads, .squad')", quiet=True)
        return b

    def blur(self):
        self.b.js("document.activeElement && document.activeElement.blur(); true")

    def until(self, fn, want, timeout=6):
        end = time.monotonic() + timeout
        while True:
            got = fn()
            if got == want or time.monotonic() > end:
                return got
            time.sleep(0.15)

    def errors(self):
        # Sprint 11: no ResizeObserver exception here (resizeobserver-loop-
        # warning is fixed); every window error counts.
        return self.b.js("window.__qaErrors || []")

    def no_page_errors(self):
        self.assertEqual(self.errors(), [])

    def assertNoOverflow(self, what=""):
        o = self.b.js("__qa.overflow()")
        self.assertLessEqual(o["page"], o["width"] + 1,
                             "%s overflows: %r" % (what, o["offenders"][:4]))

    def painted(self, sel):
        return bool(self.b.js("""(function(){var n=document.querySelector(%s);
          if(!n||!__qa.shown(n))return false;var r=n.getBoundingClientRect();
          var t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
          return !!t&&(n.contains(t)||t.contains(n));})()""" % json.dumps(sel)))

    def phone_tab(self, status):
        self.b.click('.lane-tab[data-status="%s"]' % status)
        self.b.settle(0.4)


def rect_of(b, sel):
    return b.js("(function(){var n=document.querySelector(%s);if(!n)return null;"
                "var r=n.getBoundingClientRect();return {left:r.left,top:r.top,right:r.right,bottom:r.bottom}})()"
                % json.dumps(sel))


def apart(a, c):
    return a["right"] <= c["left"] + 1 or c["right"] <= a["left"] + 1 or \
        a["bottom"] <= c["top"] + 1 or c["bottom"] <= a["top"] + 1


# ====================================================================== board-peek

class Peek(S11Case):
    """board-peek, keyboard only: hold Space on a focused card."""

    def peek_now(self):
        return self.b.js(PEEK)

    def test_hold_space_peeks_beside_the_card(self):
        for w, th in WT:
            if w == 390:
                continue
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                b.focus_card("shipping-rates-api")
                card = rect_of(b, '.card[data-id="%s"]' % b.tid("shipping-rates-api"))
                got = b.hold(" ", 0.5, during=lambda: (
                    self.peek_now(), b.active(), b.js("__qa.contrast('#card-peek')"),
                    b.shot("peek-%d-%s" % (w, th))))
                peek, act, low, _ = got
                self.assertIsNotNone(peek, "no peek after holding Space")
                for want in ("Shipping rates from the carrier API", "shipping-rates-api",
                             "Depends on", "tax-rules-eu", "Latest run"):
                    self.assertIn(want, peek["text"])
                self.assertEqual(peek["aria"], "true")
                # beside the card, never over it, inside the window
                card = rect_of(b, '.card[data-id="%s"]' % b.tid("shipping-rates-api"))
                self.assertTrue(apart(peek, card), "peek over the card: %r %r" % (peek, card))
                self.assertGreaterEqual(peek["left"], -1)
                self.assertGreaterEqual(peek["top"], -1)
                self.assertLessEqual(peek["right"], w + 1)
                self.assertLessEqual(peek["bottom"], b.js("innerHeight") + 1)
                self.assertEqual(low, [], "low contrast in the peek")
                # it never takes focus
                self.assertEqual(act["dataId"], b.tid("shipping-rates-api"), act)
                # letting go closes it; the card's sheet did not open
                self.assertIsNone(self.until(self.peek_now, None, 2))
                self.assertFalse(b.js("document.getElementById('detail').open"))
                self.assertEqual(b.active()["dataId"], b.tid("shipping-rates-api"))
                self.no_page_errors()

    def test_escape_closes_the_peek_only(self):
        b = self.fresh()
        b.focus_card("checkout-coupon-field")
        b.key("x")  # a selection, which Esc would clear on its own
        b.wait("!document.getElementById('bulk-bar').hidden")
        b.focus_card("stock-alerts")
        b.key_down(" ")
        b.wait("!!(%s)" % PEEK, timeout=3)
        b.key("Escape")
        self.assertIsNone(self.until(self.peek_now, None, 2))
        b.key_up(" ")
        b.settle(0.3)
        self.assertIsNone(self.peek_now())
        self.assertFalse(b.js("document.getElementById('detail').open"))
        self.assertFalse(b.js("document.getElementById('bulk-bar').hidden"),
                         "Esc on the peek also cleared the selection")
        b.key("Escape")

    def test_arrows_move_the_peek(self):
        b = self.fresh()
        lane = b.lane_ids("backlog")
        b.focus_card(lane[0])
        b.key_down(" ")
        b.wait("!!(%s)" % PEEK, timeout=3)
        first = self.peek_now()["text"]
        b.key("ArrowDown")
        b.settle(0.3)
        moved = self.peek_now()
        b.key_up(" ")
        self.assertIsNotNone(moved)
        self.assertNotEqual(first.split("\n")[0], moved["text"].split("\n")[0])
        self.assertIn(lane[1], moved["text"])
        self.assertEqual(b.active()["dataId"], b.tid(lane[1]))
        self.assertIsNone(self.until(self.peek_now, None, 2))

    def test_a_space_tap_still_opens_the_card(self):
        b = self.fresh()
        b.focus_card("invoice-pdf")
        b.key(" ")
        b.wait("document.getElementById('detail').open")
        self.assertIsNone(self.peek_now())
        b.key("Escape")

    def test_not_offered_on_the_phone_or_touch(self):
        for w, th, touch in [(390, "light", None), (390, "dark", None), (1024, "light", True)]:
            with self.subTest(width=w, theme=th, touch=touch):
                b = self.fresh(width=w, theme=th, touch=touch)
                if w == 390:
                    self.phone_tab("backlog")
                b.focus_card("checkout-coupon-field")
                seen = b.hold(" ", 0.5, during=self.peek_now)
                self.assertIsNone(seen, "the peek shows on a phone/touch screen")
                b.shot("peek-none-%d-%s%s" % (w, th, "-touch" if touch else ""))
                b.key("Escape")
                self.no_page_errors()


# ====================================================================== board-closed-leftovers

class ClosedLeftovers(S11Case):
    seed_fn = staticmethod(qa.seed_s11)

    def pick_project(self, value):
        self.b.js("var s=document.getElementById('project');s.value=%s;"
                  "s.dispatchEvent(new Event('change',{bubbles:true}));true" % json.dumps(value))
        self.b.settle(0.8)

    def cards(self):
        return self.b.js("Array.from(document.querySelectorAll('#board .card')).map(n=>n.dataset.id)")

    def test_squads_page_hides_sprint_picker_and_show_closed(self):
        for w, th in WT:
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                if w == 390:
                    b.click("#filters-toggle")
                    b.settle(0.3)
                # (the board itself has both; Show closed may have given way
                # to the view links: a step of "View links first", 01f258e,
                # docs/design/direction.md, Settings > Board has it; seen at
                # 1024 on cd18a64, updated by qa-s18-tidy)
                self.assertTrue(b.visible("#sprint-wrap"))
                self.assertTrue(b.visible("#closed-wrap") or b.js(
                    "/(^| )closed( |$)/.test(document.querySelector('header.top .bar').dataset.room || '')"))
                b.open("/squads")
                b.settle(0.5)
                if w == 390 and b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')") != "true":
                    b.click("#filters-toggle")
                    b.settle(0.3)
                self.assertFalse(b.visible("#sprint-wrap"), "Sprint picker on /squads")
                self.assertFalse(b.visible("#closed-wrap"), "Show closed on /squads")
                self.assertNoOverflow("/squads")
                if w >= 1024:
                    self.assertEqual(b.js("__qa.rows('header.top .bar')")["rows"], 1)
                b.shot("squads-header-%d-%s" % (w, th))
                self.no_page_errors()

    # Was an expectedFailure for qa-bug-squads-direct-load-no-inbox, fixed
    # in f104d0c (board-leftovers-5, 5fbc9c3); marker removed by
    # qa-s11-report.
    def test_squads_loaded_directly_keeps_inbox_triage_requests(self):
        # Seen while checking the /squads header: opened by its URL (a
        # reload, a bookmark) the header has no Inbox, Triage or Requests;
        # reached from the Board tab it has them. (Already so in Sprint 9's
        # docs/qa/shots/sprint-9/pages/squads-1440-light.png.)
        for w, th in [(1440, "light"), (1024, "dark")]:
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                b.click("#nav-squads")
                b.wait("location.pathname.indexOf('/squads') === 0")
                b.settle(1.0)
                via_tab = {i: b.visible("#" + i) for i in ("inbox-open", "triage-open", "requests-toggle")}
                b.shot("squads-via-tab-%d-%s" % (w, th))
                self.assertEqual(via_tab, {i: True for i in via_tab})
                b.open("/squads")
                b.settle(3.0)
                direct = {i: b.visible("#" + i) for i in ("inbox-open", "triage-open", "requests-toggle")}
                b.shot("squads-direct-%d-%s" % (w, th))
                self.assertEqual(direct, via_tab, "header buttons on a direct load of /squads")

    def test_all_projects_hides_closed_sprints(self):
        for w, th in [(1440, "light"), (1024, "dark")]:
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                self.pick_project("")
                b.wait("document.querySelectorAll('#board .card').length > 3")
                ids = self.cards()
                # (the Done lane shows its newest cards first and caps the
                # rest behind "Show N more": s2-login is above the cap)
                self.assertNotIn(b.tid("s2-login"), ids)
                self.assertNotIn(b.tid("closed-long-task", qa.LONG_PROJECT), ids)
                self.assertIn(b.tid("payment-retry"), ids)
                self.assertIn(b.tid("long-task-0", qa.LONG_PROJECT), ids)
                done = b.text('.lane[data-status="done"] h2')
                # "Show closed" on its own (no Sprint picker there)
                self.assertFalse(b.visible("#sprint-wrap"))
                self.assertTrue(b.visible("#closed-wrap"))
                b.click("#closed-toggle")
                b.wait("!!document.querySelector('.card[data-id=\"%s\"]')" % b.tid("s2-login"))
                self.assertIn(b.tid("closed-long-task", qa.LONG_PROJECT), self.cards())
                self.assertNotEqual(b.text('.lane[data-status="done"] h2'), done)
                b.shot("all-projects-closed-shown-%d-%s" % (w, th))
                b.click("#closed-toggle")
                b.wait("!document.querySelector('.card[data-id=\"%s\"]')" % b.tid("s2-login"))
                self.assertEqual(b.text('.lane[data-status="done"] h2'), done)
                self.assertEqual(b.js("__qa.rows('header.top .bar')")["rows"], 1)
                self.assertNoOverflow("All projects")
                self.no_page_errors()

    def test_a_closed_sprint_picked_by_a_view_stays_picked(self):
        b = self.fresh()
        st, _ = b.api("POST", "/api/views/%s" % P, {"name": "Old sprint", "definition": {"sprint": "Sprint 1"}})
        self.assertIn(st, (200, 201))
        b.open("/", clear=True)
        self.blur()
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        b.js("Array.from(document.querySelectorAll('#views-pop .views-item'))"
             ".find(n=>/Old sprint/.test(n.textContent)).click();true")
        b.settle(0.8)
        self.assertEqual(b.js("document.getElementById('sprint').value"), "s:Sprint 1")
        self.assertIn(b.tid("s1-product-catalog"), self.cards())
        self.assertFalse(b.visible("#closed-note"), "the 'N hidden' note shows over the picked closed sprint")
        # picking another sprint: the closed one leaves the picker
        b.js("var s=document.getElementById('sprint');s.value='s:Sprint 3';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.settle(0.6)
        opts = b.js("Array.from(document.querySelectorAll('#sprint option')).map(o=>o.value)")
        self.assertNotIn("s:Sprint 1", opts)

    def header_ok(self, what):
        b = self.b
        rows = b.js("__qa.rows('header.top .bar')")
        self.assertEqual(rows["rows"], 1, "%s: header wraps %r" % (what, rows))
        self.assertNoOverflow(what)
        self.assertEqual(b.js("__qa.overlaps('header.top .bar')"), [], what)
        past = b.js("(function(){var bar=document.querySelector('header.top .bar');var r=bar.getBoundingClientRect();"
                    "return Array.from(bar.children).filter(__qa.shown).filter(n=>n.getBoundingClientRect().right>"
                    "Math.min(r.right,innerWidth)+1).map(n=>n.id||n.className)})()")
        self.assertEqual(past, [], "%s: header items past the right edge" % what)

    def test_long_names_header(self):
        for w, th in WT:
            for touch in ((None,) if w == 390 else (False, True)):
                with self.subTest(width=w, theme=th, touch=touch):
                    b = self.fresh(width=w, theme=th, touch=touch)
                    self.pick_project(qa.LONG_PROJECT)
                    b.wait("document.querySelectorAll('#board .card').length >= 1")
                    self.assertEqual(b.js("document.getElementById('sprint').value"), "s:" + qa.LONG_SPRINT)
                    tag = "%d-%s%s" % (w, th, "-touch" if touch else "")
                    if w == 390:
                        b.click("#filters-toggle")
                        b.settle(0.3)
                        self.assertNoOverflow("phone Filters with long names")
                        wide = b.js("Array.from(document.querySelectorAll('header.top .bar *')).filter(__qa.shown)"
                                    ".filter(n=>n.getBoundingClientRect().right>innerWidth+1).map(n=>n.id||n.tagName)")
                        self.assertEqual(wide, [], "Filters rows past 390 px")
                    else:
                        self.header_ok("long names " + tag)
                    self.assertEqual(b.js("__qa.contrast('header.top')"), [])
                    b.shot("long-names-%s" % tag)
                    self.no_page_errors()


# ====================================================================== leftovers-from-board-leftovers-3

class Leftovers3Items(S11Case):
    """leftovers-from-board-leftovers-3 (fixed in board-leftovers-4)."""

    def setUp(self):
        reset_sprint3(self.b)

    def selected(self):
        return self.b.js("document.querySelectorAll('#board .card.bulk-selected').length")

    def force_render(self):
        """The next full render: a change in the DB that a poll brings in."""
        b = self.b
        stamp = "Polled %d" % int(time.time() * 1000)
        b.update("wishlist", notes=stamp)
        b.update("csv-export", title="CSV export of orders (%s)" % stamp)
        b.wait("document.body.innerText.indexOf(%s) >= 0" % json.dumps(stamp), timeout=15)
        b.settle(0.5)

    def test_selection_survives_a_sprint_change(self):
        b = self.fresh()
        # the Sprint picker (combobox, keyboard): All sprints
        b.js("(function(){var i=document.getElementById('sprint-combo');i.focus()})();true")
        b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
        b.key("Home")  # All sprints, pinned first
        b.key("Enter")
        b.wait("document.getElementById('sprint').value === ''")
        b.settle(0.4)
        # right after it: two cards selected
        for s in ("checkout-coupon-field", "stock-alerts"):
            b.focus_card(s)
            b.key("x")
        self.assertEqual(self.selected(), 2)
        self.force_render()
        self.assertEqual(self.selected(), 2, "the selection was cleared at the next full render")
        self.assertIn("2 selected", b.text("#bulk-bar .bulk-count"))
        # and an open bulk confirm (10+ cards) stays open across a render
        ids = b.js("Array.from(document.querySelectorAll('#board .card')).map(c=>c.dataset.id)"
                   ".filter(i=>!document.querySelector('.card[data-id=\"'+i+'\"]').classList.contains('bulk-selected'))")
        for i in ids[:11]:
            b.js("document.querySelector('.card[data-id=\"%s\"] .card-title').focus({preventScroll:true});true" % i)
            b.key("x")
        b.key("s")
        b.wait("!document.getElementById('bulk-menu').hidden || !document.getElementById('quick-menu').hidden")
        b.key("4")
        b.wait("document.querySelector('.bulk-confirm') && !document.querySelector('.bulk-confirm').hidden")
        n = self.selected()
        self.force_render()
        self.assertFalse(b.js("document.querySelector('.bulk-confirm').hidden"), "bulk confirm closed by a render")
        self.assertEqual(self.selected(), n)
        b.click(".bulk-confirm .bulk-no")
        b.key("Escape")

    def test_phone_undo_toast_above_the_ask_button(self):
        for th in ("light", "dark"):
            with self.subTest(theme=th):
                reset_sprint3(self.b)
                b = self.fresh(width=390, theme=th)
                self.phone_tab("backlog")
                b.focus_card("newsletter-signup")
                b.key("p")
                b.wait("!document.getElementById('quick-menu').hidden")
                b.key("3" if b.task("newsletter-signup")["priority"] == "P0" else "1")
                b.wait("!document.getElementById('undo-toast').hidden")
                b.wait("document.getElementById('undo-toast').getAnimations().length === 0")
                b.settle(0.2)
                self.assertTrue(b.js("document.getElementById('bulk-bar').hidden"))
                toast, fab = rect_of(b, "#undo-toast"), rect_of(b, "#new-task-fab")
                self.assertTrue(b.visible("#new-task-fab"))
                self.assertTrue(apart(toast, fab), "toast over the Ask button: %r %r" % (toast, fab))
                self.assertLessEqual(toast["bottom"], fab["top"] - 8 + 1)
                close = b.js("(function(){var t=document.getElementById('undo-toast');"
                             "return Array.from(t.querySelectorAll('button')).map(n=>n.getAttribute('aria-label')||n.textContent.trim())})()")
                self.assertTrue(close, "no buttons in the toast")
                for i in range(len(close)):
                    self.assertTrue(self.painted("#undo-toast button:nth-of-type(%d)" % (i + 1)),
                                    "toast button %r is covered" % close[i])
                self.assertLessEqual(toast["right"], 391)
                b.shot("phone-toast-%s" % th)

    def test_phone_bulk_confirm_cancel_then_move_one_line(self):
        for th in ("light", "dark"):
            with self.subTest(theme=th):
                reset_sprint3(self.b)
                b = self.fresh(width=390, theme=th)
                self.phone_tab("backlog")
                ids = b.js("Array.from(document.querySelectorAll('#board .card')).map(c=>c.dataset.id)")
                self.assertGreaterEqual(len(ids), 10)
                for i in ids[:13]:
                    b.js("document.querySelector('.card[data-id=\"%s\"] .card-title').focus({preventScroll:true});true" % i)
                    b.key("x")
                b.wait("!document.getElementById('bulk-bar').hidden")
                b.focus_card(ids[0].split("--", 1)[1])
                b.key("s")
                b.wait("!document.getElementById('bulk-menu').hidden || !document.getElementById('quick-menu').hidden")
                b.key("4")
                b.wait("document.querySelector('.bulk-confirm') && !document.querySelector('.bulk-confirm').hidden")
                b.settle(0.4)
                got = b.js("Array.from(document.querySelectorAll('.bulk-confirm button')).filter(__qa.shown).map(n=>{"
                           "var r=n.getBoundingClientRect();return {cls:n.className,text:n.textContent.trim(),"
                           "top:r.top,left:r.left,right:r.right,h:r.height,lh:parseFloat(getComputedStyle(n).lineHeight)||20}})")
                self.assertEqual([g["text"].split()[0] for g in got], ["Cancel", "Move"], got)
                no, ok = got
                self.assertAlmostEqual(no["top"], ok["top"], delta=1)
                self.assertLess(no["left"], ok["left"])
                for g in got:
                    self.assertLessEqual(g["h"], 48, "%s wraps: %r" % (g["text"], g))
                    self.assertLessEqual(g["right"], 391)
                q = rect_of(b, ".bulk-confirm-text")
                self.assertLessEqual(q["bottom"], no["top"] + 1, "the question is not on its own line")
                self.assertNoOverflow("bulk confirm")
                self.assertEqual(b.js("__qa.contrast('#bulk-bar')"), [])
                b.shot("phone-bulk-confirm-%s" % th)
                b.click(".bulk-confirm .bulk-no")
                b.key("Escape")


class NoBrokenPipe(unittest.TestCase):
    """leftovers-from-board-leftovers-3 item 4: Chrome going away mid-request
    prints no BrokenPipe / ConnectionReset traceback from the test server."""

    def test_no_traceback_when_chrome_closes(self):
        if CHROME is None:
            self.skipTest("Chrome is not installed")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with qa.Board() as b:
                for path in ("/", "/inbox", "/squads", "/", "/triage", "/"):
                    b.open(path, width=1440)
                    # leave while the page's polls are in flight
                    b.js("for(let i=0;i<6;i++)fetch('/api/tasks?project=%s').catch(()=>0);true" % P)
                    b.cdp.call("Page.navigate", url="about:blank")
                b.open("/", width=1440)
                b.js("for(let i=0;i<6;i++)fetch('/api/tasks?project=%s').catch(()=>0);true" % P)
            # (Chrome is closed here, with its last requests open)
            time.sleep(0.5)
        text = err.getvalue()
        self.assertNotRegex(text, r"Traceback|BrokenPipe|ConnectionReset|Errno 32|Errno 54", text[-2000:])


# ====================================================================== leftovers-from-the-first-qa-fix-batch

class TouchHeaderCounts(S11Case):
    """Item 1: the touch header is one row at 1024 and 1440 with two- and
    three-digit counts (real data: tasks waiting on you, triage items,
    requests); also with a mouse."""

    def counts(self):
        return self.b.js("Object.fromEntries(['needs','inbox-open','triage-open','requests-toggle'].map(i=>{"
                         "var n=document.getElementById(i)||document.querySelector('.'+i);var c=n&&n.querySelector('.count');"
                         "return [i, c&&!c.hidden&&__qa.shown(n)?c.textContent.trim():null]}))")

    def check(self, digits):
        for w in (1024, 1440):
            for th in ("light", "dark"):
                for touch in (True, False):
                    for path in ("/", "/inbox"):
                        with self.subTest(digits=digits, width=w, theme=th, touch=touch, path=path):
                            b = self.fresh(path, width=w, theme=th, touch=touch)
                            b.settle(0.8)
                            c = self.counts()
                            shown = [v for v in c.values() if v]
                            self.assertTrue(shown, c)
                            self.assertTrue(any(len(v) >= digits for v in shown), "no %d-digit count: %r" % (digits, c))
                            rows = b.js("__qa.rows('header.top .bar')")
                            self.assertEqual(rows["rows"], 1, "header wraps: %r %r" % (rows, c))
                            self.assertNoOverflow("header")
                            self.assertEqual(b.js("__qa.overlaps('header.top .bar')"), [])
                            past = b.js("(function(){var bar=document.querySelector('header.top .bar');var r=bar.getBoundingClientRect();"
                                        "return Array.from(bar.children).filter(__qa.shown).filter(n=>n.getBoundingClientRect().right>"
                                        "Math.min(r.right,innerWidth)+1).map(n=>n.id||n.className)})()")
                            self.assertEqual(past, [])
                            self.assertEqual(b.js("__qa.clipped('header.top')"), [])
                            if touch:
                                small = b.js("Array.from(document.querySelectorAll('header.top .bar button, header.top .bar a, header.top .bar select'))"
                                             ".filter(n=>__qa.shown(n)&&n.getBoundingClientRect().width>2&&!n.closest('h1'))"
                                             ".filter(n=>n.getBoundingClientRect().height<43.5).map(n=>n.id||n.className)")
                                self.assertEqual(small, [], "touch targets under 44 px")
                            if path == "/":
                                b.shot("header-counts%d-%d-%s-%s" % (digits, w, th, "touch" if touch else "mouse"))

    def test_two_then_three_digit_counts(self):
        with contextlib.closing(self.b.conn()) as c:
            qa.add_counts(c, waiting=15, triage=14, requests=12)
        self.check(2)
        with contextlib.closing(self.b.conn()) as c:
            qa.add_counts(c, waiting=100, triage=100, requests=100)
        self.check(3)


class TagEllipsis(S11Case):
    """Item 3: .tag, .proj, .squad-tag, .sprint-tag end with an ellipsis."""

    seed_fn = staticmethod(qa.seed_s11)

    def test_long_project_squad_sprint_tags(self):
        for w in (1024, 1440):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.fresh(width=w, theme=th)
                    b.js("var s=document.getElementById('project');s.value='';"
                         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
                    b.wait("document.querySelectorAll('#board .card').length > 3")
                    b.settle(0.5)
                    info = b.js("""Array.from(document.querySelectorAll('#board .card :is(.tag,.proj,.squad-tag,.sprint-tag)'))
                      .filter(__qa.shown).map(n=>{var s=getComputedStyle(n),c=n.closest('.card').getBoundingClientRect(),
                        r=n.getBoundingClientRect();return {cls:n.className,text:n.textContent,display:s.display,
                        to:s.textOverflow,cut:n.scrollWidth>n.clientWidth+1,right:r.right,cardRight:c.right}})""")
                    cut = [i for i in info if i["cut"]]
                    self.assertTrue(cut, "no long tag was cut: %r" % info[:6])
                    for i in cut:
                        self.assertEqual(i["to"], "ellipsis", i)
                        self.assertIn(i["display"], ("inline-block", "block"), i)
                    for i in info:
                        self.assertLessEqual(i["right"], i["cardRight"] + 1, "tag past its card: %r" % i)
                    classes = {c for i in cut for c in i["cls"].split()}
                    self.assertTrue(classes & {"proj", "squad-tag", "sprint-tag"}, classes)
                    b.shot("tags-ellipsis-%d-%s" % (w, th))


# ====================================================================== board-leftovers-4, other items

def reset_sprint3(b):
    for row in qa.SHOP_TASKS:
        slug, _, pri, owner, sprint = row[:5]
        if sprint != "Sprint 3":
            continue
        want = qa.SHOP_STATUS.get(slug, "backlog")
        if slug == "cart-count-badge":
            want = "done"
        t = b.task(slug)
        fields = {}
        if t["status"] != want:
            fields["status"] = want
        if t["priority"] != pri:
            fields["priority"] = pri
        if fields:
            b.update(slug, **fields)


class Leftovers4(S11Case):
    """board-leftovers-4 items with a board-visible effect (the rest:
    worker unit tests and qa-s11-cli)."""

    seed_fn = staticmethod(qa.seed_s10)

    # -- settings-dialogs-still-put-the-primary-button-fi

    def test_model_form_primary_last_and_key_row(self):
        b = self.fresh("/settings/models")
        b.wait("Array.from(document.querySelectorAll('button')).some(n=>/^Add a model$/.test(n.textContent.trim()))", timeout=10)
        b.js("Array.from(document.querySelectorAll('button')).find(n=>/^Add a model$/.test(n.textContent.trim())).click();true")
        b.wait("!!document.querySelector('.mf-actions')")
        order_js = ("Array.from(document.querySelectorAll('.mf-actions button')).filter(__qa.shown)"
                    ".sort((a,c)=>a.getBoundingClientRect().left-c.getBoundingClientRect().left).map(n=>n.textContent.trim())")
        # a new model: no Test yet (nothing saved to test); primary last
        self.assertEqual(b.js(order_js), ["Close", "Add model"])
        key = b.js("(function(){var i=document.querySelector('.mf-keybox input[type=password]');if(!i)return null;"
                   "return Array.from(i.parentElement.querySelectorAll('button')).map(n=>n.textContent.trim())})()")
        self.assertIsNotNone(key)
        self.assertEqual([k for k in key if k in ("Cancel", "Save key")], ["Cancel", "Save key"], key)
        b.shot("model-form-new-1440-light")
        # an existing model's Edit: Test, Close, then Save changes
        b.js("Array.from(document.querySelectorAll('.mf-actions button')).find(n=>n.textContent.trim()==='Close').click();true")
        b.settle(0.3)
        b.js("Array.from(document.querySelectorAll('button')).find(n=>n.textContent.trim()==='Edit').click();true")
        b.wait("!!document.querySelector('.mf-actions .primary') && "
               "document.querySelector('.mf-actions .primary').textContent === 'Save changes'")
        self.assertEqual(b.js(order_js), ["Test", "Close", "Save changes"])
        b.shot("model-form-edit-1440-light")

    def test_ask_tab_from_send_stays_in_the_dialog(self):
        b = self.fresh()
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask').open")
        b.type("Add a returns page")
        b.settle(0.2)
        # The one stop outside a modal <dialog> is the browser's own UI (the
        # document itself in headless Chrome, the address bar in a windowed
        # one); the next Tab is back in the dialog. Never the page behind.
        seen = []
        for _ in range(12):
            b.key("Tab")
            seen.append(b.js("(function(){var a=document.activeElement;if(a===document.body)return 'browser';"
                             "return a.closest('#ask')?'dialog:'+a.textContent.trim().slice(0,20):'page:'+(a.id||a.className)})()"))
        self.assertEqual([s for s in seen if s.startswith("page")], [], seen)
        self.assertTrue(any(s.startswith("dialog:Send") for s in seen), seen)
        for i, s in enumerate(seen[:-1]):
            if s == "browser":
                self.assertTrue(seen[i + 1].startswith("dialog"), seen)
        b.key("Escape")
        b.key("Escape")

    # -- plugin-test-...-touch-header-w / settings-dialogs: Triage word

    def words(self):
        return self.b.js("""(function(){function on(sel){var l=document.querySelector(sel);
          return !!l&&__qa.shown(l)&&l.getBoundingClientRect().width>2}
          return {triage:on('.triage-open .triage-open-text'), inbox:on('#inbox-open .inbox-label'),
                  requests:on('#requests-toggle .requests-label')}})()""")

    def test_triage_word_from_1440(self):
        # where the item was seen (1440 mouse) and its touch twin (1600):
        # Triage shows its word with Inbox and Requests; below, none do
        for w, touch, want in [(1440, False, True), (1600, True, True), (1440, True, False), (1024, False, False)]:
            with self.subTest(width=w, touch=touch):
                b = self.fresh(width=w, touch=touch)
                got = self.words()
                self.assertEqual(got["triage"], want, "Triage word at %d touch=%r: %r" % (w, touch, got))
                self.assertEqual(got["triage"], got["inbox"], "Triage and Inbox differ at %d touch=%r: %r" % (w, touch, got))
                b.shot("header-words-%d-%s" % (w, "touch" if touch else "mouse"))

    # Was an expectedFailure for qa-bug-header-inbox-word-1280, fixed in
    # c6a59c8 (qa-fixes-s11-a); marker removed by qa-s11-report.
    def test_triage_and_inbox_words_agree_1280_to_1439(self):
        # With a mouse at 1280-1439 px the Inbox showed its word (310-inbox.css
        # hid it only below 1280) while Triage and Requests were icons:
        # the item's inconsistency, one step lower.
        for w in (1280, 1366):
            with self.subTest(width=w):
                b = self.fresh(width=w, touch=False)
                got = self.words()
                b.shot("header-words-%d-mouse" % w)
                self.assertEqual(got["triage"], got["inbox"], "at %d: %r" % (w, got))

    # -- more-activity-feed-noise-and-the-inbox-wording-d

    def feed_rows(self):
        return self.b.js("Array.from(document.querySelectorAll('#activity .feed-row')).map(n=>"
                         "[Number(n.dataset.ev), n.querySelector('.feed-text').textContent])")

    def top(self):
        return max([r[0] for r in self.feed_rows()] or [0])

    def new_rows(self, since, wait=3.0):
        time.sleep(wait)
        return [r for r in self.feed_rows() if r[0] > since]

    def test_feed_one_row_for_triage_accept_and_duplicate_none_for_push_gc(self):
        from pmtool import db, triage
        b = self.fresh()
        b.wait("document.querySelector('#activity .feed-row')")
        since = self.top()
        with contextlib.closing(b.conn()) as c:
            it = triage.add_item(c, P, "Coupon box too small", "Seen at 390", source="worker")
        rows = self.new_rows(since)
        since = self.top()
        with contextlib.closing(b.conn()) as c:
            triage.accept(c, P, it["id"], slug="coupon-box-small")
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "a triage accept: %r" % rows)
        since = self.top()
        with contextlib.closing(b.conn()) as c:
            it2 = triage.add_item(c, P, "Coupon box tiny", "Same thing", source="worker")
        self.new_rows(since, 2)
        since = self.top()
        with contextlib.closing(b.conn()) as c:
            triage.duplicate(c, P, it2["id"], "coupon-box-small")
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "a triage duplicate: %r" % rows)
        # a merge and its auto-push: one row; gc: none
        since = self.top()
        with contextlib.closing(b.conn()) as c:
            tid = db.get_task(c, P, "checkout-summary")["id"]
            db.log_event(c, P, "merge", tid, {"branch": "pm/checkout-summary", "base": "main",
                                              "merge_sha": "abcdef123456", "tests": {"returncode": 0}})
            db.log_event(c, P, "push", tid, {"branch": "main", "merge_sha": "abcdef123456", "remote": "origin"})
            db.log_event(c, P, "gc", None, {"removed": ["pm/checkout-summary"]})
            c.commit()
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "merge + push + gc: %r" % rows)
        self.assertNotRegex(rows[0][1], r"(?i)push")
        self.no_page_errors()

    def test_sheet_has_no_run_transcript_rows(self):
        from pmtool import db
        b = self.fresh()
        with contextlib.closing(b.conn()) as c:
            tid = db.get_task(c, P, "shipping-rates-api")["id"]
            db.log_event(c, P, "run_transcript", tid, {"run": 1, "path": "/tmp/x.jsonl"})
            c.commit()
        kinds = [r["kind"] for r in b.sql("SELECT kind FROM events WHERE task_id=?", (tid,))]
        self.assertIn("run_transcript", kinds)
        b.reload()
        b.click(b.card_sel("shipping-rates-api"))
        b.wait("document.getElementById('detail').open")
        b.wait("document.querySelectorAll('#detail-events li').length > 0")
        text = b.js("document.getElementById('detail-events').innerText")
        self.assertNotRegex(text, r"(?i)transcript", text)
        b.key("Escape")

    def test_inbox_request_wording_is_the_feeds(self):
        from pmtool import requests_store
        b = self.fresh()
        with contextlib.closing(b.conn()) as c:
            r = requests_store.add_request(c, P, "Add a returns page")
            requests_store.add_message(c, P, r["id"], "Planned as returns-page", author="pm")
        want = "The PM replied to request %d" % r["id"]
        b.open("/")
        b.wait("document.querySelector('#activity') && document.querySelector('#activity').innerText.indexOf(%s) >= 0"
               % json.dumps(want), timeout=10)
        b.open("/inbox")
        b.wait("document.querySelector('.inbox-row')")
        inbox = b.js("document.querySelector('.inbox-view').innerText")
        if want not in inbox:  # rows may sit in the collapsed summary
            b.js("var o=document.querySelector('.inbox-other .inbox-row');o&&o.click();true")
            b.settle(0.4)
            inbox = b.js("document.querySelector('.inbox-view').innerText")
        self.assertIn(want, inbox)

    # -- inbox-follow-ups (1)

    def test_inbox_parent_of_qa_bugs_is_not_a_qa_bug(self):
        from pmtool import db, relations
        b = self.fresh()
        with contextlib.closing(b.conn()) as c:
            db.add_task(c, P, "qa-fixes-batch", "Fix the QA bugs of the batch", labels=["qa", "bug"])
            db.add_task(c, P, "qa-bug-logo", "Logo overlaps the menu", labels=["qa", "bug"])
            relations.set_parent(c, P, "qa-bug-logo", "qa-fixes-batch")
        b.open("/inbox")
        b.wait("document.querySelector('.inbox-row')")
        probs = b.js("document.querySelector('.inbox-sec[data-section=problems]').innerText")
        self.assertIn("Logo overlaps the menu", probs)
        self.assertNotIn("Fix the QA bugs of the batch", probs)

    # -- leftovers-from-the-first-qa-fix-batch (4): burn-up and reopened duplicate

    def test_burnup_counts_a_reopened_duplicate_like_the_strip(self):
        b = self.fresh()
        b.update("cart-count-badge", status="backlog")
        try:
            b.reload()
            b.wait("!document.getElementById('burnup').hidden")
            b.settle(0.5)
            strip = re.search(r"(\d+)/(\d+) done", b.text("#sprint-strip"))
            burn = re.search(r"(\d+) of (\d+) done", b.text("#burnup-summary"))
            self.assertEqual(strip.groups(), burn.groups(), (strip.group(0), burn.group(0)))
        finally:
            b.update("cart-count-badge", status="done")


# ====================================================================== qa-fixes-s10-b re-test

MEASURE = r"""(() => {
  const se = document.scrollingElement, wrap = document.querySelector('main > .wrap');
  let last = 0;
  for (const c of wrap.children) {
    const cs = getComputedStyle(c), r = c.getBoundingClientRect();
    if (cs.display === 'none' || cs.visibility === 'hidden' || r.height < 1 || c.classList.contains('sr-only')) continue;
    last = Math.max(last, r.bottom + scrollY);
  }
  const cards = [...document.querySelectorAll('#board .card')].filter(n => __qa.shown(n))
    .filter(n => { const r = n.getBoundingClientRect(); return r.left >= -1 && r.right <= innerWidth + 1; });
  const lastCard = cards.length ? Math.max(...cards.map(n => n.getBoundingClientRect().bottom)) : null;
  const inView = [...document.querySelectorAll('#board .lane')].filter(l => { const r = l.getBoundingClientRect();
    return __qa.shown(l) && r.left >= -1 && r.right <= innerWidth + 1; });
  const empty = inView.filter(l => !l.querySelector('.card')).map(l => Math.round(l.getBoundingClientRect().height));
  // swimlanes: the shown lane's last row cell (an empty one is small, but it is content)
  const lastCell = inView.length ? Math.max(...inView.map(l => l.getBoundingClientRect().bottom)) : null;
  return { sh: se.scrollHeight, ch: se.clientHeight, y: scrollY, last: last, lastCard: lastCard, cards: cards.length,
           pad: parseFloat(getComputedStyle(wrap).paddingBottom), empty: empty, lastCell: lastCell };
})()"""


class PhoneRetest(S11Case):
    """qa-bug-phone-board-empty-band and qa-bug-phone-swimlanes-empty-cells
    (fixed in qa-fixes-s10-b, 384e0a8) at 390, both themes, every lane tab,
    lanes and swimlanes (the list layout has no tabs)."""

    def layout(self, name):
        b = self.b
        if name == "list":
            self.blur()
            b.key("b", "ctrl")
            b.wait("document.getElementById('board').dataset.layout === 'list'")
        elif name == "swimlanes":
            self.blur()
            b.key("V", "shift")
            b.wait("!document.getElementById('display-pop').hidden")
            b.js("var s=document.getElementById('display-group');s.value='priority';"
                 "s.dispatchEvent(new Event('change',{bubbles:true}));true")
            b.key("Escape")
            b.wait("document.querySelectorAll('.swimlane').length >= 2")
        b.settle(0.5)

    def bottom(self):
        b = self.b
        b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
        b.settle(0.4)
        return b.js(MEASURE)

    def check(self, m, what, swim=False):
        self.assertLessEqual(m["sh"], max(m["ch"], m["last"] + m["pad"]) + 1,
                             "%s: page scrolls past its content %r" % (what, m))
        # in swimlanes the last thing is the shown lane's cell in the last
        # row (often a small empty one: P2 with no card in this lane)
        end = m["lastCell"] if swim else m["lastCard"]
        if m["sh"] > m["ch"] and end is not None:
            self.assertLessEqual(m["ch"] - end, m["pad"] + 40,
                                 "%s: empty band under the last card/cell %r" % (what, m))

    def test_every_tab_and_layout(self):
        for th in ("light", "dark"):
            for name in ("lanes", "swimlanes", "list"):
                tabs = ("backlog", "in_progress", "review", "blocked", "done") if name != "list" else (None,)
                for tab in tabs:
                    with self.subTest(theme=th, layout=name, tab=tab):
                        b = self.fresh(width=390, theme=th)
                        self.layout(name)
                        if tab:
                            if b.js("!!document.querySelector('.lane-tab[data-status=\"%s\"]')" % tab):
                                self.phone_tab(tab)
                        b.js("window.scrollTo(0,0);true")
                        if name == "swimlanes":
                            top = b.js(MEASURE)
                            self.assertTrue(all(h < 120 for h in top["empty"]),
                                            "empty swimlane cells of %r px" % top["empty"])
                        m = self.bottom()
                        self.check(m, "%s/%s" % (name, tab), swim=name == "swimlanes")
                        self.assertNoOverflow("phone %s" % name)
                        if tab in ("backlog", "review", None) or name == "swimlanes":
                            b.shot("phone-%s-%s-390-%s" % (name, tab or "all", th))
                        self.no_page_errors()


# ====================================================================== resizeobserver-loop-warning

class ResizeObserverNotice(S11Case):

    def test_no_notice_after_picking_a_saved_view(self):
        b = self.fresh()
        st, _ = b.api("POST", "/api/views/%s" % P, {"name": "Payments", "definition": {"labels": ["payments"]}})
        self.assertIn(st, (200, 201))
        for w in (1440, 1280, 1024):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.fresh(width=w, theme=th)
                    for name in ("Payments", "Running now", "Payments", "Needs me", "Recently done"):
                        self.blur()
                        b.key("v")
                        b.wait("!document.getElementById('views-pop').hidden")
                        b.js("Array.from(document.querySelectorAll('#views-pop .views-item'))"
                             ".find(n=>n.textContent.indexOf(%s)>=0).click();true" % json.dumps(name))
                        b.settle(0.8)
                    b.open("/?view=Payments&label=payments")
                    b.settle(1.2)
                    self.assertEqual([e for e in self.errors() if "ResizeObserver" in e], [])
                    self.no_page_errors()


if __name__ == "__main__":
    unittest.main()
