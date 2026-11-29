"""QA of Sprint 13 on the board (qa-s13-board): the regressions most likely
from board-fixes-s12 (merged 3040580).

- PhoneAfterEveryPage: the phone board (390 px) after every page (Inbox,
  Insights, Settings and its sections, Squads, a squad's board, Triage, the
  example plugin's /hello), opened by its URL and by its link, then Board,
  then Back and Forward: the lane tabs (#lane-bar) show and work, the board
  shows one lane and scrolls to the tapped one, nothing of the page is left;
  the same pages then Board on a 768 px touch tablet.
- GroupedPickers: the three Sprint pickers (header, task sheet, New task)
  with 6 milestones and 40 sprints (closed and open, some in no milestone,
  long names, an empty milestone, a closed one): headings in `pm sprint
  list`'s order, the active sprint, typing to filter, the keyboard, "Show
  closed", scrolling in the list, 390/1024/1440 x light/dark, the AX tree.
- DuplicateCounts: what the sprint strip, its milestone line, the burn-up
  and Insights show with duplicates done, reopened and of an open task,
  against `pm sprint show`, `pm stats`, `pm milestone show`.
- PhoneHeaderFits: the phone header in projects other than demo.
- Leftovers: leftovers-board-leftovers-6 item (1) (the Triage icon and its
  badge at 390) and reopened-milestone-row-jumps, by their own steps.

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB and
PM_HOME (scripts/qa/s13_board_lib.py: Sprint 12's pages seed plus the
``fleet`` and ``dups`` projects). The request assistant is
tests/fake_assistant.py; no model is called. Skips without Chrome. Never
touches the real DB or the live board on port 8765.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p test_board_s13.py

Screenshots go to <tmp>/pm-qa-s13-board/tests (kept after the run).
Tests marked expectedFailure are open bugs; each names its slug (none left
since qa-s14-tidy: board-fixes-s13 fixed the three filed here).
Report: docs/qa/sprint-13/board.md.
"""

import json
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as s12  # noqa: E402
import s13_board_lib as lib  # noqa: E402

bs = qa.bs
H = None
P = qa.PROJECT
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s13-board" / "tests"


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = lib.harness(SHOTS)
    H.__enter__()
    H.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=s12.WRITES_JS)


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


def page_errors(allow=()):
    return [e for e in H.errors() if "favicon" not in e[1] and not any(re.search(a, e[1]) for a in allow)]


class Base(unittest.TestCase):

    def setUp(self):
        H.close_dialogs()
        H.view("1440", "light")
        H.errors()

    def tearDown(self):
        H.close_dialogs()

    def assertNoErrors(self, allow=()):
        self.assertEqual(page_errors(allow), [], "page errors")


# ====================================================================== phone board after every page

# Each page: its path, how to reach it by its link on a 390 px phone (a
# selector; "filters:" first opens the Filters disclosure; "keys:" types a
# shortcut) and the <html> class it sets.
PAGES = (
    ("/inbox", "keys:g i", "view-inbox"),
    ("/insights", "filters:#insights-open", "view-insights"),
    ("/settings", "filters:#settings-open", "view-settings"),
    ("/settings/milestones", None, "view-settings"),
    ("/settings/models", None, "view-settings"),
    ("/settings/plugins", None, "view-settings"),
    ("/settings/board", None, "view-settings"),
    ("/squads", "#nav-squads", "view-squads"),
    ("/squad/web", None, ""),
    ("/triage", "#triage-open", "view-triage"),
    # On a phone the plugin's link is a row of the Filters disclosure, not
    # the header's a.plugin-nav (board-fixes-s13, css/640-plugin-nav-phone.css;
    # updated by qa-s14-tidy).
    ("/hello", "filters:a.plugin-nav-row", "view-plugin"),
)


def wait_path(path, timeout=10):
    H.wait("location.pathname === %s" % json.dumps(path), timeout=timeout, what="path " + path)
    time.sleep(1.0)  # the render, the phone's afterRender (renderOrder 980)


def follow_link(how):
    if how.startswith("keys:"):
        H.js("document.activeElement && document.activeElement.blur()")
        for k in how[5:].split():
            H.key(k)
        return
    if how.startswith("filters:"):
        how = how[8:]
        if H.attr("#filters-toggle", "aria-expanded") != "true":
            H.click("#filters-toggle")
            time.sleep(0.3)
    H.click(how)


