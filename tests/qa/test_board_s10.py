"""QA of Sprint 10's board core in a real (headless) browser.

Run from the repo root:

    python3 -m unittest discover -s tests/qa -t . -p test_board_s10.py

Like tests/qa/test_board_core.py: every test drives headless Chrome over
the DevTools protocol through ``scripts/qa/board_qa.py`` (a throwaway
PM_DB, ``pmtool.server.BoardServer`` on a free port, the fake assistant).
The real DB and the live board on 8765 are never opened and no model is
called. The module skips when Chrome is not installed.

Drag and drop is driven the way a user does it: the mouse is pressed on a
card's grip and moved in steps with the button held; Chrome starts the
HTML5 drag itself (dragstart in the page fills the drag data), and with
``Input.setInterceptDrags`` hands it back as ``Input.dragIntercepted``; the
rest of the gesture is replayed with ``Input.dispatchDragEvent``
(dragEnter/dragOver, then drop, or Escape + dragCancel) carrying that
data. See ``Board.drag`` in board_qa.py. Every move is checked in the DOM,
in the DB (tasks.rank / status) and again after a reload.

Tests marked ``@unittest.expectedFailure`` are open bugs filed by this QA
task (qa-s10-board-core); each names its slug. Report:
docs/qa/sprint-10/board-core.md.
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
HINT = "Switch to Manual order to arrange cards"


def setUpModule():
    if CHROME is None:
        raise unittest.SkipTest("Chrome is not installed: browser QA skipped")


class S10Case(unittest.TestCase):
    """One seeded board + Chrome for the whole class."""

    seed_fn = None
    b = None

    @classmethod
    def setUpClass(cls):
        if CHROME is None:
            raise unittest.SkipTest("Chrome is not installed")
        cls.b = qa.Board(seed_fn=cls.seed_fn)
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
        b.wait("document.querySelector('.card') || document.querySelector('.inbox-view')")
        return b

    def blur(self):
        self.b.js("document.activeElement && document.activeElement.blur(); true")

    def until(self, fn, want, timeout=6):
        """Poll ``fn()`` until it returns ``want``; returns the last value."""
        end = time.monotonic() + timeout
        while True:
            got = fn()
            if got == want or time.monotonic() > end:
                return got
            time.sleep(0.15)

    def no_page_errors(self):
        # Sprint 11 QA: no ResizeObserver notice is ignored any more
        # (resizeobserver-loop-warning fixed in 1943a81, qa-fixes-s10-b).
        self.assertEqual(self.b.js("window.__qaErrors || []"), [])

    def assertNoOverflow(self, what=""):
        o = self.b.js("__qa.overflow()")
        self.assertLessEqual(o["page"], o["width"] + 1,
                             "%s overflows: %r" % (what, o["offenders"][:4]))

    def painted(self, sel):
        return bool(self.b.js("""(function(){var n=document.querySelector(%s);
          if(!n||!__qa.shown(n))return false;var r=n.getBoundingClientRect();
          for(var p=n.parentElement;p;p=p.parentElement){var q=p.getBoundingClientRect(),s=getComputedStyle(p);
            if(s.overflow!=='visible'&&(q.width<2||q.height<2))return false;}
          var t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
          return !!t&&(n.contains(t)||t.contains(n)||n.closest('a,button')===t.closest('a,button'));})()"""
                              % json.dumps(sel)))


def reset_sprint3(b):
    """Every Sprint 3 task back in its seeded lane and priority (the class
    shares one DB; drags move cards around)."""
    for row in qa.SHOP_TASKS:
        slug, _, pri, owner, sprint = row[:5]
        if sprint != "Sprint 3":
            continue
        want = qa.SHOP_STATUS.get(slug, "backlog")
        if slug == "cart-count-badge":
            want = "done"  # the duplicate
        t = b.task(slug)
        fields = {}
        if t["status"] != want:
            fields["status"] = want
        if t["priority"] != pri:
            fields["priority"] = pri
        if fields:
            b.update(slug, **fields)


# ====================================================================== task-manual-order

class ManualOrderDrag(S10Case):
    """task-manual-order: real drag and drop, the keyboard path, the phone."""

    H = 1800  # tall enough that a whole lane is in the window (no auto-scroll)

    def setUp(self):
        reset_sprint3(self.b)

    def manual(self, width=1440, theme="light", touch=None):
        b = self.fresh(width=width, theme=theme, touch=touch, height=self.H)
        b.set_order("manual")
        b.wait("document.getElementById('display-order').value === 'manual'")
        return b

    def rank_events(self):
        return len(self.b.sql("SELECT id FROM events WHERE kind='task_rank'"))

    def assertOrder(self, status, want, after_reload=True, msg=""):
        b = self.b
        self.assertEqual(self.until(lambda: b.lane_ids(status), want), want, "DOM order of %s %s" % (status, msg))
        self.assertEqual(self.until(lambda: b.db_order(status), want), want, "DB rank order of %s" % status)
        if after_reload:
            b.reload()
            b.wait("document.querySelector('.card')")
            self.assertEqual(b.js("document.getElementById('display-order') ? "
                                  "document.getElementById('display-order').value : null"), "manual")
            self.assertEqual(self.until(lambda: b.lane_ids(status), want), want,
                             "order of %s after a reload" % status)

    def assertDragClean(self):
        b = self.b
        b.settle(0.3)
        self.assertFalse(b.js("!!document.querySelector('.card.dragging')"), "a card still looks dragged")
        self.assertFalse(b.js("!!document.querySelector('#board .lane.drop')"), "a lane still looks like a drop target")
        self.assertFalse(b.js("(function(){var l=document.querySelector('.rank-line');return !!l&&!l.hidden})()"),
                         "the insertion line stayed")

    # ---- inside a lane

    def test_drag_up_inside_lane(self):
        b = self.manual()
        ids = b.lane_ids("backlog")
        self.assertGreaterEqual(len(ids), 5)
        last = ids[-1]
        line = {}

        def look():
            line.update(b.js("(function(){var l=document.querySelector('.rank-line');"
                             "if(!l||l.hidden)return {shown:false};var r=l.getBoundingClientRect();"
                             "return {shown:true, y:r.top+r.height/2}})()"))
            line["between"] = [b.card_point(ids[0], "bottom")[1] + 6, b.card_point(ids[1], "top")[1] - 6]

        res = b.drag(b.handle_sel(last), lambda: b.card_point(ids[1], "top"), before_end=look)
        self.assertTrue(res["started"], "Chrome did not start a drag from the grip")
        self.assertEqual([i["mimeType"] for i in res["data"]["items"]][0], "application/x-pm-task")
        # while held, the line sits between the first and second card
        self.assertTrue(line.get("shown"), "no insertion line while dragging")
        lo, hi = line["between"]
        self.assertTrue(lo - 8 <= line["y"] <= hi + 8, line)
        want = [ids[0], last] + ids[1:-1]
        self.assertOrder("backlog", want, after_reload=False)
        self.assertIn("position 2 of %d in Backlog" % len(ids), b.text("#undo-text") or "")
        self.assertOrder("backlog", want)
        self.assertDragClean()
        self.no_page_errors()

    def test_drag_down_inside_lane(self):
        b = self.manual()
        ids = b.lane_ids("backlog")
        first = ids[0]
        res = b.drag(b.handle_sel(first), lambda: b.card_point(ids[2], "bottom"))
        self.assertTrue(res["started"])
        want = [ids[1], ids[2], first] + ids[3:]
        self.assertOrder("backlog", want)
        self.assertDragClean()

    def test_drag_to_top_and_bottom_of_lane(self):
        b = self.manual()
        ids = b.lane_ids("backlog")
        # the top: over the upper half of the first card
        self.assertTrue(b.drag(b.handle_sel(ids[3]), lambda: b.card_point(ids[0], "top"))["started"])
        want = [ids[3]] + ids[:3] + ids[4:]
        self.assertOrder("backlog", want, after_reload=False)
        # the bottom: the empty part of the lane under its last card
        def below_last():
            x, y = b.card_point(want[-1], "bottom")
            lane = b.js("document.querySelector('#board .lane[data-status=\"backlog\"]').getBoundingClientRect().bottom")
            pt = (x, min(y + 30, lane - 4, b.js("innerHeight") - 2))
            self.assertGreater(pt[1], y + 6, "no room under the last card in the window")
            hit.append(b.js("(function(){var n=document.elementFromPoint(%f,%f);"
                            "return n?n.tagName+'.'+n.className+' '+(n.closest('.lane')||{dataset:{}}).dataset.status:null})()" % pt))
            return pt
        hit = []
        self.assertTrue(b.drag(b.handle_sel(want[1]), below_last)["started"])
        want = [want[0]] + want[2:] + [want[1]]
        self.assertOrder("backlog", want, after_reload=False, msg=hit)
        self.assertOrder("backlog", want)
        self.assertDragClean()

    # ---- to another lane

    def test_drag_to_another_lane_sets_status_and_place(self):
        b = self.manual()
        src = b.lane_ids("backlog")
        dst = b.lane_ids("in_progress")
        moving = src[1]
        b.drag(b.handle_sel(moving), lambda: b.card_point(dst[1], "top"))
        self.assertEqual(self.until(lambda: b.task(moving)["status"], "in_progress"), "in_progress")
        want = [dst[0], moving] + dst[1:]
        self.assertOrder("in_progress", want, after_reload=False)
        self.assertNotIn(moving, b.lane_ids("backlog"))
        toast = b.text("#undo-text") or ""
        self.assertIn("In progress", toast)
        # Undo puts it back: status and place
        b.click("#undo-btn")
        self.assertEqual(self.until(lambda: b.task(moving)["status"], "backlog"), "backlog")
        self.assertOrder("backlog", src, after_reload=False)
        # again, and this time it stays after a reload
        b.drag(b.handle_sel(moving), lambda: b.card_point(dst[0], "top"))
        self.assertEqual(self.until(lambda: b.task(moving)["status"], "in_progress"), "in_progress")
        self.assertOrder("in_progress", [moving] + dst)
        self.assertDragClean()
        self.no_page_errors()

    # ---- cancelled

    def test_drag_cancelled_with_escape_changes_nothing(self):
        b = self.manual()
        ids = b.lane_ids("backlog")
        dst = b.lane_ids("in_progress")
        before = self.rank_events()
        res = b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[0], "top"), end="escape")
        self.assertTrue(res["started"])
        b.settle(0.8)
        self.assertEqual(b.lane_ids("backlog"), ids)
        self.assertEqual(b.db_order("backlog"), ids)
        self.assertEqual(self.rank_events(), before, "a cancelled drag sent a move")
        self.assertDragClean()
        # also when held over another lane
        res = b.drag(b.handle_sel(ids[0]), lambda: b.card_point(dst[0], "top"), end="escape")
        b.settle(0.8)
        self.assertEqual(b.task(ids[0])["status"], "backlog")
        self.assertEqual(b.lane_ids("in_progress"), dst)
        self.assertDragClean()

    # ---- another order on

    def test_drag_inside_lane_without_manual_order_hints(self):
        b = self.fresh(height=self.H)
        self.assertNotEqual(b.js("document.getElementById('display-order').value"), "manual")
        ids = b.lane_ids("backlog")
        b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[0], "top"))
        b.settle(0.6)
        self.assertEqual(b.lane_ids("backlog"), ids)
        said = (b.text("#undo-text") or "") + " " + (b.text("#announcer") or "")
        self.assertIn(HINT, said)
        # a drop in another lane still moves it (the old lane drop)
        dst = b.lane_ids("in_progress")
        b.drag(b.handle_sel(ids[0]), lambda: b.card_point(dst[0], "top"))
        self.assertEqual(self.until(lambda: b.task(ids[0])["status"], "in_progress"), "in_progress")
        self.assertDragClean()

    # ---- widths and themes

    def test_drag_at_1024_and_1440_light_and_dark(self):
        for w in (1024, 1440):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.manual(width=w, theme=th)
                    ids = b.lane_ids("todo") or b.lane_ids("backlog")
                    lane = "todo" if b.lane_ids("todo") else "backlog"
                    shown = {}
                    b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[0], "top"),
                           before_end=lambda: shown.update(line=b.js(
                               "(function(){var l=document.querySelector('.rank-line');return !!l&&!l.hidden})()")))
                    self.assertTrue(shown.get("line"))
                    self.assertOrder(lane, [ids[-1]] + ids[:-1], after_reload=False)
                    self.assertNoOverflow("board after a drag")

    # ---- the keyboard path

    def test_keyboard_alt_arrows(self):
        b = self.manual()
        ids = b.lane_ids("backlog")
        n = len(ids)
        b.focus_card(ids[2])
        b.key("ArrowUp", "alt")
        want = [ids[0], ids[2], ids[1]] + ids[3:]
        self.assertOrder("backlog", want, after_reload=False)
        self.assertIn("position 2 of %d in Backlog" % n, (b.text("#undo-text") or "") + (b.announcer() or ""))
        self.assertEqual(b.active()["dataId"], b.tid(ids[2]), "focus left the moved card")
        b.key("ArrowDown", "alt")
        self.assertOrder("backlog", ids, after_reload=False)
        b.focus_card(ids[2])
        b.key("ArrowDown", "alt", "shift")
        want = ids[:2] + ids[3:] + [ids[2]]
        self.assertOrder("backlog", want, after_reload=False)
        b.focus_card(ids[2])
        b.key("ArrowUp", "alt", "shift")
        want = [ids[2]] + ids[:2] + ids[3:]
        self.assertOrder("backlog", want)
        # at the top already: says so, changes nothing
        b.focus_card(ids[2])
        before = self.rank_events()
        b.key("ArrowUp", "alt")
        self.assertIn("already at the top", b.announcer() or "")
        self.assertEqual(self.rank_events(), before)
        # Ctrl+Z undoes the last move
        b.focus_card(ids[3])
        b.key("ArrowUp", "alt")
        moved = self.until(lambda: b.lane_ids("backlog").index(ids[3]), 2)
        self.assertEqual(moved, 2)
        b.key("z", "ctrl")
        self.assertEqual(self.until(lambda: b.lane_ids("backlog").index(ids[3]), 3), 3)
        self.no_page_errors()

    def test_keyboard_without_manual_order_says_how(self):
        b = self.fresh(height=self.H)
        ids = b.lane_ids("backlog")
        b.focus_card(ids[2])
        b.key("ArrowUp", "alt")
        self.assertIn(HINT, b.announcer() or "")
        self.assertEqual(b.lane_ids("backlog"), ids)

    # ---- the phone

    def test_phone_move_menu_top_bottom_and_grip(self):
        b = self.manual(width=390, theme="light")
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.4)
        ids = b.lane_ids("backlog")
        # the grip is shown on touch and is a 44 px target
        g = b.js("(function(){var n=document.querySelector(%s);var r=n.getBoundingClientRect();"
                 "return [r.width,r.height,getComputedStyle(n).opacity]})()" % json.dumps(b.handle_sel(ids[-1])))
        self.assertGreaterEqual(min(g[0], g[1]), 44, g)
        self.assertEqual(g[2], "1")
        # Move menu: Move to top / Move to bottom
        b.click(b.card_sel(ids[-1], part="button.move"))
        b.wait("Array.from(document.querySelectorAll('[role=menuitem],[role=menuitemradio]'))"
               ".some(n=>__qa.shown(n) && /Move to top/.test(n.textContent))")
        b.js("Array.from(document.querySelectorAll('[role=menuitem],[role=menuitemradio]'))"
             ".find(n=>__qa.shown(n) && /Move to top/.test(n.textContent)).click();true")
        want = [ids[-1]] + ids[:-1]
        self.assertOrder("backlog", want, after_reload=False)
        b.click(b.card_sel(want[0], part="button.move"))
        b.wait("Array.from(document.querySelectorAll('[role=menuitem],[role=menuitemradio]'))"
               ".some(n=>__qa.shown(n) && /Move to bottom/.test(n.textContent))")
        items = b.js("Array.from(document.querySelectorAll('[role=menuitem],[role=menuitemradio]'))"
                     ".filter(n=>__qa.shown(n)).map(n=>[n.textContent.trim(), Math.round(n.getBoundingClientRect().height)])")
        for text, h in items:
            self.assertGreaterEqual(h, 44, "menu row %r is %d px on the phone" % (text, h))
        b.js("Array.from(document.querySelectorAll('[role=menuitem],[role=menuitemradio]'))"
             ".find(n=>__qa.shown(n) && /Move to bottom/.test(n.textContent)).click();true")
        self.assertOrder("backlog", ids, after_reload=False)
        self.assertNoOverflow("phone board")
        self.no_page_errors()


# ====================================================================== sprint-combobox

class SprintCombobox(S10Case):
    """sprint-combobox on a project with 36 sprints."""

    seed_fn = staticmethod(qa.seed_s10)

    def rows(self, field):
        """(label, status) of the shown rows of the box's list."""
        return self.b.js("Array.from(document.querySelectorAll('#%s-combo-list [role=option]'))"
                         ".filter(n=>__qa.shown(n)).map(n=>[n.querySelector('.combo-label').textContent,"
                         "(n.querySelector('.combo-status')||{}).textContent||''])" % field)

    def sprint_rows(self, field):
        return [r[0] for r in self.rows(field) if r[0] not in ("All sprints", "No sprint")]

    def active_label(self, field):
        return self.b.js("(function(){var i=document.getElementById('%s-combo');"
                         "var a=i.getAttribute('aria-activedescendant');var n=a&&document.getElementById(a);"
                         "return n?n.querySelector('.combo-label').textContent:null})()" % field)

    def open_box(self, field):
        """Focus the box (Tab would do the same), which opens its list."""
        b = self.b
        b.js("(function(){var i=document.getElementById('%s-combo');"
             "if(document.activeElement===i)i.blur();i.focus()})();true" % field)
        b.wait("document.getElementById('%s-combo').getAttribute('aria-expanded') === 'true'" % field)

    def board_state(self):
        b = self.b
        b.settle(0.6)
        return {"value": b.js("document.getElementById('sprint').value"),
                "url": b.js("location.search"),
                "strip": b.js("(function(){var s=document.getElementById('sprint-strip');"
                              "return s?s.innerText.split('\\n')[0]:null})()"),
                "cards": b.js("document.querySelectorAll('#board .card').length")}

    def test_36_sprints_and_aria(self):
        b = self.fresh()
        n = b.sql("SELECT COUNT(*) AS n FROM sprints WHERE project=?", (P,))[0]["n"]
        self.assertGreaterEqual(n, 30)
        self.open_box("sprint")
        names = self.sprint_rows("sprint")
        # every active and planned sprint (closed ones are hidden), in order
        self.assertEqual(len(names), n - 2, names)
        self.assertEqual(names[0], "Sprint 3")
        inp = b.js("(function(){var i=document.getElementById('sprint-combo');return [i.getAttribute('role'),"
                   "i.getAttribute('aria-controls'),document.getElementById(i.getAttribute('aria-labelledby')).textContent]})()")
        self.assertEqual(inp[0], "combobox")
        self.assertEqual(inp[1], "sprint-combo-list")
        self.assertEqual(inp[2].strip(), "Sprint")
        # the list scrolls inside its capped popup, which stays in the window
        self.assertEqual(b.js("__qa.outside('.combo-pop')"), [])
        self.assertLessEqual(b.js("document.getElementById('sprint-combo-list').closest('.combo-pop').getBoundingClientRect().height"), 900)
        b.key("Escape")

    def test_header_box_narrows_and_enter_picks_like_the_old_select(self):
        b = self.fresh()
        self.open_box("sprint")
        b.type("pay")
        b.settle(0.3)
        self.assertEqual(self.sprint_rows("sprint"), ["Payments hardening", "Payments v2"])
        self.assertEqual(self.active_label("sprint"), "Payments hardening")
        b.settle(0.3)
        # the polite live region says the count
        self.assertIn("2 sprints match",
                      " ".join(b.js("Array.from(document.querySelectorAll('[role=status]')).map(n=>n.textContent)")))
        b.key("ArrowDown")
        self.assertEqual(self.active_label("sprint"), "Payments v2")
        b.key("Enter")
        b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'false'")
        self.assertEqual(b.js("document.getElementById('sprint-combo').value"), "Payments v2")
        picked = self.board_state()
        self.assertEqual(picked["value"], "s:Payments v2")
        # the old dropdown's way to the same sprint gives the same board
        b.open("/", clear=True)
        b.js("var s=document.getElementById('sprint');s.value='s:Payments v2';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        old = self.board_state()
        self.assertEqual(picked, old)
        # Home / End, Up
        self.open_box("sprint")
        b.key("End")
        last = self.active_label("sprint")
        b.key("Home")
        self.assertNotEqual(self.active_label("sprint"), last)
        b.key("Escape")
        self.no_page_errors()

    def test_no_match_and_escape_restore(self):
        b = self.fresh()
        before = b.js("document.getElementById('sprint').value")
        shown = b.js("document.getElementById('sprint-combo').value")
        self.open_box("sprint")
        b.type("zzz")
        b.settle(0.2)
        self.assertEqual(self.sprint_rows("sprint"), [])
        self.assertTrue(b.js("Array.from(document.querySelectorAll('.combo-empty')).some(n=>__qa.shown(n) && /No sprint matches/.test(n.textContent))"))
        b.key("Enter")
        b.settle(0.2)
        self.assertEqual(b.js("document.getElementById('sprint').value"), before)
        b.key("Escape")
        b.settle(0.2)
        self.assertEqual(b.js("document.getElementById('sprint-combo').getAttribute('aria-expanded')"), "false")
        self.assertEqual(b.js("document.getElementById('sprint-combo').value"), shown)
        # typed but not picked, then leaving: the previous choice again
        self.open_box("sprint")
        b.type("holi")
        b.key("Tab")
        b.settle(0.2)
        self.assertEqual(b.js("document.getElementById('sprint').value"), before)
        self.assertEqual(b.js("document.getElementById('sprint-combo').value"), shown)

    def test_detail_sheet_box(self):
        b = self.fresh()
        b.click(b.card_sel("refund-flow"))
        b.wait("document.getElementById('detail').open")
        self.open_box("detail-sprint")
        b.type("holi")
        b.settle(0.2)
        self.assertEqual(self.sprint_rows("detail-sprint"), ["Holiday freeze"])
        b.key("Enter")
        self.assertEqual(self.until(lambda: b.task("refund-flow")["sprint"], "Holiday freeze"), "Holiday freeze")
        self.assertTrue(b.js("document.getElementById('detail').open"), "Enter closed the sheet")
        # Esc on an open list closes the list only; the next Esc the sheet
        self.open_box("detail-sprint")
        b.key("Escape")
        b.settle(0.2)
        self.assertTrue(b.js("document.getElementById('detail').open"))
        b.key("Escape")
        b.wait("!document.getElementById('detail').open")
        # the old select's way: the same stored change
        b.click(b.card_sel("csv-export"))
        b.wait("document.getElementById('detail').open")
        b.js("var s=document.getElementById('detail-sprint');s.value='Holiday freeze';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        self.assertEqual(self.until(lambda: b.task("csv-export")["sprint"], "Holiday freeze"), "Holiday freeze")
        b.key("Escape")
        ev = {}
        for slug in ("refund-flow", "csv-export"):
            rows = b.sql("SELECT kind, data FROM events WHERE task_id=? ORDER BY id DESC LIMIT 3", (b.tid(slug),))
            ev[slug] = sorted((r["kind"], sorted(json.loads(r["data"]).get("changes", {}).keys())) for r in rows
                              if "sprint" in r["data"])[:1]
        self.assertEqual(ev["refund-flow"], ev["csv-export"])
        self.no_page_errors()

    def test_new_task_box(self):
        b = self.fresh()
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        b.type("Gift message on the receipt")
        self.open_box("create-sprint")
        b.type("mobile")
        b.settle(0.2)
        self.assertEqual(self.sprint_rows("create-sprint"), ["Mobile launch"])
        b.key("Enter")
        self.assertTrue(b.js("document.getElementById('create').open"), "Enter submitted the form")
        self.assertEqual(b.js("document.getElementById('create-sprint').value"), "Mobile launch")
        b.key("Enter", "ctrl")
        b.wait("!document.getElementById('create').open")
        t = self.until(lambda: b.task("gift-message-on-the-receipt") and b.task("gift-message-on-the-receipt")["sprint"],
                       "Mobile launch")
        self.assertEqual(t, "Mobile launch")
        self.no_page_errors()

    def test_widths_and_themes(self):
        for w in (390, 1024, 1440):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.fresh(width=w, theme=th)
                    if w == 390:
                        b.click("#filters-toggle")
                        b.settle(0.3)
                    self.open_box("sprint")
                    b.type("sprint 2")
                    b.settle(0.3)
                    self.assertEqual(self.sprint_rows("sprint"), ["Sprint %d" % n for n in range(20, 29 + 1)])
                    self.assertEqual(b.js("__qa.outside('.combo-pop')"), [])
                    self.assertNoOverflow("sprint list open")
                    self.assertEqual(b.js("__qa.contrast('#sprint-combo-list')"), [])
                    r = b.rect("#sprint-combo-o1") or b.js("(function(){var n=document.querySelector('#sprint-combo-list [role=option]');"
                                                           "var r=n.getBoundingClientRect();return {h:r.height}})()")
                    self.assertGreaterEqual(r["h"], 44 if w == 390 else 24)
                    b.key("Escape")


# ====================================================================== inbox-important-only

class InboxImportant(S10Case):
    seed_fn = staticmethod(qa.seed_s10)

    def test_sections_order_rollups_and_summary(self):
        b = self.fresh("/inbox")
        b.wait("document.querySelector('.inbox-row')")
        secs = b.js("Array.from(document.querySelectorAll('.inbox-view .inbox-sec')).filter(n=>!n.hidden)"
                    ".map(n=>[n.dataset.section, n.querySelector('h3').textContent])")
        self.assertEqual([s[0] for s in secs], ["waiting", "problems", "results"], secs)
        self.assertTrue(all(re.search(r"\(\d+\)$", s[1]) for s in secs), secs)
        # the summary line comes after the sections, collapsed
        order = b.js("(function(){var r=document.querySelector('.inbox-sec[data-section=results]');"
                     "var o=document.querySelector('.inbox-other-list');"
                     "return !!(r.compareDocumentPosition(o) & Node.DOCUMENT_POSITION_FOLLOWING)})()")
        self.assertTrue(order)
        other = b.js("(function(){var b=document.querySelector('.inbox-other .inbox-row');"
                     "return [b.textContent.trim(), b.getAttribute('aria-expanded')]})()")
        self.assertRegex(other[0], r"\d+ other updates?")
        self.assertEqual(other[1], "false")
        # Results: one roll-up per sprint, with the right counts
        roll = b.js("Array.from(document.querySelectorAll('.inbox-sec[data-section=results] .inbox-row[aria-expanded]'))"
                    ".map(n=>n.querySelector('.inbox-title').textContent.replace(/^Unread: /,''))")
        names = [r.split(":")[0] for r in roll]
        self.assertEqual(sorted(names), sorted(set(names)), "a sprint has two roll-ups: %r" % roll)
        want = {"Sprint 1": 2, "Sprint 2": 3, "Sprint 3": 3, "No sprint": 1}
        for name, n in want.items():
            got = [r for r in roll if r.startswith(name + ":")]
            self.assertTrue(got, "no roll-up for %s: %r" % (name, roll))
            self.assertRegex(got[0], r"%s: %d tasks? merged" % (re.escape(name), n))
        self.assertRegex([r for r in roll if r.startswith("Sprint 2:")][0], r"1 with warnings")
        # no merged task also as its own item
        own = b.js("Array.from(document.querySelectorAll('.inbox-sec .inbox-item > .inbox-line .inbox-title'))"
                   ".map(n=>n.textContent)")
        self.assertFalse([t for t in own if "Product catalog API" in t], own)
        # Enter on a roll-up expands it in place; its rows are the merged tasks
        b.js("Array.from(document.querySelectorAll('.inbox-sec[data-section=results] .inbox-row[aria-expanded]'))"
             ".find(n=>/Sprint 2:/.test(n.textContent)).focus();true")
        b.key("Enter")
        b.wait("document.activeElement.getAttribute('aria-expanded') === 'true'")
        members = b.js("Array.from(document.activeElement.closest('li').querySelectorAll('.inbox-members .inbox-row'))"
                       ".filter(n=>__qa.shown(n)).map(n=>n.textContent)")
        self.assertEqual(len(members), 3, members)
        # Enter on the summary line expands it
        b.js("document.querySelector('.inbox-other .inbox-row').focus();true")
        b.key("Enter")
        b.wait("document.querySelector('.inbox-other .inbox-row').getAttribute('aria-expanded') === 'true'")
        self.assertNoOverflow("inbox")
        self.no_page_errors()

    def test_qa_bug_in_failures_section(self):
        b = self.fresh("/inbox")
        b.wait("document.querySelector('.inbox-row')")
        probs = b.js("document.querySelector('.inbox-sec[data-section=problems]').innerText")
        self.assertIn("Cart total ignores the coupon", probs)

    def badge_and_counts(self):
        b = self.b
        st, data = b.api("GET", "/api/inbox?project=%s" % P)
        self.assertEqual(st, 200)
        badge = b.js("(function(){var c=document.querySelector('#inbox-open .count');"
                     "return c && !c.hidden ? Number(c.textContent) : 0})()")
        return badge, data

    def test_badge_counts_what_waits_on_you(self):
        # PM decision (comment #24 on qa-bug-inbox-badge-counts-waiting-
        # only): the header badge and the tab title count only what waits
        # on the user; unread failures, QA bugs and merge roll-ups never add
        # to it (they stay in the page's "N unread" and the JSON). Sprint 11
        # QA: asserted exactly, on the board and on /inbox, with a seed
        # where unread > waiting so the two can't agree by chance.
        for path in ("/", "/inbox"):
            with self.subTest(path=path):
                b = self.fresh(path)
                b.wait("document.querySelector('.inbox-row') || document.querySelector('.card')")
                b.settle(0.5)
                badge, data = self.badge_and_counts()
                waiting = len([i for i in data["items"] if i.get("section") == "waiting"])
                self.assertGreater(data["unread"], data["waiting"], "the seed should have unread > waiting")
                self.assertEqual(badge, data["waiting"])
                self.assertEqual(badge, waiting)
                self.assertNotEqual(badge, data["unread"])
                self.assertIn("%d waiting on you" % badge if badge else "Inbox",
                              b.js("document.getElementById('inbox-open').getAttribute('aria-label')"))
                title = re.match(r"\((\d+)\)", b.js("document.title"))
                self.assertEqual(int(title.group(1)) if title else 0, data["waiting"],
                                 "tab title: %r" % b.js("document.title"))
                if path == "/inbox":
                    sub = b.js("document.querySelector('.inbox-sub').textContent")
                    m = re.match(r"(\d+) waiting on you", sub)
                    self.assertEqual(int(m.group(1)) if m else 0, badge, sub)

    # test_badge_equals_unread_in_three_sections (expectedFailure for
    # qa-bug-inbox-badge-counts-waiting-only) was removed by qa-s10-report:
    # the PM closed the bug as intended (comment #24: the badge counts only
    # what waits on you); test_badge_counts_what_waits_on_you checks that.

    def test_widths_and_themes(self):
        for w in (390, 1024, 1440):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.fresh("/inbox", width=w, theme=th)
                    b.wait("document.querySelector('.inbox-row')")
                    self.assertNoOverflow("inbox")
                    self.assertEqual(b.js("__qa.contrast('.inbox-view')"), [])
                    # PM decision (#24): the badge is what waits on you
                    badge, data = self.badge_and_counts()
                    self.assertEqual(badge, data["waiting"])
                    if w == 390:
                        small = b.js("Array.from(document.querySelectorAll('.inbox-view .inbox-row'))"
                                     ".filter(n=>__qa.shown(n) && n.getBoundingClientRect().height<44).length")
                        self.assertEqual(small, 0)


# ====================================================================== feed-noise-2, one row per edit

class FeedOneRow(S10Case):
    """feed-noise-2 and activity-shows-two-rows-for-every-board-quick-ed."""

    def feed_rows(self):
        return self.b.js("Array.from(document.querySelectorAll('#activity .feed-row')).map(n=>"
                         "[Number(n.dataset.ev), n.querySelector('.feed-text').textContent])")

    def new_rows(self, since, wait=2.5):
        time.sleep(wait)  # a poll or two
        return [r for r in self.feed_rows() if r[0] > since]

    def top(self):
        rows = self.feed_rows()
        return max([r[0] for r in rows] or [0])

    def test_one_row_per_quick_edit(self):
        b = self.fresh()
        b.wait("document.querySelector('#activity .feed-row')")
        since = self.top()
        b.focus_card("newsletter-signup")
        b.key("p")
        b.wait("!document.getElementById('quick-menu').hidden")
        b.key("1")
        b.wait("!document.getElementById('undo-toast').hidden")
        rows = self.new_rows(since)
        mine = [r for r in rows if "Newsletter signup" in r[1]]
        self.assertEqual(len(mine), 1, rows)
        # a status change by keys: one row too
        since = self.top()
        b.focus_card("newsletter-signup")
        b.key("s")
        b.wait("!document.getElementById('quick-menu').hidden")
        b.key("ArrowDown")
        b.key("Enter")
        rows = self.new_rows(since)
        self.assertEqual(len([r for r in rows if "Newsletter signup" in r[1]]), 1, rows)
        # a drag between lanes: one row
        since = self.top()
        b.open("/", height=1500)
        dst = b.lane_ids("review")
        b.drag(b.handle_sel("stock-alerts"), lambda: b.card_point(dst[0], "top"))
        self.assertEqual(self.until(lambda: b.task("stock-alerts")["status"], "review"), "review")
        rows = self.new_rows(since)
        self.assertEqual(len([r for r in rows if "back in stock" in r[1]]), 1, rows)
        self.no_page_errors()

    def test_one_row_per_relation(self):
        b = self.fresh()
        b.wait("document.querySelector('#activity .feed-row')")
        since = self.top()
        st, _ = b.api("POST", "/api/relations/%s/stock-alerts" % P, {"kind": "related", "other": "wishlist"})
        self.assertIn(st, (200, 201))
        rows = self.new_rows(since, 3)
        self.assertEqual(len(rows), 1, rows)
        since = self.top()
        st, _ = b.api("DELETE", "/api/relations/%s/stock-alerts/wishlist?kind=related" % P)
        self.assertIn(st, (200, 204))
        rows = self.new_rows(since, 3)
        self.assertEqual(len(rows), 1, rows)

    def test_views_favourites_quiet(self):
        b = self.fresh()
        b.wait("document.querySelector('#activity .feed-row')")
        since = self.top()
        st, _ = b.api("POST", "/api/favourites/%s" % P, {"kind": "task", "ref": "invoice-pdf"})
        self.assertIn(st, (200, 201))
        st, _ = b.api("POST", "/api/views/%s" % P, {"name": "Quiet view", "definition": {"label": "ux"}})
        rows = self.new_rows(since, 3)
        self.assertEqual(rows, [], "view/favourite saves added feed rows")

    def test_request_steps_once(self):
        b = self.fresh()
        b.wait("document.querySelector('#activity .feed-row')")
        since = self.top()
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask').open")
        b.type("Add a returns page")
        b.key("Enter", "ctrl")
        b.wait("document.getElementById('ask-result-h')", timeout=20)
        b.key("Escape")
        rows = self.new_rows(since, 3)
        texts = [r[1] for r in rows]
        self.assertEqual(len(texts), len(set(texts)), "duplicate rows: %r" % texts)
        self.assertFalse([t for t in texts if "assistant run updated" in t], texts)

    def test_sheet_skips_inbox_kinds(self):
        b = self.fresh()
        st, _ = b.api("POST", "/api/inbox/read", {"project": P, "key": "task:invoice-pdf"})
        self.assertEqual(st, 200)
        st, _ = b.api("POST", "/api/inbox/snooze", {"project": P, "key": "task:invoice-pdf",
                                                   "until": "2099-01-01T00:00:00Z"})
        self.assertEqual(st, 200)
        self.assertTrue(b.sql("SELECT id FROM events WHERE kind LIKE 'inbox%%' AND task_id=?", (b.tid("invoice-pdf"),)))
        b.reload()
        b.click(b.card_sel("invoice-pdf"))
        b.wait("document.getElementById('detail').open")
        b.wait("document.querySelectorAll('#detail-events li').length > 0")
        text = b.js("document.getElementById('detail-events').innerText")
        self.assertNotRegex(text, r"(?i)\b(marked read|snooz)", text)
        b.key("Escape")


# ====================================================================== board-main-scroll-empty-space

MEASURE = r"""(() => {
  const se = document.scrollingElement, wrap = document.querySelector('main > .wrap');
  let last = 0;
  for (const c of wrap.children) {
    const cs = getComputedStyle(c), r = c.getBoundingClientRect();
    if (cs.display === 'none' || cs.visibility === 'hidden' || r.height < 1 || c.classList.contains('sr-only')) continue;
    last = Math.max(last, r.bottom + scrollY);
  }
  // (on the phone the other lanes sit beside the window, in a scroller)
  const cards = [...document.querySelectorAll('#board .card')].filter(n => __qa.shown(n))
    .filter(n => { const r = n.getBoundingClientRect(); return r.left >= -1 && r.right <= innerWidth + 1; });
  const lastCard = cards.length ? Math.max(...cards.map(n => n.getBoundingClientRect().bottom)) : null;
  const fab = document.getElementById('new-task-fab');
  const fr = fab && __qa.shown(fab) ? fab.getBoundingClientRect() : null;
  return { sh: se.scrollHeight, ch: se.clientHeight, y: scrollY, last: last, lastCard: lastCard,
           pad: parseFloat(getComputedStyle(wrap).paddingBottom), fabTop: fr ? fr.top : null };
})()"""


class ScrollEmptySpace(S10Case):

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

    def check_bottom(self, w, name, th, tab=None):
        b = self.fresh(width=w, theme=th)
        if tab:
            b.click('.lane-tab[data-status="%s"]' % tab)
            b.settle(0.4)
        self.layout(name)
        m = self.bottom()
        self.assertLessEqual(m["sh"], max(m["ch"], m["last"] + m["pad"]) + 1,
                             "page scrolls %d px past its content: %r" % (m["sh"] - m["last"], m))
        if m["sh"] > m["ch"]:  # it scrolls: the bottom is just under the content
            gap = m["ch"] - (m["last"] - m["y"])
            self.assertLessEqual(gap, m["pad"] + 1, "empty band of %d px: %r" % (gap, m))
        return m

    def test_desktop_scroll_ends_under_the_content(self):
        for w, name in [(1440, "lanes"), (1440, "list"), (1440, "swimlanes"), (1024, "lanes")]:
            for th in ("light", "dark"):
                with self.subTest(width=w, layout=name, theme=th):
                    m = self.check_bottom(w, name, th)
                    if m["sh"] > m["ch"] and m["lastCard"] is not None:
                        # just under the last card (+ the lane's own padding)
                        self.assertLessEqual(m["ch"] - m["lastCard"], m["pad"] + 40, m)

    # qa-bug-phone-board-empty-band: fixed in b218fdb (qa-fixes-s10-b,
    # merged 384e0a8); a normal test since Sprint 11 QA.
    def test_phone_default_lane_ends_under_last_card(self):
        # The board as it opens on a phone (the In progress tab) and the
        # list layout: the bottom is the last card, and the floating button
        # leaves it uncovered.
        for name in ("lanes", "list"):
            for th in ("light", "dark"):
                with self.subTest(layout=name, theme=th):
                    m = self.check_bottom(390, name, th)
                    if m["sh"] > m["ch"]:
                        self.assertLessEqual(m["ch"] - m["lastCard"], m["pad"] + 40,
                                             "empty band under the last card: %r" % m)
                    if m["fabTop"] is not None:
                        self.assertLessEqual(m["lastCard"], m["fabTop"] + 1,
                                             "the phone button covers the last card: %r" % m)

    # qa-bug-phone-board-empty-band: fixed in b218fdb (qa-fixes-s10-b,
    # merged 384e0a8); a normal test since Sprint 11 QA.
    def test_phone_short_lane_ends_under_last_card(self):
        # Another (shorter) lane tab: before the fix the page kept the
        # tallest lane's height, so it scrolled into an empty band under
        # the last card. With the fix the short lane fits the window and
        # the page doesn't scroll at all, so (PM note on the bug, Sprint 11)
        # the band is measured only when it scrolls, as in check_bottom;
        # either way the page is no taller than the window or the content.
        for th in ("light", "dark"):
            with self.subTest(theme=th):
                b = self.fresh(width=390, theme=th)
                counts = b.js("Array.from(document.querySelectorAll('.lane-tab')).map(t=>[t.dataset.status,"
                              "document.querySelectorAll('#board .lane[data-status=\"'+t.dataset.status+'\"] .card').length])")
                short = min(counts, key=lambda c: c[1] if c[1] else 99)[0]
                b.click('.lane-tab[data-status="%s"]' % short)
                b.settle(0.4)
                m = self.bottom()
                self.assertLessEqual(m["sh"], max(m["ch"], m["last"] + m["pad"]) + 1,
                                     "page scrolls past its content on %s: %r" % (short, m))
                if m["sh"] > m["ch"]:  # it scrolls: the bottom is the last card
                    self.assertLessEqual(m["ch"] - m["lastCard"], m["pad"] + 40,
                                         "empty band of %d px under the last card of %s: %r"
                                         % (m["ch"] - m["lastCard"] - m["pad"], short, m))
                b.shot("phone-short-lane-%s-390-%s" % (short, th))

    # qa-bug-phone-swimlanes-empty-cells: fixed in d365980 (qa-fixes-s10-b,
    # merged 384e0a8); a normal test since Sprint 11 QA.
    def test_phone_swimlanes_no_empty_cells(self):
        b = self.fresh(width=390)
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.3)
        self.layout("swimlanes")
        cells = b.js("Array.from(document.querySelectorAll('#board .lane')).filter(l=>{var r=l.getBoundingClientRect();"
                     "return __qa.shown(l) && r.left>=-1 && r.right<=innerWidth+1 && !l.querySelector('.card')})"
                     ".map(l=>Math.round(l.getBoundingClientRect().height))")
        self.assertTrue(all(h < 120 for h in cells), "empty lane cells of %r px on the phone" % cells)


# ====================================================================== header-icons

class HeaderIcons(S10Case):

    def test_distinct_icons_tooltips_one_row_targets(self):
        for w in (390, 1024, 1440):
            for th in ("light", "dark"):
                with self.subTest(width=w, theme=th):
                    b = self.fresh(width=w, theme=th)
                    if w == 390:
                        b.click("#filters-toggle")
                        b.settle(0.3)
                    ids = ["inbox-open", "triage-open"] + (["requests-toggle"] if w > 640 else [])
                    info = b.js("%s.map(function(i){var n=document.getElementById(i);var s=n&&n.querySelector('svg');"
                                "var r=n.getBoundingClientRect();return {id:i, svg:s?s.innerHTML:null, title:n.title,"
                                "name:n.getAttribute('aria-label')||n.textContent.trim(), w:r.width, h:r.height,"
                                "shown:__qa.shown(n)}})" % json.dumps(ids))
                    self.assertTrue(all(x["svg"] for x in info), info)
                    self.assertEqual(len({x["svg"] for x in info}), len(info), "icons not distinct")
                    self.assertTrue(all(x["title"] for x in info), "a tooltip is missing: %r" % info)
                    self.assertEqual(len({x["title"] for x in info}), len(info), "tooltips not distinct")
                    need = 44 if w == 390 else 24
                    for x in info:
                        self.assertTrue(x["shown"], x)
                        self.assertGreaterEqual(min(x["w"], x["h"]), need, x)
                    if w >= 1024:
                        self.assertEqual(b.js("__qa.rows('header.top .bar')")["rows"], 1)
                    self.assertEqual(b.js("__qa.contrast('header.top')"), [])
                    self.assertNoOverflow("header")


# ====================================================================== board-leftovers-3

class Leftovers3(S10Case):

    def setUp(self):
        reset_sprint3(self.b)

    def test_bulk_confirm_and_undo_toast_do_not_overlap(self):
        for w in (1440, 1024, 390):
            with self.subTest(width=w):
                reset_sprint3(self.b)
                b = self.fresh(width=w, height=1600 if w > 640 else None)
                if w == 390:
                    b.click('.lane-tab[data-status="backlog"]')
                    b.settle(0.3)
                # an undo toast first (a quick edit)
                b.focus_card("newsletter-signup")
                b.key("p")
                b.wait("!document.getElementById('quick-menu').hidden")
                b.key(b.task("newsletter-signup")["priority"] == "P0" and "3" or "1")
                b.wait("!document.getElementById('undo-toast').hidden")
                # 10+ cards selected and moved: the bar asks first
                ids = b.js("Array.from(document.querySelectorAll('#board .card')).map(c=>c.dataset.id)")
                for i in ids[:13]:
                    b.js("(function(){var n=document.querySelector('.card[data-id=\"%s\"] .card-title');"
                         "n.focus({preventScroll:true});})()" % i)
                    b.key("x")
                b.wait("!document.getElementById('bulk-bar').hidden")
                b.focus_card(ids[0].split("--", 1)[1])
                b.key("s")
                b.wait("!document.getElementById('bulk-menu').hidden || !document.getElementById('quick-menu').hidden")
                b.key("5")  # Done: 13 cards move (10 or more ask first)
                b.wait("document.querySelector('.bulk-confirm') && !document.querySelector('.bulk-confirm').hidden")
                boxes = b.js("['.bulk-confirm-text','.bulk-confirm button','.bulk-ok','#undo-toast']"
                             ".map(function(s){return Array.from(document.querySelectorAll(s)).filter(__qa.shown)"
                             ".map(function(n){var r=n.getBoundingClientRect();return [s,r.left,r.top,r.right,r.bottom]})})"
                             ".reduce(function(a,b){return a.concat(b)},[])")
                toast = [x for x in boxes if x[0] == "#undo-toast"]
                bar = [x for x in boxes if x[0] != "#undo-toast"]
                for t in toast:
                    for x in bar:
                        ov = min(t[3], x[3]) - max(t[1], x[1]), min(t[4], x[4]) - max(t[2], x[2])
                        self.assertFalse(ov[0] > 1 and ov[1] > 1, "toast overlaps %s: %r %r" % (x[0], t, x))
                b.shot("bulk-confirm-toast-%d" % w)
                b.key("Escape")
                b.key("Escape")

    def test_multi_card_drag_with_a_real_pointer(self):
        b = self.fresh(height=1500)
        b.set_order("manual")
        two = ["checkout-coupon-field", "stock-alerts"]
        for s in two:
            b.focus_card(s)
            b.key("x")
        b.wait("!document.getElementById('bulk-bar').hidden")
        dst = b.lane_ids("in_progress")
        b.drag(b.handle_sel(two[0]), lambda: b.card_point(dst[0], "top"))
        for s in two:
            self.assertEqual(self.until(lambda: b.task(s)["status"], "in_progress"), "in_progress", s)
        got = b.lane_ids("in_progress")
        self.assertEqual(got[:2], two, got)  # together, in their order, at the drop
        self.no_page_errors()

    def test_display_js_under_380_lines(self):
        n = len((ROOT / "pmtool" / "static" / "display.js").read_text().splitlines())
        self.assertLess(n, 380)

    def test_back_forward_reapplies_saved_view(self):
        b = self.fresh()
        self.blur()
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        b.js("Array.from(document.querySelectorAll('#views-pop .views-item'))"
             ".find(n=>/Running now/.test(n.textContent)).click();true")
        b.settle(0.6)
        running = b.js("Array.from(document.querySelectorAll('.card')).map(n=>n.dataset.id)")
        self.assertEqual(running, [b.tid("payment-retry")])
        self.assertIn("view=", b.js("location.search"))
        # A view pick replaces the history entry (no entry per pick); the
        # entry is re-applied when coming back to it: go to Squads, then
        # All tasks there... back to the board entry.
        b.click("#nav-squads")
        b.wait("location.pathname.indexOf('/squads') === 0")
        b.settle(0.5)
        b.js("history.back();true")
        b.wait("location.pathname === '/' || location.pathname === ''")
        b.settle(1.0)
        self.assertEqual(b.js("Array.from(document.querySelectorAll('.card')).map(n=>n.dataset.id)"), running)
        # and a board entry without the view comes back as All tasks
        b.open("/", clear=True)
        b.click("#nav-squads")
        b.wait("location.pathname.indexOf('/squads') === 0")
        b.js("history.back();true")
        b.settle(1.0)
        self.assertGreater(b.js("document.querySelectorAll('.card').length"), 1)

    def test_g_then_t_goes_to_triage_from_a_card(self):
        b = self.fresh()
        b.focus_card("payment-retry")
        b.key("g")
        b.key("t")
        b.wait("location.pathname.indexOf('/triage') === 0")

    def test_comment_chip_has_a_display_toggle(self):
        b = self.fresh()
        sel = b.card_sel("invoice-pdf", part=".comment-chip")
        b.wait("!!document.querySelector(%s)" % json.dumps(sel))
        self.blur()
        b.key("V", "shift")
        b.wait("!document.getElementById('display-pop').hidden")
        ok = b.js("(function(){var l=Array.from(document.querySelectorAll('#display-pop label'))"
                  ".find(n=>/^\\s*Comments\\s*$/.test(n.textContent));if(!l)return false;"
                  "var i=l.querySelector('input')||document.getElementById(l.htmlFor);i.click();return true})()")
        self.assertTrue(ok, "no Comments card field in Display options")
        b.settle(0.4)
        self.assertFalse(b.visible(sel))
        b.key("Escape")

    def test_u_opens_parent_from_a_sub_task(self):
        b = self.fresh()
        b.focus_card("checkout-summary")
        b.key("u")
        b.wait("document.getElementById('detail').open")
        self.assertIn("Redesign the checkout", b.text("#detail"))
        b.key("Escape")


if __name__ == "__main__":
    unittest.main()