class PhoneAfterEveryPage(Base):
    """qa-bug-phone-lane-tabs-missing-after-page re-test, wider: every page,
    by URL and by link, then Board, Back and Forward."""

    def reference(self):
        H.goto("/", "390", "light")
        time.sleep(0.8)
        return lib.screen(H)

    def board_problems(self, ref, s, where):
        probs = []
        if s["path"] != "/":
            probs.append("%s: path %s" % (where, s["path"]))
        if not s["bar"] or not s["bar"]["shown"] or s["bar"]["tabs"] != 5:
            probs.append("%s: lane tabs %r" % (where, s["bar"]))
        if s["bar"] and not s["bar"]["current"]:
            probs.append("%s: no lane tab marked current" % where)
        b = s["board"]
        if not b or not b["shown"]:
            probs.append("%s: board not shown" % where)
        elif s["bar"] and s["bar"]["current"] and b["inView"] != [s["bar"]["current"]]:
            probs.append("%s: lanes in view %r, tab says %r (scrollLeft %r)" % (
                where, b["inView"], s["bar"]["current"], b["scrollLeft"]))
        for k in ("header", "wrap", "main"):
            if s[k] != ref[k]:
                probs.append("%s: %s differs from a fresh board: extra %r, missing %r" % (
                    where, k, sorted(set(s[k] or []) - set(ref[k] or [])), sorted(set(ref[k] or []) - set(s[k] or []))))
        if s["cls"].strip():
            probs.append("%s: html class %r left" % (where, s["cls"]))
        if s["overflowX"] > 1:
            probs.append("%s: page scrolls sideways %d px" % (where, s["overflowX"]))
        return probs

    def page_problems(self, s, path, cls, where):
        probs = []
        if s["path"] != path:
            probs.append("%s: path %s, not %s" % (where, s["path"], path))
        if cls and cls not in s["cls"]:
            probs.append("%s: html class %r" % (where, s["cls"]))
        if cls and s["bar"] and s["bar"]["shown"]:
            probs.append("%s: lane tabs on the page" % where)
        return probs

    def tab_works(self, where):
        """Tap Review then Backlog: the board scrolls to each."""
        probs = []
        for status in ("review", "backlog"):
            s = lib.tap_lane(H, status)
            if s["bar"]["current"] != status or s["board"]["inView"] != [status]:
                probs.append("%s: tapped %s, tab %r, in view %r" % (where, status, s["bar"]["current"],
                                                                      s["board"]["inView"]))
        return probs

    def test_by_url_then_board_back_and_forward(self):
        ref = self.reference()
        self.assertTrue(ref["bar"]["shown"], ref)
        bad = []
        for path, _, cls in PAGES:
            H.goto(path, "390", "light")
            time.sleep(0.5)
            H.click("#nav-board")
            wait_path("/")
            s = lib.screen(H)
            bad += self.board_problems(ref, s, path + " -> Board")
            if s["bar"] and s["bar"]["shown"]:
                bad += self.tab_works(path + " -> Board")
            H.js("history.back()")
            wait_path(path)
            bad += self.page_problems(lib.screen(H), path, cls, path + " -> Board -> Back")
            H.js("history.forward()")
            wait_path("/")
            bad += self.board_problems(ref, lib.screen(H), path + " -> Board -> Back -> Forward")
        H.goto("/", "390", "light")
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_by_link_then_board_back_and_forward(self):
        ref = self.reference()
        bad = []
        for path, how, cls in PAGES:
            if not how:
                continue
            H.goto("/", "390", "light")
            time.sleep(0.5)
            follow_link(how)
            try:
                wait_path(path)
            except qa.QAError:
                bad.append("%s: the link (%s) did not open it (at %s)" % (path, how, H.js("location.pathname")))
                continue
            bad += self.page_problems(lib.screen(H), path, cls, "link " + path)
            if H.attr("#filters-toggle", "aria-expanded") == "true":
                H.click("#filters-toggle")
            H.click("#nav-board")
            wait_path("/")
            s = lib.screen(H)
            bad += self.board_problems(ref, s, "link %s -> Board" % path)
            if s["bar"] and s["bar"]["shown"]:
                bad += self.tab_works("link %s -> Board" % path)
            H.js("history.back()")
            wait_path(path)
            bad += self.page_problems(lib.screen(H), path, cls, "link %s -> Board -> Back" % path)
            H.js("history.back()")
            wait_path("/")
            bad += self.board_problems(ref, lib.screen(H), "link %s -> Board -> Back -> Back" % path)
            H.js("history.forward()")
            wait_path(path)
            H.js("history.forward()")
            wait_path("/")
            bad += self.board_problems(ref, lib.screen(H), "link %s -> ... -> Forward x2" % path)
            if path == "/hello":
                H.js("window.scrollTo(0, 0)")
                s12.shot_clip(H, "s13-phone-board-after-hello-390-light")
        H.goto("/", "390", "light")
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_dark_and_after_two_pages(self):
        # Dark theme, and two pages in a row before Board (Insights then
        # Settings by URL, Triage by its link).
        H.goto("/", "390", "dark")
        ref = lib.screen(H)
        H.goto("/insights", "390", "dark")
        H.goto("/settings/milestones", "390", "dark")
        H.click("#triage-open")
        wait_path("/triage")
        H.click("#nav-board")
        wait_path("/")
        bad = self.board_problems(ref, lib.screen(H), "insights, settings, triage -> Board (dark)")
        bad += self.tab_works("dark")
        H.js("window.scrollTo(0, 0)")
        s12.shot_clip(H, "s13-phone-board-after-pages-390-dark")
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_tablet_768_after_every_page(self):
        H.view_size(768, 1024, "light", True)
        H.goto("/")
        time.sleep(0.6)
        ref = lib.screen(H)
        self.assertFalse(ref["bar"]["shown"], "no lane tabs at 768")
        self.assertEqual(ref["board"]["lanes"], 5)
        bad = []
        for path, _, cls in PAGES:
            H.goto(path)
            time.sleep(0.4)
            H.click("#nav-board")
            wait_path("/")
            s = lib.screen(H)
            for k in ("header", "wrap", "main"):
                if s[k] != ref[k]:
                    bad.append("%s -> Board at 768: %s extra %r missing %r" % (
                        path, k, sorted(set(s[k] or []) - set(ref[k] or [])), sorted(set(ref[k] or []) - set(s[k] or []))))
            if s["bar"]["shown"] or not s["board"]["shown"] or s["cls"].strip():
                bad.append("%s -> Board at 768: %r" % (path, {k: s[k] for k in ("bar", "board", "cls")}))
            if s["overflowX"] > 1:
                bad.append("%s -> Board at 768: sideways %d" % (path, s["overflowX"]))
        H.view("1440", "light")
        self.assertEqual(bad, [])
        self.assertNoErrors()


class PhoneHeaderFits(Base):
    """The phone header in projects other than the seed's demo."""

    # Found by this QA: at 390 px, in a project with no new Triage items
    # (no Triage icon), the header shows the example plugin's "Hello" link
    # and the full "Needs you" word together: the row is 415 px wide, the
    # Activity button is cut at the edge, the live dot is off screen and the
    # page (and every dialog: New task, the task sheet) is 25 px wider than
    # the screen. demo (with Triage items) is fine: Hello is hidden
    # (plugin-nav-nofit). qa-bug-phone-header-overflows-with-plugin-link;
    # fixed in board-fixes-s13 (merge 7f4ccb3: on a phone the link is a
    # Filters row, never in the header); marker removed by qa-s14-tidy.
    def test_header_fits_at_390(self):
        bad = {}
        for proj in (lib.FLEET, lib.DUPS):
            H.goto("/", "390", "light", project=proj)
            time.sleep(0.6)
            f = H.js("""(() => { const out = [...document.querySelectorAll('header.top .bar > *, header.top .bar > * > *')]
                .filter(n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.right > visualViewport.width + 0.5 && !n.closest('[hidden]'); })
                .map(n => (n.id || n.className) + ' ' + Math.round(n.getBoundingClientRect().right));
              return {past: out, page: document.documentElement.scrollWidth, screen: visualViewport.width,
                      hello: !!document.querySelector('a.plugin-nav:not(.plugin-nav-nofit)')}; })()""")
            if f["page"] > f["screen"] + 1 or f["past"]:
                bad[proj] = f
            if proj == lib.FLEET:
                s12.shot_clip(H, "s13-phone-header-overflow-390-light", "header.top", 0)
        H.goto("/", "1440", "light")
        self.assertEqual(bad, {})


class Leftovers(Base):
    """leftovers-board-leftovers-6 item (1) and reopened-milestone-row-jumps
    (board-fixes-s12: 5ae8d91, ea8e149), by their own steps."""

    def test_triage_icon_clear_of_its_badge_at_390(self):
        from pmtool import db, triage as tri
        bad = {}
        for n in (7, 99, 120):
            proj = "tri%d" % n
            c = H.conn()
            try:
                if db.get_project(c, proj) is None:
                    db.upsert_project(c, proj, goal="")
                    db.add_task(c, proj, "t1", "A task")
                    for i in range(n):
                        tri.add_item(c, proj, "Finding %d" % i, "Seen %d" % i, source="worker")
                    c.commit()
            finally:
                c.close()
            for theme in qa.THEMES:
                H.goto("/", "390", theme, project=proj)
                time.sleep(0.5)
                f = H.js("""(() => { const b = document.getElementById('triage-open'), i = b.querySelector('svg'), c = b.querySelector('.count');
                  const r = x => { const q = x.getBoundingClientRect(); return [q.left, q.top, q.right, q.bottom]; };
                  const ri = r(i), rc = r(c), rb = r(b);
                  const ox = Math.max(0, Math.min(ri[2], rc[2]) - Math.max(ri[0], rc[0])), oy = Math.max(0, Math.min(ri[3], rc[3]) - Math.max(ri[1], rc[1]));
                  const pts = [[ri[0] + 1, ri[1] + 1], [ri[2] - 1, ri[1] + 1], [(ri[0] + ri[2]) / 2, (ri[1] + ri[3]) / 2], [ri[2] - 1, ri[3] - 1]];
                  const covered = pts.filter(p => { const e = document.elementFromPoint(p[0], p[1]); return e && c.contains(e); }).length;
                  return {count: c.textContent, overlap: Math.round(ox * oy), covered: covered, button: [Math.round(rb[2] - rb[0]), Math.round(rb[3] - rb[1])],
                          page: document.documentElement.scrollWidth, screen: visualViewport.width}; })()""")
                probs = []
                # The boxes may touch (120: about 10 px² of the svg's empty
                # corner); no point of the icon under the badge.
                if f["overlap"] > 16 or f["covered"]:
                    probs.append("badge over the icon %r" % f)
                if f["button"][0] < 44 or f["button"][1] < 44:
                    probs.append("button %r under 44 px" % f["button"])
                if probs:
                    bad["%d %s" % (n, theme)] = probs
                if (n, theme) == (99, "light"):
                    s12.shot_clip(H, "s13-triage-badge-99-390-light", "#triage-open", 12)
        H.goto("/", "1440", "light")
        self.assertEqual(bad, {})

    def test_reopened_milestone_row_moves_at_once(self):
        st, m = H.api("POST", "/api/milestones/" + P, {"name": "QA s13 jumper"})
        self.assertEqual(st, 201)
        H.goto("/settings/milestones", "1440", "light")
        H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 5", what="rows")
        names = lambda: [r["name"] for r in s12.ms_rows(H)]  # noqa: E731
        final_open = names()
        H.click(s12.mark(H, s12.ms_button("QA s13 jumper", "close")))
        H.wait("(() => { const r = [...document.querySelectorAll('#settings-milestones .ms-row')].find(l => "
               "l.querySelector('.ms-row-name').textContent === 'QA s13 jumper'); return !!(r && r.querySelector('.ms-badge')); })()",
               what="closed")
        time.sleep(1.5)
        closed_order = names()
        # Reopen: sample the order every 50 ms for 2 s.
        H.js(s12.ms_button("QA s13 jumper", "reopen") + ".click()")
        seen = []
        for _ in range(40):
            seen.append(tuple(names()))
            time.sleep(0.05)
        cli = [x["name"] for x in qa.run_pm(H, P, "milestone", "list").get("milestones", [])]
        distinct = []
        for s in seen:
            if not distinct or distinct[-1] != s:
                distinct.append(s)
        print("closed:", closed_order, "after reopen:", distinct, file=sys.stderr)
        self.assertNotEqual(closed_order.index("QA s13 jumper"), final_open.index("QA s13 jumper"), "the close moved it")
        self.assertEqual([list(d) for d in distinct if list(d) != closed_order], [cli], "one move, to pm's order")
        self.assertEqual(list(distinct[-1]), cli)
        self.assertLessEqual(len(distinct), 2, distinct)
        qa.run_pm(H, P, "milestone", "close", "QA s13 jumper")
        self.assertNoErrors()


# ====================================================================== grouped Sprint pickers

FLEET = lib.FLEET


def cli_sprints(project=FLEET):
    return qa.run_pm(H, project, "sprint", "list")


class GroupedPickers(Base):
    """The Sprint pickers grouped under milestone headings (the PM's
    decision on qa-bug-sprint-picker-not-grouped-by-milestone) with 6
    milestones and 40 sprints."""

    def tearDown(self):
        H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.show-closed", "value": False})
        super().tearDown()

    def board(self, width="1440", theme="light"):
        H.goto("/", width, theme, project=FLEET)
        time.sleep(0.4)

    def open_header(self):
        if H.width == "390" and H.attr("#filters-toggle", "aria-expanded") != "true":
            H.click("#filters-toggle")
            time.sleep(0.3)
        return lib.open_combo(H, "sprint-combo")

    def check_groups(self, st, cli, where):
        """Headings and membership as `pm sprint list`; pinned rows outside
        the groups; one status marker, no second line."""
        probs = []
        rows = lib.flat(st)
        listed = [r["label"] for g, r in rows if g is not None]
        order, head = lib.expected_groups(cli, listed)
        groups = [n["group"] for n in st["tree"] if not n.get("pinned")]
        if groups != order:
            probs.append("%s: headings %r, pm sprint list order %r" % (where, groups, order))
        for g, r in rows:
            if g is None:
                if r["label"] not in ("All sprints", "No sprint"):
                    probs.append("%s: %r outside every group" % (where, r["label"]))
                continue
            if head.get(r["label"]) != g:
                probs.append("%s: %r under %r, pm says %r" % (where, r["label"], g, head.get(r["label"])))
            if r["detail"] or "Milestone" in r["text"]:
                probs.append("%s: a second line under %r: %r" % (where, r["label"], r["text"]))
            if r["status"] not in ("Active", "Planned", "Closed"):
                probs.append("%s: %r status %r" % (where, r["label"], r["status"]))
        for n in st["tree"]:
            if not n.get("pinned"):
                want = "No milestone" if n["group"] == "No milestone" else "Milestone " + n["group"]
                if n["aria"] != want:
                    probs.append("%s: group %r named %r" % (where, n["group"], n["aria"]))
        return probs

    def test_header_picker_groups_as_pm_sprint_list(self):
        cli = cli_sprints()
        self.board()
        st = self.open_header()
        s12.shot_clip(H, "s13-picker-fleet-1440-light", ".combo-pop:popover-open", 4)
        bad = self.check_groups(st, cli, "header")
        rows = lib.flat(st)
        self.assertEqual(rows[0][1]["label"], "All sprints")
        self.assertEqual(rows[-1][1]["label"], "No sprint")
        # Open sprints only (closed hidden): 28 of 40.
        open_names = [s["name"] for s in cli["sprints"] if s["status"] != "closed"]
        self.assertEqual(sorted(r["label"] for g, r in rows if g), sorted(open_names))
        self.assertNotIn("Empty milestone", [n.get("group") for n in st["tree"]])
        # The active sprint: picked, highlighted on open, in view.
        cur = [r for g, r in rows if r["label"] == "Alpha 4"][0]
        self.assertEqual((cur["status"], cur["selected"], st["active"]), ("Active", True, cur["id"]))
        H.key("Escape")
        # Show closed: the closed sprints join their milestone, the closed
        # milestone's heading says (closed).
        H.click("#closed-toggle")
        time.sleep(0.6)
        st2 = self.open_header()
        bad += self.check_groups(st2, cli, "header, Show closed")
        self.assertEqual(sorted(r["label"] for g, r in lib.flat(st2) if g), sorted(s["name"] for s in cli["sprints"]))
        self.assertIn("Shipped (closed)", [n.get("group") for n in st2["tree"]])
        s12.shot_clip(H, "s13-picker-fleet-closed-1440-light", ".combo-pop:popover-open", 4)
        H.key("Escape")
        H.click("#closed-toggle")
        time.sleep(0.4)
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_in_group_order(self):
        # In a group the rows keep the select's order (active, planned, then
        # closed; sprint-picker.js's header comment): with Show closed on,
        # Alpha's closed sprints come after its planned ones, unlike pm
        # sprint list (by position). Recorded, not a bug: the documented
        # design; the group order is pm's.
        cli = cli_sprints()
        H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.show-closed", "value": True})
        self.board()
        st = self.open_header()
        H.key("Escape")
        alpha = [r["label"] for n in st["tree"] if n.get("group") == "Alpha launch" for r in n["rows"]]
        pm_alpha = [s["name"] for s in cli["sprints"] if s["milestone"] == "Alpha launch"]
        print("Alpha in the picker:", alpha, "pm sprint list:", pm_alpha, file=sys.stderr)
        rank = {"active": 0, "planned": 1, "closed": 2}
        st_of = {s["name"]: s["status"] for s in cli["sprints"]}
        self.assertEqual(alpha, sorted(pm_alpha, key=lambda n: rank[st_of[n]]))

    def test_sheet_and_new_task_fields(self):
        cli = cli_sprints()
        bad = []
        self.board()
        lib.open_task(H, FLEET, "f-task-1")
        st = lib.open_combo(H, "detail-sprint-combo")
        bad += self.check_groups(st, cli, "sheet")
        s12.shot_clip(H, "s13-picker-sheet-1440-light", ".combo-pop:popover-open", 4)
        H.key("Escape")
        H.close_dialogs()
        # A task in a closed sprint of the closed milestone: its sprint is
        # listed (disabled) under "Shipped (closed)".
        H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.show-closed", "value": True})
        self.board()
        lib.set_sprint(H, "s:Shipped 4")
        lib.open_task(H, FLEET, lib.closed_task("Shipped 4"))
        st = lib.open_combo(H, "detail-sprint-combo")
        bad += self.check_groups(st, cli, "sheet of a closed sprint's task")
        shipped = [n for n in st["tree"] if n.get("group") == "Shipped (closed)"]
        self.assertEqual([[(r["label"], r["disabled"]) for r in n["rows"]] for n in shipped], [[("Shipped 4", True)]])
        H.key("Escape")
        H.close_dialogs()
        self.board()
        H.js("document.querySelector('.lane-add').click()")
        H.wait("document.getElementById('create').open", what="New task")
        st = lib.open_combo(H, "create-sprint-combo")
        bad += self.check_groups(st, cli, "New task")
        self.assertNotIn("Shipped (closed)", [n.get("group") for n in st["tree"]])
        H.key("Escape")
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def typed(self, text):
        H.js("(() => { const i = document.getElementById('sprint-combo'); i.select(); })()")
        H.type(text)
        time.sleep(0.4)
        return lib.picker(H, "sprint-combo")

    def test_typing_filters_and_keeps_headings(self):
        self.board()
        self.open_header()
        bad = []
        cases = (
            ("gamma", ["Gamma"], ["Gamma %d" % i for i in range(1, 6)]),
            ("Gamma 3", ["Gamma"], ["Gamma 3"]),
            ("loose 9", ["No milestone"], [lib.LONG_SPRINTS[2]]),
            ("rather long name", [lib.LONG_MS], ["Beta 1", "Beta 2", lib.LONG_SPRINTS[0], "Beta 4", "Beta 5",
                                                  lib.LONG_SPRINTS[1]]),
            ("alpha 4", ["Alpha launch"], ["Alpha 4"]),
            ("4", ["Alpha launch", lib.LONG_MS, "Gamma", "Delta", "No milestone"],
             ["Alpha 4", "Beta 4", "Gamma 4", "Delta 4", "Loose 4"]),
            ("empty milestone", [], []),
            ("zzz", [], []),
        )
        for text, groups, labels in cases:
            st = self.typed(text)
            got_groups = [n["group"] for n in st["tree"] if not n.get("pinned")]
            got = [r["label"] for g, r in lib.flat(st) if g]
            pinned = [r["label"] for g, r in lib.flat(st) if g is None]
            if got_groups != groups or got != labels:
                bad.append("%r: headings %r rows %r" % (text, got_groups, got))
            if pinned != ["All sprints", "No sprint"]:
                bad.append("%r: pinned %r" % (text, pinned))
            if not labels and st["empty"] != "No sprint matches":
                bad.append("%r: empty text %r" % (text, st["empty"]))
            if labels:
                first = [r for g, r in lib.flat(st) if g][0]
                if st["active"] != first["id"]:
                    bad.append("%r: highlight %r, first match %r" % (text, st["active"], first["id"]))
            if text == "4":
                s12.shot_clip(H, "s13-picker-typed-4-1440-light", ".combo-pop:popover-open", 4)
        # Enter picks the highlighted match.
        self.typed("Gamma 3")
        s12.press_enter(H)
        time.sleep(0.5)
        self.assertEqual(H.js("document.getElementById('sprint').value"), "s:Gamma 3")
        self.assertIn("Gamma 3", H.text("#sprint-name") or "")
        lib.set_sprint(H, "s:Alpha 4")
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_keyboard_skips_headings(self):
        self.board()
        st = self.open_header()
        rows = lib.flat(st)
        ids = [r["id"] for g, r in rows]
        lib.press(H, "Home")
        seen = [lib.picker(H, "sprint-combo")["active"]]
        for _ in range(len(ids) - 1):
            H.key("ArrowDown")
            seen.append(lib.picker(H, "sprint-combo")["active"])
        self.assertEqual(seen, ids, "ArrowDown walks every row in order, never a heading")
        H.key("ArrowDown")  # clamped at the end
        self.assertEqual(lib.picker(H, "sprint-combo")["active"], ids[-1])
        for _ in range(3):
            H.key("ArrowUp")
        want = ids[-4]
        self.assertEqual(lib.picker(H, "sprint-combo")["active"], want)
        s12.press_enter(H)
        time.sleep(0.5)
        label = [r["label"] for g, r in rows if r["id"] == want][0]
        self.assertEqual(H.js("document.getElementById('sprint').value"), "s:" + label)
        # Escape: typed text goes, the value stays, the list closes.
        st = self.open_header()
        H.type("gam")
        H.key("Escape")
        self.assertFalse(lib.picker(H, "sprint-combo")["open"])
        self.assertEqual(H.js("document.getElementById('sprint').value"), "s:" + label)
        self.assertTrue(H.js("document.getElementById('sprint-combo').value").startswith(label))
        lib.set_sprint(H, "s:Alpha 4")
        self.assertNoErrors()

    # Found by this QA: the list can't be scrolled. Any scroll inside it
    # (the highlight's scrollIntoView, the mouse wheel) fires combobox.js's
    # window scroll listener (capture) -> place(), which sets max-height to
    # none to measure, so scrollTop clamps to 0. With 40 sprints only the
    # first ~9 rows can be seen; Arrow keys move the highlight out of sight;
    # lower sprints can only be found by typing.
    # qa-bug-sprint-picker-list-wont-scroll (pre-existing since the
    # combobox, 2597623; grouping makes the list longer). Fixed in
    # board-fixes-s13 (merge 7f4ccb3, combo-scroll.js); marker removed by
    # qa-s14-tidy.
    def test_list_scrolls_to_the_highlighted_row_and_by_wheel(self):
        self.board()
        self.open_header()
        pop = "document.querySelector('.combo-pop:popover-open')"
        lib.press(H, "Home")
        out_of_view = []
        for _ in range(14):
            H.key("ArrowDown")
            a = lib.picker(H, "sprint-combo")["active"]
            r = H.js("(() => { const o = document.getElementById(%s), p = o.closest('.combo-pop');"
                     " const a = o.getBoundingClientRect(), b = p.getBoundingClientRect();"
                     " return [a.top >= b.top - 1 && a.bottom <= b.bottom + 1, Math.round(a.top), Math.round(b.bottom), p.scrollTop]; })()"
                     % json.dumps(a))
            if not r[0]:
                out_of_view.append((a, r[1:]))
        s12.shot_clip(H, "s13-picker-highlight-out-of-view-1440-light", ".combo-pop:popover-open", 4)
        H.js("%s.scrollTop = 0" % pop)
        xy = H.js("(() => { const r = %s.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()" % pop)
        H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=xy[0], y=xy[1])
        H.cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=xy[0], y=xy[1], deltaX=0, deltaY=300)
        time.sleep(0.5)
        wheel = H.js("%s.scrollTop" % pop)
        H.key("Escape")
        print("out of view:", out_of_view[:3], "scrollTop after the wheel:", wheel, file=sys.stderr)
        self.assertEqual((out_of_view, wheel > 0), ([], True))

    def test_every_width_and_theme(self):
        bad = {}
        for width in ("390", "1024", "1440"):
            for theme in qa.THEMES:
                key = "%s %s" % (width, theme)
                probs = []
                self.board(width, theme)
                for where in ("header", "sheet", "create"):
                    H.close_dialogs()
                    if where == "header":
                        combo = "sprint-combo"
                        st = self.open_header()
                    elif where == "sheet":
                        lib.open_task(H, FLEET, "f-task-1")
                        combo = "detail-sprint-combo"
                        st = lib.open_combo(H, combo, tap=width != "390")
                    else:
                        if width == "390" and H.attr("#filters-toggle", "aria-expanded") == "true":
                            H.click("#filters-toggle")
                        # The Backlog lane's + (on a phone the floating
                        # button is Ask the PM).
                        H.js("document.querySelector('.lane-add').click()")
                        H.wait("document.getElementById('create').open", what="New task")
                        combo = "create-sprint-combo"
                        st = lib.open_combo(H, combo, tap=width != "390")
                    pop = st["pop"]
                    if pop[0] < -1 or pop[2] > st["vw"] + 1 or pop[1] < -1 or pop[3] > st["vh"] + 1:
                        probs.append("%s: list outside the window %r" % (where, pop))
                    if st["hscroll"] > 1:
                        probs.append("%s: list scrolls sideways %d px" % (where, st["hscroll"]))
                    over = H.js("[...document.querySelectorAll('.combo-pop:popover-open .combo-opt, .combo-pop:popover-open .combo-head')]"
                                ".filter(n => n.getBoundingClientRect().right > n.closest('.combo-pop').getBoundingClientRect().right + 1)"
                                ".map(n => n.textContent.slice(0, 30))")
                    if over:
                        probs.append("%s: rows past the list's edge %r" % (where, over[:3]))
                    c = lib.contrast_all(H, [".combo-pop:popover-open"])
                    probs += ["%s: contrast %s" % (where, f) for f in c["fails"]]
                    if (where == "header" and (width, theme) in (("390", "dark"), ("1024", "light"))) or \
                            (where == "sheet" and (width, theme) == ("390", "light")):
                        s12.shot_clip(H, "s13-picker-%s-%s-%s" % (where, width, theme), ".combo-pop:popover-open", 4)
                    H.key("Escape")
                errs = page_errors()
                if probs or errs:
                    bad[key] = probs + errs
        self.assertEqual(bad, {})

    def test_ax_tree_groups_named(self):
        self.board()
        self.open_header()
        ax = lib.ax_listbox(H, "sprint-combo-list")
        H.key("Escape")
        self.assertIsNotNone(ax, "no listbox in the AX tree")
        groups = [(d, n) for d, role, n in ax if role == "group"]
        opts = [(d, n) for d, role, n in ax if role == "option"]
        unnamed = [(d, role) for d, role, n in ax if not n]
        print("AX groups:", groups, file=sys.stderr)
        self.assertEqual(unnamed, [], "unnamed AX nodes in the list")
        # The last group's name is checked in test_no_milestone_group_name
        # (its case).
        self.assertEqual([n for _, n in groups][:4], ["Milestone Alpha launch", "Milestone " + lib.LONG_MS,
                                                      "Milestone Gamma", "Milestone Delta"])
        self.assertEqual([n for _, n in groups][4].lower(), "no milestone")
        self.assertEqual(len(opts), 2 + 28)
        self.assertTrue(all(d == 0 for d, _ in groups), groups)
        self.assertEqual([n for d, n in opts if d == 0], ["All sprints", "No sprint"])
        # The picked row's name carries its check mark (CSS) and status.
        self.assertIn("Alpha 4 ✓ Active", [n for _, n in opts])
        # The headings themselves are not separate nodes (aria-hidden): the
        # group carries the name.
        self.assertNotIn("Alpha launch", [n for _, role, n in ax if role not in ("group",)])

    # Found by this QA: the "No milestone" group is named by its heading
    # (aria-labelledby; the milestone groups get aria-label "Milestone X"),
    # and the heading is uppercased by CSS (text-transform), so Chrome's
    # accessible name is "NO MILESTONE", unlike every other group's. The
    # same for the status groups (ACTIVE, PLANNED, CLOSED) of a project with
    # no milestones. qa-bug-no-milestone-group-name-uppercase; fixed in
    # board-fixes-s13 (merge 7f4ccb3); marker removed by qa-s14-tidy.
    def test_no_milestone_group_name(self):
        self.board()
        self.open_header()
        ax = lib.ax_listbox(H, "sprint-combo-list")
        H.key("Escape")
        names = [n for _, role, n in ax if role == "group"]
        self.assertEqual(names[-1], "No milestone", names)


# ====================================================================== duplicates in the counts

DUPS = lib.DUPS


class DuplicateCounts(Base):
    """The page's numbers with duplicates done, reopened and of an open task
    (One rule for duplicates, 68a56f5), against the CLI."""

    def strip(self):
        m = re.search(r"(\d+)/(\d+) done", H.text("#sprint-strip") or "")
        return (int(m.group(1)), int(m.group(2))) if m else None

    def test_active_sprint_strip_burnup_and_milestone_line(self):
        show = qa.run_pm(H, DUPS, "sprint", "show", "D3")
        burn = qa.run_pm(H, DUPS, "stats", "--burnup", "--sprint", "D3")["totals"]
        ms = qa.run_pm(H, DUPS, "milestone", "show", "Dup milestone")
        want = (show["counts"]["done"], sum(show["counts"].values()))
        self.assertEqual(want, (burn["completed"], burn["scope"]))
        self.assertEqual(show["duplicates"], 2)
        for width, theme in (("1440", "light"), ("1024", "dark"), ("390", "light")):
            with self.subTest(width=width, theme=theme):
                H.goto("/", width, theme, project=DUPS)
                time.sleep(0.6)
                self.assertEqual(self.strip(), want, H.text("#sprint-strip"))
                if width == "390" and not H.visible("#sprint-milestone"):
                    H.click("#sprint-toggle")
                    time.sleep(0.4)
                # From 641 px the counts are written in the band's segments
                # and the legend is hidden (design-board-pipeline).
                legend = H.js("document.getElementById('sprint-legend').innerText") if width == "390" else \
                    H.js("[...document.querySelectorAll('#sprint-bar .seg')].map(s => s.textContent).join(', ')")
                for st, n in show["counts"].items():
                    if n:
                        word = st.replace("_", " ")
                        self.assertRegex(legend, r"\b%d\s*%s" % (n, word), legend)
                line = H.text("#sprint-milestone") or ""
                self.assertIn("%d of %d tasks done" % (ms["tasks"]["done"], ms["tasks"]["total"]), line)
                if width != "390":
                    H.wait("!document.getElementById('burnup').hidden", what="burn-up")
                    b = re.search(r"(\d+) of (\d+) done", H.text("#burnup-summary"))
                    self.assertEqual((int(b.group(1)), int(b.group(2))), want)
                if (width, theme) == ("1440", "light"):
                    s12.shot_clip(H, "s13-dups-strip-1440-light", "#sprint-strip", 0)
        self.assertNoErrors()

    def test_closed_sprints_strip_and_burnup(self):
        H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.show-closed", "value": True})
        try:
            bad = []
            for sp in ("D1", "D2"):
                show = qa.run_pm(H, DUPS, "sprint", "show", sp)
                burn = qa.run_pm(H, DUPS, "stats", "--burnup", "--sprint", sp)["totals"]
                carried = len((show.get("retro") or {}).get("carried") or [])
                H.goto("/", "1440", "light", project=DUPS)
                lib.set_sprint(H, "s:" + sp)
                H.wait("/%s/.test(document.getElementById('sprint-name').textContent)" % sp, what=sp)
                time.sleep(0.6)
                got = self.strip()
                b = re.search(r"(\d+) of (\d+) done", H.text("#burnup-summary") or "")
                burn_page = (int(b.group(1)), int(b.group(2))) if b else None
                # The strip of a closed sprint counts its carried tasks
                # (carried-over-reopened-duplicates) unless they became done
                # duplicates later (D1's a4: carried, then a done duplicate
                # in D2): it must agree with the burn-up and pm's, and its
                # done with pm sprint show.
                facts = {"strip": got, "burn-up on the page": burn_page, "pm burn-up": (burn["completed"], burn["scope"]),
                         "pm sprint show done, total, carried": (show["counts"]["done"], sum(show["counts"].values()),
                                                                 carried)}
                print(sp, facts, file=sys.stderr)
                if got is None or got != burn_page or got != (burn["completed"], burn["scope"]) or \
                        got[0] != show["counts"]["done"]:
                    bad.append((sp, facts))
            self.assertEqual(bad, [])
        finally:
            H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.show-closed", "value": False})
        self.assertNoErrors()

    def test_insights_match_pm_stats(self):
        stats = qa.run_pm(H, DUPS, "stats", "--sprint", "all")
        closed = [s for s in stats["sprints"] if s["status"] == "closed"]
        done, total, dups = (sum(s["done"] for s in closed), sum(s["total"] for s in closed),
                             sum(s["duplicates"] for s in closed))
        st, api = H.api("GET", "/api/insights?project=%s&range=all" % DUPS)
        self.assertEqual((api["totals"]["done"], api["totals"]["tasks"], api["totals"]["duplicates"]), (done, total, dups))
        for width, theme in (("1440", "light"), ("390", "dark")):
            with self.subTest(width=width, theme=theme):
                H.goto("/insights", width, theme, project=DUPS)
                H.wait("!!document.querySelector('.ins-kpi')", what="KPIs")
                time.sleep(0.4)
                kpi = H.js("Array.from(document.querySelectorAll('.ins-kpi')).map(k=>k.innerText.split('\\n'))")
                self.assertEqual(kpi[0][:2], ["Done", str(done)])
                want = "of %d %s, %d %s left out" % (total, "task" if total == 1 else "tasks",
                                                     dups, "duplicate" if dups == 1 else "duplicates")
                self.assertEqual(kpi[0][2], want)
                if (width, theme) == ("1440", "light"):
                    s12.shot_clip(H, "s13-dups-insights-kpi-1440-light", ".ins-kpi", 8)
        self.assertNoErrors()


if __name__ == "__main__":
    unittest.main()
