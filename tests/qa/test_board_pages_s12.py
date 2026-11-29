"""QA of Sprint 12's board pages (qa-s12-board-pages): milestones (the strip,
the Sprint pickers, Settings > Milestones with Move up/down and sprints),
sprint updates on the strip, board-leftovers-6's plugin pages, the re-test of
qa-bug-models-remove-confirm-order, every Settings button row, every Settings
write with the page's write token (and after a server restart), the
accessibility pass and a page x width x theme sweep.

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB and
PM_HOME (the pages harness, scripts/qa/board_pages_qa.py, with
``s12_pages_lib.seed_s12``). The request assistant is tests/fake_assistant.py;
no model is called. Skips when Chrome is missing. Never touches the real DB
or the live board on port 8765; ``pm`` subprocesses get the temp PM_DB.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_board_pages_s12.py'

Screenshots go to <tmp>/pm-qa-s12-pages/tests (kept after the run).
Tests marked expectedFailure are open bugs; each names its slug. The six
filed here were fixed in board-fixes-s12 (merged 3040580); qa-s13-board
removed their ``known_bug`` markers (each test's comment names its fix
commit) and rewrote the picker test for the PM's decision (grouped under
milestone headings, no second "Milestone:" line). ``known_bug`` stays for
the next bug. Report: docs/qa/sprint-12/board-pages.md; re-test:
docs/qa/sprint-13/board.md.
"""

import contextlib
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
import s12_pages_lib as lib  # noqa: E402

bs = qa.bs
H = None
P = qa.PROJECT
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s12-pages" / "tests"
WIDTHS = [w for w, *_ in qa.WIDTHS]


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = lib.harness(SHOTS)
    H.__enter__()
    H.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=lib.WRITES_JS)


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


BUG = "[bug] "


def known_bug(slug):
    """expectedFailure for a filed bug, kept honest: only an assertion whose
    message holds BUG counts as the expected failure. Anything else (a
    timeout or an error before the bug's own check) is printed and the test
    returns, so unittest reports an unexpected success and the module fails
    instead of hiding it."""
    import functools
    import traceback

    def deco(fn):
        @functools.wraps(fn)
        def run(self):
            try:
                fn(self)
            except AssertionError as e:
                if BUG.strip() in str(e):
                    print("known bug %s: %s" % (slug, str(e)[:300]), file=sys.stderr)
                    raise
                print("NOT the bug %s, the test broke first:" % slug, file=sys.stderr)
                traceback.print_exc()
            except Exception:
                print("NOT the bug %s, the test broke first:" % slug, file=sys.stderr)
                traceback.print_exc()
        return unittest.expectedFailure(run)
    return deco


def wait_until(fn, timeout=10.0, what="condition"):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(0.2)
    raise AssertionError("timed out waiting for %s (last %r)" % (what, last))


def page_errors(h=None, allow=()):
    out = []
    for e in (h or H).errors():
        if "favicon" in e[1] or any(re.search(a, e[1]) for a in allow):
            continue
        out.append(e)
    return out


def setv(sel, value):
    H.focus(sel)
    H.js("(() => { const e = document.querySelector(%s); e.select && e.select(); })()" % json.dumps(sel))
    H.key("Backspace")
    H.type(value)


def cli_milestones():
    out = qa.run_pm(H, P, "milestone", "list")
    return out.get("milestones", out) if isinstance(out, dict) else out


def api_milestones():
    st, body = H.api("GET", "/api/milestones/" + P)
    assert st == 200, (st, body)
    return body["milestones"]


def names():
    return [r["name"] for r in lib.ms_rows(H)]


def focus_desc():
    return H.js("(() => { const a = document.activeElement; const li = a && a.closest('.ms-row');"
                " return (a.dataset.action || a.id || a.textContent.trim()) + (li ? ' @ ' +"
                " li.querySelector('.ms-row-name').textContent : ''); })()")


# The words the page shows for a milestone's progress, from the CLI's JSON
# (milestones.js progressParts / percent).
def words(m):
    sc, t = m["sprint_counts"], m["tasks"]
    pl = lambda n, one, many: "%d %s" % (n, one if n == 1 else many)  # noqa: E731
    text = "%d of %s closed, %d of %s done" % (sc["closed"], pl(sc["total"], "sprint", "sprints"),
                                               t["done"], pl(t["total"], "task", "tasks"))
    pct = "%d%%" % round(100.0 * t["done"] / t["total"] + 1e-9) if t["total"] else "no tasks"
    return text, pct


class Base(unittest.TestCase):
    path = "/"

    def setUp(self):
        H.close_dialogs()
        H.goto(self.path, "1440", "light")
        H.errors()
        lib.clear_writes(H)

    def tearDown(self):
        H.close_dialogs()

    def assertNoErrors(self, allow=()):
        self.assertEqual(page_errors(allow=allow), [], "page errors")

    def assertWritesOk(self, ws, allowed=()):
        """No 403 and no failed write; ``allowed``: (method, url regex,
        status) a flow expects (a validation 400, the close's 409)."""
        bad = []
        for w in ws:
            if w["s"] and 200 <= w["s"] < 300:
                continue
            if any(w["m"] == m and re.search(u, w["u"]) and w["s"] == s for m, u, s in allowed):
                continue
            bad.append(w)
        self.assertEqual(bad, [], "writes refused or failed")
        self.assertFalse([w for w in ws if w["s"] == 403], "a 403")


# ====================================================================== sprint-milestones: Settings > Milestones

class MilestonesSettings(Base):
    """Settings > Milestones: rows and progress as `pm milestone list`, add,
    edit, close (asks with open sprints), reopen, Move up/down
    (board-leftovers-6), a sprint put in and taken out."""
    path = "/settings/milestones"

    def setUp(self):
        super().setUp()
        H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 4", what="rows")

    def test_rows_match_the_cli(self):
        rows = {r["name"]: r for r in lib.ms_rows(H)}
        cli = cli_milestones()
        api = api_milestones()
        self.assertEqual([m["name"] for m in cli], [m["name"] for m in api])
        self.assertEqual(names(), [m["name"] for m in cli], "list order = pm milestone list")
        for m in cli:
            with self.subTest(milestone=m["name"]):
                r = rows[m["name"]]
                text, pct = words(m)
                self.assertEqual(r["progress"], text)
                self.assertEqual(r["pct"], pct)
                a = [x for x in api if x["name"] == m["name"]][0]
                self.assertEqual((a["tasks"], a["sprint_counts"]), (m["tasks"], m["sprint_counts"]))
                self.assertEqual(r["sprints"], ["%s (%s)" % (s["name"], s["status"]) for s in m["sprints"]])
                self.assertEqual(r["badge"], "Closed" if m["status"] == "closed" else "")
                self.assertEqual(r["overdue"], bool(m["overdue"]))
                if m["overdue"]:
                    self.assertTrue(r["target"].startswith("Overdue: target was "), r["target"])
                    self.assertIn("days ago", r["target"])
        H.js("window.scrollTo(0, 0)")
        H.shot("s12-milestones-1440-light")
        self.assertNoErrors()

    def test_add_edit_close_reopen(self):
        # Add, and the empty-name error.
        setv("#ms-add-name", "QA flow milestone")
        H.click(".ms-add button.primary")
        wait_until(lambda: "QA flow milestone" in names(), what="added")
        self.assertEqual(H.js("document.activeElement.id"), "ms-add-name")
        H.click(".ms-add button.primary")
        wait_until(lambda: H.text("#ms-add-name-err"), what="name error")
        self.assertEqual(H.text("#ms-add-name-err"), "Name the milestone first.")
        self.assertEqual(H.attr("#ms-add-name", "aria-invalid"), "true")
        # Edit: Cancel, Save; Escape gives focus back to Edit; Save renames.
        H.click(lib.mark(H, lib.ms_button("QA flow milestone", "edit")))
        H.wait("!!document.querySelector('form.ms-edit')", what="editor")
        self.assertEqual(H.js("[...document.querySelectorAll('form.ms-edit .ms-actions button')].map(b => b.textContent)"),
                         ["Cancel", "Save"])
        H.type(" typed")
        H.key("Escape")
        H.wait("!document.querySelector('form.ms-edit')", what="editor closed")
        self.assertEqual(focus_desc(), "edit @ QA flow milestone")
        H.click(lib.mark(H, lib.ms_button("QA flow milestone", "edit")))
        H.wait("!!document.querySelector('form.ms-edit')", what="editor")
        H.js("document.querySelector('form.ms-edit input').select()")
        H.type("QA flow renamed")
        H.click("form.ms-edit button.primary")
        wait_until(lambda: "QA flow renamed" in names(), what="renamed")
        # Close with an open sprint asks: Cancel, Close anyway (focus on it);
        # Escape cancels with focus back on Close.
        H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close")))
        H.wait("!!document.querySelector('.ms-confirm')", what="close confirm")
        self.assertIn("still has 1 open sprint: Board polish. Close the milestone anyway?", H.text(".ms-confirm"))
        self.assertEqual(H.js("[...document.querySelectorAll('.ms-confirm button')].map(b => b.textContent)"),
                         ["Cancel", "Close anyway"])
        self.assertEqual(H.js("document.activeElement.textContent"), "Close anyway")
        H.key("Escape")
        H.wait("!document.querySelector('.ms-confirm')", what="confirm gone")
        self.assertEqual(focus_desc(), "close @ " + qa.MILESTONE)
        H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close")))
        H.wait("!!document.querySelector('.ms-confirm')", what="close confirm")
        H.click('.ms-confirm [data-action="force"]')
        wait_until(lambda: [r for r in lib.ms_rows(H) if r["name"] == qa.MILESTONE and r["badge"] == "Closed"],
                   what="closed")
        self.assertEqual(focus_desc(), "reopen @ " + qa.MILESTONE)
        H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "reopen")))
        wait_until(lambda: [r for r in lib.ms_rows(H) if r["name"] == qa.MILESTONE and not r["badge"]],
                   what="reopened")
        self.assertEqual(focus_desc(), "close @ " + qa.MILESTONE)
        # No open sprint: Close doesn't ask.
        H.click(lib.mark(H, lib.ms_button("QA flow renamed", "close")))
        wait_until(lambda: [r for r in lib.ms_rows(H) if r["name"] == "QA flow renamed" and r["badge"] == "Closed"],
                   what="closed without asking")
        self.assertFalse(H.exists(".ms-confirm"))
        self.assertWritesOk(lib.writes(H), allowed=(("POST", r"/api/milestones/demo$", 400),
                                                     ("POST", r"/api/milestones/demo/\d+/close$", 409)))
        time.sleep(1.5)  # the reload after the events
        cli = {m["name"]: m for m in cli_milestones()}
        self.assertEqual(cli["QA flow renamed"]["status"], "closed")
        self.assertEqual(cli[qa.MILESTONE]["status"], "open")
        self.assertEqual(names(), list(cli), "list order = pm milestone list after the changes")
        self.assertNoErrors(allow=(r"409 \(Conflict\) .*/close", r"400 \(Bad Request\) .*/api/milestones/demo$"))

    def test_move_up_and_down_with_the_keyboard(self):
        for n in ("QA move A", "QA move B"):
            st, _ = H.api("POST", "/api/milestones/" + P, {"name": n})
            self.assertEqual(st, 201)
        H.goto(self.path, "1440", "light")
        wait_until(lambda: "QA move B" in names(), what="rows")
        before = names()
        H.js(lib.ms_button("QA move B", "up") + ".focus()")
        lib.press_enter(H)
        wait_until(lambda: names().index("QA move B") == before.index("QA move B") - 1, what="moved up")
        time.sleep(0.3)
        self.assertEqual(focus_desc(), "up @ QA move B")
        open_n = len([m for m in cli_milestones() if m["status"] == "open"])
        self.assertEqual(H.text("#announcer"), "Moved milestone QA move B to place %d of %d"
                         % (names().index("QA move B") + 1, open_n))
        # Down twice: the second time it is last of the open ones, so focus
        # lands on its Move up (Move down is gone).
        H.js(lib.ms_button("QA move B", "down") + ".focus()")
        lib.press_enter(H)
        wait_until(lambda: names().index("QA move B") == before.index("QA move B"), what="moved down")
        time.sleep(0.3)
        self.assertEqual(focus_desc(), "up @ QA move B")
        self.assertEqual(names(), [m["name"] for m in cli_milestones()], "order = pm milestone list")
        self.assertEqual([r["buttons"] for r in lib.ms_rows(H) if r["name"] == "QA move B"][0],
                         ["Edit", "Close", "Move up"])
        self.assertWritesOk(lib.writes(H))
        self.assertEqual(len([w for w in lib.writes(H) if w["u"].endswith("/move")]), 2)
        self.assertNoErrors()

    def test_put_a_sprint_in_and_take_it_out(self):
        st, m = H.api("POST", "/api/milestones/" + P, {"name": "QA sprint holder"})
        self.assertEqual(st, 201)
        H.goto(self.path, "1440", "light")
        wait_until(lambda: "QA sprint holder" in names(), what="row")
        sel = "#ms-%s-add-sprint" % m["id"]
        opts = H.js("[...document.querySelector(%s).options].map(o => o.textContent)" % json.dumps(sel))
        self.assertIn("Platform 2 (planned), now in Q1 platform", opts)
        H.js("document.querySelector(%s).value = 'Platform 2'" % json.dumps(sel))
        H.click(lib.mark(H, "document.querySelector(%s).form.querySelector('button')" % json.dumps(sel)))
        wait_until(lambda: [r for r in lib.ms_rows(H) if r["name"] == "QA sprint holder"
                            and r["sprints"] == ["Platform 2 (planned)"]], what="sprint in")
        self.assertEqual(H.text("#announcer"), "Put Platform 2 in QA sprint holder")
        cli = {x["name"]: x for x in cli_milestones()}
        self.assertEqual([s["name"] for s in cli["QA sprint holder"]["sprints"]], ["Platform 2"])
        self.assertNotIn("Platform 2", [s["name"] for s in cli["Q1 platform"]["sprints"]])
        H.click(lib.mark(H, "document.querySelector('[data-action=\"remove-sprint:Platform 2\"]')"))
        wait_until(lambda: [r for r in lib.ms_rows(H) if r["name"] == "QA sprint holder" and not r["sprints"]],
                   what="sprint out")
        # Put it back where the seed had it.
        st, _ = H.api("POST", "/api/sprint-milestone/" + P, {"sprint": "Platform 2", "milestone": "Q1 platform"})
        self.assertEqual(st, 200)
        self.assertWritesOk(lib.writes(H))
        self.assertNoErrors()

    def test_every_width_and_theme(self):
        bad = {}
        for width in WIDTHS:
            for theme in qa.THEMES:
                key = "%s %s" % (width, theme)
                H.close_dialogs()
                H.goto(self.path, width, theme)
                H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 4", what="rows")
                H.errors()
                probs = qa.layout_problems(H.layout(), width)
                H.shot("s12-milestones-%s-%s" % (width, theme))
                # The editor and the close confirm.
                H.click(lib.mark(H, lib.ms_button("Spare milestone", "edit")))
                H.wait("!!document.querySelector('form.ms-edit')", what="editor")
                probs += ["editor: " + p for p in qa.layout_problems(H.layout(), width)]
                ed = H.js("[...document.querySelectorAll('form.ms-edit .ms-actions button')]"
                          ".sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left).map(b => b.textContent)")
                if ed != ["Cancel", "Save"]:
                    probs.append("editor buttons %r" % ed)
                H.key("Escape")
                H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close")))
                H.wait("!!document.querySelector('.ms-confirm')", what="confirm")
                H.js("document.querySelector('.ms-confirm').scrollIntoView({block: 'center'})")
                time.sleep(0.2)
                probs += ["confirm: " + p for p in qa.layout_problems(H.layout(), width)]
                c = H.js("[...document.querySelectorAll('.ms-confirm button')]"
                         ".sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top ||"
                         " a.getBoundingClientRect().left - b.getBoundingClientRect().left).map(b => b.textContent)")
                if c != ["Cancel", "Close anyway"]:
                    probs.append("confirm buttons %r" % c)
                lib.shot_clip(H, "s12-milestone-confirm-%s-%s" % (width, theme), ".ms-confirm", 60)
                H.key("Escape")
                errs = page_errors(allow=(r"409 \(Conflict\)",))
                if probs or errs:
                    bad[key] = probs + errs
        self.assertEqual(bad, {})


# ====================================================================== sprint-milestones: strip and pickers

PICKER_JS = r"""((id) => { const i = document.getElementById(id); const pop = document.getElementById(i.getAttribute('aria-controls'));
  return {groups: [...pop.querySelectorAll('.combo-head')].map(h => h.textContent.trim()),
          opts: [...pop.querySelectorAll('[role=option]')].filter(o => o.getBoundingClientRect().height > 0).map(o => ({
            label: (o.querySelector('.combo-label') || o).textContent.trim(),
            detail: (o.querySelector('.combo-detail') || {}).textContent || '',
            group: (o.closest('.combo-group') && o.closest('.combo-group').querySelector('.combo-head').textContent.trim()) || ''}))}; })"""

# The list as drawn: pinned rows, and each group with its heading, its
# accessible name and its rows (label, the .combo-detail second line if any,
# the status marker, the row's whole text).
TREE_JS = r"""((id) => { const i = document.getElementById(id); const pop = document.getElementById(i.getAttribute('aria-controls'));
  const row = o => ({label: (o.querySelector('.combo-label') || o).textContent.trim(),
    detail: (o.querySelector('.combo-detail') || {}).textContent || '',
    status: (o.querySelector('.combo-status') || {}).textContent || '', text: o.textContent.trim()});
  return [...pop.querySelectorAll('.combo-list > *')].map(n => n.classList.contains('combo-group') ?
    {group: n.querySelector('.combo-head').textContent.trim(),
     aria: n.getAttribute('aria-label') || (document.getElementById(n.getAttribute('aria-labelledby')) || {}).textContent || '',
     rows: [...n.querySelectorAll('[role=option]')].map(row)} : {row: n.textContent.trim()}); })"""

MS_OF = {"Foundations": qa.MILESTONE, "Board polish": qa.MILESTONE, "Later": "Q1 platform",
         "Platform 1": "Q1 platform", "Platform 2": "Q1 platform"}


class MilestonesOnTheBoard(Base):
    """The strip's milestone line and the Sprint pickers (header, detail
    sheet, New task form)."""

    def open_picker(self, combo):
        H.js("document.getElementById(%s).scrollIntoView({block: 'center'})" % json.dumps(combo))
        H.click("#" + combo)
        H.wait("!!document.getElementById(%s).getAttribute('aria-expanded') &&"
               " document.getElementById(%s).getAttribute('aria-expanded') === 'true'" % (json.dumps(combo), json.dumps(combo)),
               what=combo)
        time.sleep(0.3)
        return H.js(PICKER_JS + "(%s)" % json.dumps(combo))

    # Rewritten by qa-s13-board for the PM's decision on
    # qa-bug-sprint-picker-not-grouped-by-milestone (fixed in 39e2cc1,
    # merged 3040580): the three Sprint pickers group the sprints under a
    # heading per milestone, in `pm sprint list`'s milestone order, then "No
    # milestone"; no second "Milestone: X" line under a sprint. Was
    # test_pickers_show_each_sprints_milestone (the second line).
    def test_pickers_group_sprints_under_their_milestone(self):
        # "Later" out of Q1 platform for the test: a sprint in no milestone.
        qa.run_pm(H, P, "sprint", "set", "Later", "--milestone", "-")
        try:
            H.goto("/", "1440", "light")
            seen = {}
            seen["header"] = self.open_picker("sprint-combo")
            seen["header"]["tree"] = H.js(TREE_JS + "('sprint-combo')")
            lib.shot_clip(H, "s12-sprint-picker-1440-light",
                          "#" + H.attr("#sprint-combo", "aria-controls"), 12)
            # Typing a milestone's name finds its sprints, under its heading.
            H.type("Q1 plat")
            time.sleep(0.4)
            found = H.js(PICKER_JS + "('sprint-combo')")
            H.key("Escape")
            H.open_task("qa-comments")
            seen["sheet"] = self.open_picker("detail-sprint-combo")
            seen["sheet"]["tree"] = H.js(TREE_JS + "('detail-sprint-combo')")
            H.key("Escape")
            H.close_dialogs()
            H.js("document.querySelector('.lane-add').click()")
            H.wait("document.getElementById('create').open", what="New task")
            seen["create"] = self.open_picker("create-sprint-combo")
            seen["create"]["tree"] = H.js(TREE_JS + "('create-sprint-combo')")
            H.key("Escape")
            H.close_dialogs()
            cli = qa.run_pm(H, P, "sprint", "list")
        finally:
            qa.run_pm(H, P, "sprint", "set", "Later", "--milestone", "Q1 platform")
        ms_of = {s["name"]: s["milestone"] for s in cli["sprints"]}
        closed_ms = {m["name"] for m in cli["milestones"] if m["status"] == "closed"}
        heading = {m: m + (" (closed)" if m in closed_ms else "") for m in ms_of.values() if m}
        order = [heading[m["name"]] for m in cli["milestones"] if m["name"] in heading] + ["No milestone"]
        self.assertIsNone(ms_of["Later"])
        for where, p in seen.items():
            with self.subTest(picker=where):
                tree = p["tree"]
                groups = [n["group"] for n in tree if "group" in n]
                self.assertEqual(len(groups), len(set(groups)), "a heading twice: %r" % groups)
                self.assertEqual(groups, [g for g in order if g in groups], "headings in pm sprint list order")
                self.assertIn("No milestone", groups)
                for n in tree:
                    if "group" not in n:
                        self.assertIn(n["row"], ("All sprints", "No sprint", ""), "a sprint outside a group: %r" % n)
                        continue
                    want_aria = "No milestone" if n["group"] == "No milestone" else "Milestone " + n["group"]
                    self.assertEqual(n["aria"], want_aria)
                    for r in n["rows"]:
                        m = ms_of[r["label"]]
                        self.assertEqual(n["group"], heading[m] if m else "No milestone", r)
                        self.assertEqual(r["detail"], "", "a second line under %s" % r["label"])
                        self.assertNotIn("Milestone", r["text"], r)
                        self.assertIn(r["status"], ("Active", "Planned", "Closed"), r)
                self.assertIn("Board polish", [r["label"] for n in tree for r in n.get("rows", [])])
        self.assertEqual(sorted(o["label"] for o in found["opts"] if o["label"] in MS_OF),
                         ["Platform 1", "Platform 2"], found)
        self.assertEqual(found["groups"], ["Q1 platform"], found)
        self.assertNoErrors()

    # Found by this QA: the pickers grouped by status, not by milestone.
    # qa-bug-sprint-picker-not-grouped-by-milestone; fixed in board-fixes-s12
    # (39e2cc1, merged 3040580), re-tested by qa-s13-board.
    def test_header_picker_groups_by_milestone(self):
        p = self.open_picker("sprint-combo")
        H.key("Escape")
        print("picker groups:", p["groups"], file=sys.stderr)
        groups = {o["label"]: o["group"] for o in p["opts"]}
        self.assertTrue(groups, p)
        wrong = {s: groups[s] for s, ms in MS_OF.items() if s in groups and ms not in groups[s]}
        self.assertEqual(wrong, {}, BUG + "sprints not under their milestone")

    def test_strip_line_every_width_and_theme(self):
        cli = {m["name"]: m for m in cli_milestones()}
        text, pct = words(cli[qa.MILESTONE])
        bad = {}
        for width in WIDTHS:
            for theme in qa.THEMES:
                H.goto("/", width, theme)
                H.errors()
                if width == "390" and not H.visible("#sprint-milestone"):
                    H.click("#sprint-toggle")
                    time.sleep(0.4)
                f = H.js("""(() => { const l = document.getElementById('sprint-milestone'); const a = l.querySelector('a.ms-name');
                  const b = l.querySelector('[role=progressbar]'); const r = l.getBoundingClientRect();
                  return {text: l.innerText.replace(/\\s+/g, ' ').trim(), href: a && a.getAttribute('href'),
                          bar: b && b.getAttribute('aria-valuetext'), right: r.right, w: innerWidth, h: r.height}; })()""")
                want = "Milestone %s, %s, %s" % (qa.MILESTONE, text, pct)  # pass 2: gaps read as ", "
                probs = qa.layout_problems(H.layout(), width)
                if f["text"] != want:
                    probs.append("text %r != %r" % (f["text"], want))
                if f["href"] != "/settings/milestones?project=demo":
                    probs.append("href %r" % f["href"])
                if f["right"] > f["w"] + 1:
                    probs.append("line past the window %r" % f)
                lib.shot_clip(H, "s12-strip-milestone-%s-%s" % (width, theme), "#sprint-strip", 0)
                errs = page_errors()
                if probs or errs:
                    bad["%s %s" % (width, theme)] = probs + errs
        self.assertEqual(bad, {})
        # The name leads to Settings > Milestones.
        H.goto("/", "1440", "light")
        H.click("#sprint-milestone a.ms-name")
        H.wait("location.pathname === '/settings/milestones'", what="settings")
        H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 4", what="rows")

    def test_overdue_milestone_on_the_strip(self):
        H.goto("/", "1440", "light")
        # The hidden Sprint select drives the board (sprint-picker.js).
        H.js("(() => { const s = document.getElementById('sprint'); s.value = 's:Platform 1';"
             " s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        H.wait("(document.getElementById('sprint-milestone').innerText || '').includes('Q1 platform')", what="line")
        line = H.text("#sprint-milestone")
        self.assertIn("Overdue: target was", line)
        self.assertTrue(H.exists("#sprint-milestone .ms-badge.ms-overdue"))
        lib.shot_clip(H, "s12-strip-overdue-1440-light", "#sprint-strip", 0)
        self.assertNoErrors()


# ====================================================================== sprint updates

class SprintUpdates(Base):
    """The strip's update line and its popover: post with a health, history,
    Delete asks (Cancel, Delete), Escape and focus."""

    def open_pop(self):
        if not H.visible("#sprint-update-open"):
            H.click("#sprint-toggle")
            time.sleep(0.4)
        H.click("#sprint-update-open")
        H.wait("!document.getElementById('su-pop').hidden", what="popover")
        time.sleep(0.2)

    def test_post_and_delete(self):
        self.open_pop()
        self.assertEqual(H.js("document.activeElement.id"), "su-text")
        self.assertEqual(H.attr("#sprint-update-open", "aria-expanded"), "true")
        # Empty: an error under the box, focus stays.
        H.click(".su-submit")
        self.assertEqual(H.text("#su-err"), "Write the update first.")
        self.assertEqual(H.attr("#su-text", "aria-invalid"), "true")
        H.click('input[name="su-health"][value="off-track"]')
        H.focus("#su-text")
        H.type("QA: the pages slipped.\nSecond line kept.")
        H.click(".su-submit")
        wait_until(lambda: "QA: the pages slipped." in (H.text("#sprint-update-open") or ""), what="posted")
        line = H.text("#sprint-update-open").replace("\n", " | ")
        self.assertTrue(line.startswith("Off track | QA: the pages slipped. | You, "), line)
        self.assertIn("Sprint update: Off track. QA: the pages slipped.", H.attr("#sprint-update-open", "aria-label"))
        self.assertEqual(H.text("#announcer"), "Update posted: Off track")
        first = H.js("document.querySelector('#su-pop .su-item .su-body').textContent")
        self.assertEqual(first, "QA: the pages slipped.\nSecond line kept.")
        api = H.api("GET", "/api/sprint-updates/" + P)[1]["updates"][0]
        self.assertEqual((api["health"], api["author"], api["body"]), ("off-track", "you", first))
        # Delete asks: Cancel, then Delete; focus on Cancel.
        H.click(lib.mark(H, "document.querySelector('#su-pop .su-del')"))
        H.wait("!!document.querySelector('#su-pop .su-confirm')", what="confirm")
        self.assertEqual(H.js("[...document.querySelectorAll('#su-pop .su-confirm > *')].map(n => n.textContent)"),
                         ["Delete this update?", "Cancel", "Delete"])
        lib.shot_clip(H, "s12-update-delete-confirm-1440-light", "#su-pop", 4)
        H.click("#su-pop .su-del-no")
        time.sleep(0.3)
        self.assertFalse(H.exists("#su-pop .su-confirm"))
        self.assertEqual(H.js("document.activeElement.dataset.act"), "ask")
        H.click(lib.mark(H, "document.querySelector('#su-pop .su-del')"))
        H.wait("!!document.querySelector('#su-pop .su-confirm')", what="confirm")
        H.click("#su-pop .su-del-yes")
        wait_until(lambda: H.text("#announcer") == "Update deleted", what="deleted")
        self.assertEqual(H.js("document.activeElement.id"), "su-hist")
        self.assertNotIn("QA: the pages slipped.", H.text("#sprint-update-open"))
        self.assertNotIn(api["id"], [u["id"] for u in H.api("GET", "/api/sprint-updates/" + P)[1]["updates"]])
        # Escape closes it, focus back on the line, collapsed.
        H.key("Escape")
        time.sleep(0.3)
        self.assertTrue(H.js("document.getElementById('su-pop').hidden"))
        self.assertEqual(H.js("document.activeElement.id"), "sprint-update-open")
        self.assertEqual(H.attr("#sprint-update-open", "aria-expanded"), "false")
        ws = lib.writes(H)
        self.assertEqual([(w["m"], w["s"]) for w in ws], [("POST", 201), ("DELETE", 200)], ws)
        self.assertWritesOk(ws)
        self.assertNoErrors()

    def test_popover_every_width_and_theme(self):
        st, u = H.api("POST", "/api/sprint-updates/%s/%s" % (P, "Board%20polish"),
                      {"health": "at-risk", "body": "QA: one of yours, to delete."})
        self.assertEqual(st, 201)
        bad = {}
        try:
            for width in WIDTHS:
                for theme in qa.THEMES:
                    H.close_dialogs()
                    H.goto("/", width, theme)
                    H.errors()
                    if width == "390":
                        mini = H.js("(() => { const m = document.querySelector('.su-mini'); return m && !m.hidden ?"
                                    " m.getAttribute('aria-label') : null; })()")
                        if mini != "Sprint health: At risk":
                            bad.setdefault("%s %s" % (width, theme), []).append("phone badge %r" % mini)
                    self.open_pop()
                    H.click(lib.mark(H, "document.querySelector('#su-pop .su-del')"))
                    H.wait("!!document.querySelector('#su-pop .su-confirm')", what="confirm")
                    r = H.js("(() => { const r = document.getElementById('su-pop').getBoundingClientRect();"
                             " return [r.left, r.top, r.right, r.bottom, innerWidth, innerHeight]; })()")
                    probs = qa.layout_problems(H.layout(), width)
                    if r[0] < -1 or r[2] > r[4] + 1 or r[1] < -1:
                        probs.append("popover outside the window %r" % r)
                    order = H.js("[...document.querySelectorAll('#su-pop .su-confirm button')]"
                                 ".sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left).map(b => b.textContent)")
                    if order != ["Cancel", "Delete"]:
                        probs.append("confirm order %r" % order)
                    H.shot("s12-update-pop-%s-%s" % (width, theme))
                    errs = page_errors()
                    if probs or errs:
                        bad.setdefault("%s %s" % (width, theme), []).extend(probs + errs)
                    H.key("Escape")
        finally:
            H.api("DELETE", "/api/sprint-updates/%s/%s/%s" % (P, "Board%20polish", u["id"]))
        self.assertEqual(bad, {})

    def test_command_menu_opens_it_on_a_phone(self):
        H.goto("/", "390", "light")
        H.js("import('/core.js').then(m => m.ui && m.ui.openCommandMenu ? m.ui.openCommandMenu() : null)")
        if not H.js("!!document.querySelector('dialog[open]')"):
            H.js("document.activeElement && document.activeElement.blur()")
            H.key("k", "ctrl")
        H.wait("!!document.querySelector('dialog[open] input')", what="command menu")
        H.type("Post a sprint update")
        time.sleep(0.4)
        lib.press_enter(H)
        H.wait("!document.getElementById('su-pop').hidden", what="popover")
        self.assertEqual(H.js("document.activeElement.id"), "su-text")
        r = H.js("(() => { const r = document.getElementById('su-pop').getBoundingClientRect(); return [r.left, r.right, innerWidth]; })()")
        self.assertGreaterEqual(r[0], 0)
        self.assertLessEqual(r[1], r[2] + 1)
        H.key("Escape")
        self.assertNoErrors()

    # Found by this QA: Tab past the popover's last control (Post update)
    # left it, but the popover stayed open over the page while focus walked
    # the header behind it. qa-bug-sprint-update-popover-stays-open-after-ta
    # (the slug as pm cut it); fixed in board-fixes-s12 (50764c8, merged
    # 3040580), re-tested by qa-s13-board.
    def test_tab_out_closes_the_popover(self):
        self.open_pop()
        H.focus(".su-submit")
        for _ in range(3):
            H.key("Tab")
        where = H.js("document.getElementById('su-pop').contains(document.activeElement) ? 'inside' : "
                     "(document.activeElement.id || document.activeElement.tagName)")
        shown = not H.js("document.getElementById('su-pop').hidden")
        lib.shot_clip(H, "s12-update-pop-tab-out-1440-light")
        self.assertFalse(shown and where != "inside", BUG + "popover open, focus on %s" % where)


# ====================================================================== qa-bug-models-remove-confirm-order re-test

class ModelsRemoveConfirm(Base):
    """qa-bug-models-remove-confirm-order (fixed in 7235539, merged
    2e6bb7b): Keep, then Remove, at every width and theme; the question
    names the key only for a model with one."""
    path = "/settings/models"

    def ask(self, name):
        H.wait("!!document.querySelector('[data-k=\"remove:%s\"]')" % name, what="Remove " + name)
        H.click('[data-k="remove:%s"]' % name)
        H.wait("!!document.querySelector('.model-confirm')", what="confirm row")
        time.sleep(0.2)
        return H.js("""(() => { const c = document.querySelector('.model-confirm');
          return {q: c.querySelector('p').textContent,
                  visual: [...c.querySelectorAll('button')].sort((a, b) => { const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
                    return Math.abs(ra.top - rb.top) > 4 ? ra.top - rb.top : ra.left - rb.left; }).map(b => b.textContent.trim()),
                  dom: [...c.querySelectorAll('button')].map(b => b.textContent.trim()),
                  danger: [...c.querySelectorAll('button.danger')].map(b => b.textContent.trim()),
                  focus: document.activeElement.textContent.trim()}; })()""")

    def test_keep_then_remove_every_width_and_theme(self):
        bad = {}
        for width in WIDTHS:
            for theme in qa.THEMES:
                for name, q in (("local-llama", "Remove local-llama?"),
                                ("gpt-qa", "Remove gpt-qa? Its saved key is deleted too.")):
                    key = "%s %s %s" % (width, theme, name)
                    H.goto(self.path, width, theme)
                    H.errors()
                    c = self.ask(name)
                    probs = qa.layout_problems(H.layout(), width)
                    if c["visual"] != ["Keep", "Remove"] or c["dom"] != ["Keep", "Remove"]:
                        probs.append("order %r / %r" % (c["visual"], c["dom"]))
                    if c["danger"] != ["Remove"]:
                        probs.append("danger %r" % c["danger"])
                    if c["q"] != q:
                        probs.append("question %r" % c["q"])
                    if c["focus"] != "Keep":
                        probs.append("focus on %r" % c["focus"])
                    lib.shot_clip(H, "s12-model-remove-%s-%s-%s" % (name, width, theme), ".model-confirm", 40)
                    H.click('[data-k="no:%s"]' % name)
                    time.sleep(0.2)
                    if H.exists(".model-confirm"):
                        probs.append("Keep left the row open")
                    if H.js("document.activeElement.dataset.k") != "remove:" + name:
                        probs.append("focus after Keep %r" % H.js("document.activeElement.dataset.k"))
                    errs = page_errors()
                    if probs or errs:
                        bad[key] = probs + errs
        self.assertEqual(bad, {})
        st, body = H.api("GET", "/api/models")
        self.assertEqual(sorted(m["name"] for m in body["models"] if m["name"] in ("local-llama", "gpt-qa")),
                         ["gpt-qa", "local-llama"], "Keep removed nothing")

    # Found by this QA: Escape on the Remove confirm row did nothing.
    # qa-bug-model-remove-confirm-no-escape; fixed in board-fixes-s12
    # (91ab0ad, merged 3040580: Escape is Keep), re-tested by qa-s13-board,
    # which also checks focus goes back to Remove, as Keep does.
    def test_escape_keeps_the_model(self):
        self.ask("local-llama")
        H.key("Escape")
        time.sleep(0.3)
        lib.shot_clip(H, "s12-model-remove-escape-1440-light", ".model-confirm", 40)
        still = H.exists(".model-confirm")
        if still:
            H.click('[data-k="no:local-llama"]')
        self.assertFalse(still, BUG + "the confirm row is still open after Escape")
        self.assertEqual(H.js("document.activeElement.dataset.k"), "remove:local-llama", "focus after Escape")


# ====================================================================== Settings button order

class SettingsButtonOrder(Base):
    """Every Settings form, dialog and confirm row: Cancel/Close/Keep (and
    Test) first, the primary or confirming button last, in the DOM and on
    screen; plus the sprint updates delete confirm."""

    def test_every_row(self):
        seen = []
        H.goto("/settings/models", "1440", "light")
        H.wait("!!document.getElementById('model-add')", what="Add")
        H.click("#model-add")
        H.wait("!document.querySelector('.model-form').hidden", what="form")
        seen += qa.button_rows(H)
        H.key("Escape")
        H.click('[data-k="edit:gpt-qa"]')
        H.wait("(document.querySelector('.mf-actions .primary') || {}).textContent === 'Save changes'", what="edit")
        seen += qa.button_rows(H)
        H.click(lib.mark(H, "[...document.querySelectorAll('.model-form button')].find(b => b.textContent.trim() === 'Replace'"
                            " && b.getBoundingClientRect().width > 0)"))
        time.sleep(0.3)
        key_row = H.js("""(() => { const i = [...document.querySelectorAll('.mf-keybox input[type=password]')]
            .find(n => n.getBoundingClientRect().width > 0); return i ? [...i.parentElement.querySelectorAll('button')]
            .filter(b => b.getBoundingClientRect().width > 0).map(b => b.textContent.trim()) : null; })()""")
        H.key("Escape")
        H.goto("/settings/models", "1440", "light")
        H.wait("!!document.querySelector('[data-k=\"remove:local-llama\"]')", what="Remove")
        H.click('[data-k="remove:local-llama"]')
        H.wait("!!document.querySelector('.model-confirm')", what="confirm")
        seen += qa.button_rows(H)
        H.click('[data-k="no:local-llama"]')
        H.goto("/settings/milestones", "1440", "light")
        H.wait("!!document.querySelector('.ms-add button.primary')", what="milestones")
        seen += qa.button_rows(H)
        H.click(lib.mark(H, lib.ms_button("Spare milestone", "edit")))
        H.wait("!!document.querySelector('form.ms-edit')", what="editor")
        seen += qa.button_rows(H)
        H.key("Escape")
        H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close")))
        H.wait("!!document.querySelector('.ms-confirm')", what="confirm")
        seen += qa.button_rows(H)
        H.key("Escape")
        for path in ("/settings", "/settings/board", "/settings/server", "/settings/plugins"):
            H.goto(path, "1440", "light")
            seen += qa.button_rows(H)
        rows = sorted({(r["row"], tuple(r["visual"])) for r in seen})
        print("settings button rows:", rows, file=sys.stderr)
        for want in (["Close", "Add model"], ["Test", "Close", "Save changes"], ["Keep", "Remove"],
                     ["Cancel", "Save"], ["Cancel", "Close anyway"], ["Add milestone"]):
            self.assertIn(want, [r["visual"] for r in seen])
        for r in seen:
            with self.subTest(row=r["row"], buttons=r["visual"]):
                self.assertEqual(r["visual"][-1:], r["confirm"][-1:], r)
                self.assertEqual(r["dom"], r["visual"], r)
        self.assertEqual([b for b in key_row if b in ("Cancel", "Save key")], ["Cancel", "Save key"], key_row)
        self.assertNoErrors(allow=(r"409 \(Conflict\)",))


# ====================================================================== writes with the token

class SettingsWritesToken(Base):
    """Every Settings page write goes through with the page's write token:
    no 403 in any flow; after a server restart (a new token) the first write
    is refused once and retried by api.js, nothing typed is lost."""

    def flush(self, tag, log):
        log.extend(dict(w, flow=tag) for w in lib.writes(H))
        lib.clear_writes(H)

    def test_every_settings_write(self):
        log = []
        # Models: add (with a key), edit, replace the key, remove.
        H.goto("/settings/models", "1440", "light")
        H.wait("!!document.getElementById('model-add')", what="Add")
        H.click("#model-add")
        H.wait("!document.querySelector('.model-form').hidden", what="form")
        H.click('input[name="mf-provider"][value="openai"]')
        setv("#mf-name", "qa-token")
        setv("#mf-model_id", "gpt-token-1")
        setv("#mf-key", "sk-qa-token-key-abcdefghijklmnop1234")
        H.click(".mf-actions .primary")
        H.wait("!!document.querySelector('[data-k=\"edit:qa-token\"]')", what="added")
        H.click('[data-k="edit:qa-token"]')
        H.wait("(document.querySelector('.mf-actions .primary') || {}).textContent === 'Save changes'", what="edit")
        setv("#mf-model_id", "gpt-token-2")
        H.click(".mf-actions .primary")
        time.sleep(1.0)
        H.click('[data-k="edit:qa-token"]')
        H.wait("(document.querySelector('.mf-actions .primary') || {}).textContent === 'Save changes'", what="edit")
        H.click(lib.mark(H, "[...document.querySelectorAll('.model-form button')].find(b => b.textContent.trim() === 'Replace'"
                            " && b.getBoundingClientRect().width > 0)"))
        time.sleep(0.3)
        H.focus(lib.mark(H, "[...document.querySelectorAll('.mf-keybox input[type=password]')].find(n => n.getBoundingClientRect().width > 0)"))
        H.type("sk-qa-token-replaced-abcdefghij123456")
        H.click(lib.mark(H, "[...document.querySelectorAll('.mf-keybox button')].find(b => b.textContent.trim() === 'Save key'"
                            " && b.getBoundingClientRect().width > 0)"))
        wait_until(lambda: "ends in 3456" in (H.js("document.querySelector('.mf-keybox').innerText") or ""), what="key saved")
        H.key("Escape")
        time.sleep(0.3)
        H.click('[data-k="remove:qa-token"]')
        H.wait("!!document.querySelector('.model-confirm')", what="confirm")
        H.click('[data-k="yes:qa-token"]')
        wait_until(lambda: not H.exists('[data-k="edit:qa-token"]'), what="removed")
        self.flush("models", log)
        # Milestones: add, edit, move, sprint in and out, close, reopen.
        H.goto("/settings/milestones", "1440", "light")
        H.wait("!!document.querySelector('.ms-add button.primary')", what="milestones")
        setv("#ms-add-name", "QA token milestone")
        H.click(".ms-add button.primary")
        wait_until(lambda: "QA token milestone" in names(), what="added")
        H.click(lib.mark(H, lib.ms_button("QA token milestone", "edit")))
        H.wait("!!document.querySelector('form.ms-edit')", what="editor")
        H.focus("form.ms-edit input[id$='-goal']")
        H.type("A goal")
        H.click("form.ms-edit button.primary")
        H.wait("!document.querySelector('form.ms-edit')", what="saved")
        H.click(lib.mark(H, lib.ms_button("QA token milestone", "up")))
        time.sleep(0.8)
        mid = [m for m in api_milestones() if m["name"] == "QA token milestone"][0]["id"]
        sel = "#ms-%s-add-sprint" % mid
        H.js("document.querySelector(%s).value = 'Platform 2'" % json.dumps(sel))
        H.click(lib.mark(H, "document.querySelector(%s).form.querySelector('button')" % json.dumps(sel)))
        wait_until(lambda: H.exists('[data-action="remove-sprint:Platform 2"]'), what="sprint in")
        H.click(lib.mark(H, "document.querySelector('[data-action=\"remove-sprint:Platform 2\"]')"))
        wait_until(lambda: not H.exists('[data-action="remove-sprint:Platform 2"]'), what="sprint out")
        H.click(lib.mark(H, lib.ms_button("QA token milestone", "close")))
        wait_until(lambda: H.js("!!" + lib.ms_button("QA token milestone", "reopen")), what="closed")
        H.click(lib.mark(H, lib.ms_button("QA token milestone", "reopen")))
        wait_until(lambda: H.js("!!" + lib.ms_button("QA token milestone", "close")), what="reopened")
        self.flush("milestones", log)
        H.api("POST", "/api/sprint-milestone/" + P, {"sprint": "Platform 2", "milestone": "Q1 platform"})
        # Board prefs: every switch twice, density, theme.
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-show-closed')", what="board settings")
        for cb in H.js("[...document.querySelectorAll('#settings-view input[type=checkbox]')]"
                       ".filter(n => n.getBoundingClientRect().width > 0).map(n => n.id)"):
            H.click("#" + cb)
            time.sleep(0.4)
            H.click("#" + cb)
            time.sleep(0.4)
        for text in ("Compact", "Comfortable"):
            H.click(lib.mark(H, "[...document.querySelectorAll('#settings-view button')].find(b => b.textContent.trim() === %s)"
                                % json.dumps(text)))
            time.sleep(0.4)
        for choice in ("dark", "system"):
            H.click(lib.mark(H, "document.querySelector('#settings-view [data-theme-choice=%s]')" % choice))
            time.sleep(0.4)
        time.sleep(0.6)
        self.flush("prefs", log)
        # Plugins: off and on.
        H.goto("/settings/plugins", "1440", "light")
        H.wait("!!document.getElementById('plugin-on-qa-probe')", what="plugin row")
        H.click("#plugin-on-qa-probe")
        H.wait("!document.getElementById('plugin-on-qa-probe').checked", what="off")
        time.sleep(0.4)
        H.click("#plugin-on-qa-probe")
        H.wait("document.getElementById('plugin-on-qa-probe').checked", what="on")
        time.sleep(0.6)
        self.flush("plugins", log)
        # Project settings: the goal (saved on change), a number field.
        H.goto("/settings", "1440", "light")
        H.wait("!!document.getElementById('set-goal')", what="goal")
        goal = H.js("document.getElementById('set-goal').value")
        H.js("(() => { const f = document.getElementById('set-goal'); f.focus(); f.setSelectionRange(f.value.length, f.value.length); })()")
        H.type(" (token)")
        H.js("document.activeElement.blur()")
        time.sleep(1.0)
        setv("#set-archive-after-days", "15")
        H.js("document.activeElement.blur()")
        time.sleep(1.0)
        self.flush("project", log)
        shown = qa.project_show(H, P)
        print("writes:", [(w["flow"], w["m"], w["u"].split("?")[0], w["s"]) for w in log], file=sys.stderr)
        flows = {w["flow"] for w in log}
        self.assertEqual(flows, {"models", "milestones", "prefs", "plugins", "project"}, log)
        self.assertWritesOk(log)
        row = shown.get("project", shown) if isinstance(shown.get("project"), dict) else shown
        self.assertEqual(row["goal"], goal + " (token)")
        self.assertEqual(row.get("archive_after_days"), 15)
        # Undo the project changes.
        H.api("POST", "/api/projects/" + P, {"goal": goal, "archive_after_days": 14})
        self.assertNoErrors()

    def test_after_a_server_restart(self):
        """The page stays open while the server restarts (same build, a new
        token): typed text stays, the next write is refused once (403) and
        retried with the new token."""
        cs = qa.CopyServer(tempfile.mkdtemp(dir=str(H.tmp)), H.db_file)  # its own dir: each copies pmtool
        facts = {}
        try:
            cs.start()
            H.view("1440", "light")
            H.cdp.call("Page.navigate", url=cs.url + "/settings/milestones?project=" + P)
            H.wait_rendered()
            H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 4", what="rows")
            H.js("window.__qaMarker = 1")
            tok = H.js("document.querySelector('meta[name=pm-write-token]').content")
            setv("#ms-add-name", "QA after restart")
            cs.stop()
            time.sleep(0.5)
            cs.start()
            time.sleep(2.5)
            facts["reloaded"] = H.js("window.__qaMarker !== 1")
            facts["typed_kept"] = H.js("document.getElementById('ms-add-name').value")
            lib.clear_writes(H)
            H.click(".ms-add button.primary")
            wait_until(lambda: "QA after restart" in names(), what="added after restart")
            facts["add"] = lib.writes(H)
            facts["new_token"] = H.js("document.querySelector('meta[name=pm-write-token]').content") != tok
            # The editor open across a restart.
            H.click(lib.mark(H, lib.ms_button("QA after restart", "edit")))
            H.wait("!!document.querySelector('form.ms-edit')", what="editor")
            H.js("document.querySelector('form.ms-edit input').select()")
            H.type("QA edited after restart")
            cs.stop()
            time.sleep(0.5)
            cs.start()
            time.sleep(2.5)
            facts["editor_kept"] = H.exists("form.ms-edit")
            lib.clear_writes(H)
            H.click("form.ms-edit button.primary")
            wait_until(lambda: "QA edited after restart" in names(), what="saved after restart")
            facts["edit"] = [w for w in lib.writes(H) if "/api/milestones/" in w["u"]]
            # Models and prefs pages, each after its own restart.
            for path, act in (("/settings/models", "model"), ("/settings/board", "prefs")):
                H.cdp.call("Page.navigate", url=cs.url + path + "?project=" + P)
                H.wait_rendered()
                time.sleep(0.5)
                cs.stop()
                time.sleep(0.5)
                cs.start()
                time.sleep(2.5)
                lib.clear_writes(H)
                if act == "model":
                    H.click("#model-add")
                    H.wait("!document.querySelector('.model-form').hidden", what="form")
                    setv("#mf-name", "qa-restart")
                    setv("#mf-model_id", "llama-restart")
                    H.click(".mf-actions .primary")
                    wait_until(lambda: H.exists('[data-k="edit:qa-restart"]'), what="model added")
                else:
                    H.click("#set-show-closed")
                    time.sleep(1.0)
                    H.click("#set-show-closed")
                    time.sleep(1.0)
                facts[act] = lib.writes(H)
            facts["errors"] = [e for e in H.errors() if "favicon" not in e[1]
                               and "ERR_CONNECTION_REFUSED" not in e[1]
                               and not re.search(r"status of 403 \(Forbidden\) http://127\.0\.0\.1:\d+/api/", e[1])]
        finally:
            cs.stop()
            with contextlib.suppress(Exception):
                H.goto("/", "1440", "light")
        print("restart:", json.dumps(facts, indent=1), file=sys.stderr)
        self.assertFalse(facts["reloaded"], "same build: the page must not reload")
        self.assertEqual(facts["typed_kept"], "QA after restart")
        self.assertTrue(facts["new_token"])
        self.assertTrue(facts["editor_kept"])
        for k in ("add", "edit", "model", "prefs"):
            with self.subTest(flow=k):
                ws = [w for w in facts[k] if "/api/secret-check" not in w["u"]]
                self.assertTrue(ws, k)
                self.assertEqual(ws[0]["s"], 403, ws)
                self.assertTrue(200 <= ws[1]["s"] < 300, ws)
                self.assertEqual(ws[0]["u"], ws[1]["u"])
                self.assertFalse([w for w in ws[1:] if w["s"] == 403], ws)
        self.assertEqual(facts["errors"], [])

    # Found by this QA: with the server down, Add milestone showed the
    # browser's own "Failed to fetch" as the Name field's error and marked
    # Name invalid. qa-bug-settings-write-offline-says-failed-to-fet (the
    # slug as pm cut it); fixed in board-fixes-s12 (66f7907, merged
    # 3040580: one plain sentence), re-tested by qa-s13-board.
    def test_write_while_the_server_is_down(self):
        cs = qa.CopyServer(tempfile.mkdtemp(dir=str(H.tmp)), H.db_file)  # its own dir: each copies pmtool
        try:
            cs.start()
            H.view("1440", "light")
            H.cdp.call("Page.navigate", url=cs.url + "/settings/milestones?project=" + P)
            H.wait_rendered()
            H.wait("!!document.querySelector('.ms-add button.primary')", what="milestones")
            cs.stop()
            time.sleep(0.5)
            setv("#ms-add-name", "QA while down")
            H.click(".ms-add button.primary")
            time.sleep(1.5)
            err = H.text("#ms-add-name-err")
            invalid = H.attr("#ms-add-name", "aria-invalid")
            form_err = H.js("(() => { const p = document.querySelector('.ms-add .ms-form-err');"
                            " return p && !p.hidden ? [p.textContent, p.getAttribute('role')] : null; })()")
            typed = H.js("document.getElementById('ms-add-name').value")
            lib.shot_clip(H, "s12-milestone-add-server-down-1440-light", ".ms-add", 8)
        finally:
            cs.stop()
            H.errors()
            with contextlib.suppress(Exception):
                H.goto("/", "1440", "light")
        print("while down:", err, invalid, form_err, file=sys.stderr)
        self.assertFalse("Failed to fetch" in (err or "") or invalid == "true",
                         BUG + "Name says %r, aria-invalid %r" % (err, invalid))
        # 66f7907: one plain sentence above the buttons, typed text kept.
        self.assertEqual(form_err, ["Couldn't reach the board server. Your change wasn't saved;"
                                    " try again when it's back.", "alert"])
        self.assertEqual(typed, "QA while down")


# ====================================================================== plugin pages (board-leftovers-6)

SHOWN_JS = """((sel) => { const n = document.querySelector(sel); return !!(n && n.offsetParent && n.getBoundingClientRect().height > 0); })"""


class PluginPages(Base):
    """board.page() and board.navLink() with the example plugin hello: /hello
    at every width and theme hides the board's parts (the phone lane tabs
    too, c88e468), its link, the command menu and back to the board."""

    def test_hello_page_every_width_and_theme(self):
        bad = {}
        for width in WIDTHS:
            for theme in qa.THEMES:
                H.goto("/hello", width, theme)
                H.wait("(() => { const s = document.querySelector('.plugin-page[data-plugin=\"hello\"]');"
                       " return s && !s.hidden && !!s.offsetParent; })()", what="hello page")
                time.sleep(0.4)
                probs = qa.layout_problems(H.layout(), width)
                for sel in ("#board", "#filter-row", "#sprint-strip", ".new-task-fab", ".lane-bar", "#needs-panel"):
                    if H.js(SHOWN_JS + "(%s)" % json.dumps(sel)):
                        probs.append(sel + " shown on the plugin page")
                f = H.js("({title: document.title, h: document.querySelector('.plugin-page h2').textContent,"
                         " focus: document.activeElement.id, cls: document.documentElement.classList.contains('view-plugin'),"
                         " body: document.querySelector('.plugin-page-body').innerText,"
                         " cur: [...document.querySelectorAll('a.plugin-nav')].map(a => [a.getAttribute('href'), a.getAttribute('aria-current')])})")
                # Since Sprint 15 the built-in kb plugin adds its own link
                # ("Knowledge", kb.js); only /hello's is the current page
                # (updated by qa-s15-tidy).
                f["cur"] = [c for h, c in f["cur"] if (h or "").split("?")[0] == "/hello"] + \
                    [c for h, c in f["cur"] if (h or "").split("?")[0] != "/hello" and c == "page"]
                if not f["title"].endswith("Hello · SkillPM") or f["h"] != "Hello" or not f["cls"]:
                    probs.append("page %r" % f)
                if f["focus"] != "plugin-page-hello":
                    probs.append("focus on %r" % f["focus"])
                if "greeted" not in f["body"]:
                    probs.append("body %r" % f["body"])
                if f["cur"] != ["page"]:
                    probs.append("link aria-current %r" % f["cur"])
                c = lib.contrast(H, [".plugin-page", "header.top"])
                probs += c["fails"]
                H.shot("s12-hello-%s-%s" % (width, theme))
                errs = page_errors()
                if probs or errs:
                    bad["%s %s" % (width, theme)] = probs + errs
        self.assertEqual(bad, {})
        missing, roles = qa.ax_problems(H)
        self.assertEqual(missing, [])

    def test_link_command_menu_and_back(self):
        H.view_size(1920, 900, "light", False)
        H.goto("/")
        time.sleep(0.4)
        self.assertTrue(H.js(SHOWN_JS + "('a.plugin-nav')"), "the Hello link shows at 1920")
        self.assertEqual(H.attr("a.plugin-nav", "aria-current"), "false")
        H.click("a.plugin-nav")
        H.wait("location.pathname === '/hello'", what="hello")
        H.wait("document.activeElement.id === 'plugin-page-hello'", what="heading focus")
        self.assertEqual(H.attr("a.plugin-nav", "aria-current"), "page")
        H.js("document.getElementById('nav-board').click()")
        H.wait("location.pathname === '/' && !document.documentElement.classList.contains('view-plugin')", what="board")
        self.assertTrue(H.js(SHOWN_JS + "('#board')"))
        # "View links first" (01f258e, static/nav-room.js; docs/design/
        # direction.md): a plugin's link shows on every view from 1024 px,
        # the Board included, the row's other items giving way; it used to
        # be hidden on the crowded 1024-1599 row (updated by qa-s18-tidy).
        # The command menu's Go to Hello still leads there.
        H.goto("/", "1024", "light")
        time.sleep(0.4)
        self.assertTrue(H.js(SHOWN_JS + "('a.plugin-nav')"), "the Hello link shows at 1024")
        self.assertEqual(qa.layout_problems(H.layout(), "1024"), [])
        H.js("document.activeElement && document.activeElement.blur()")
        H.js("document.getElementById('cmdk-open').click()")
        H.wait("!!document.querySelector('dialog[open] input')", what="command menu")
        H.type("go to hello")
        H.wait("[...document.querySelectorAll('dialog[open] [role=option]')].some(o => o.textContent.includes('Go to Hello'))",
               what="Go to Hello")
        lib.press_enter(H)
        H.wait("location.pathname === '/hello'", what="hello via the menu")
        H.goto("/", "1440", "light")
        self.assertNoErrors()

    def test_phone_lane_tabs_hidden(self):
        H.goto("/", "390", "light")
        self.assertTrue(H.js(SHOWN_JS + "('.lane-bar')"), "lane tabs on the phone board")
        H.goto("/hello", "390", "light")
        H.wait("!!document.querySelector('.plugin-page:not([hidden])')", what="page")
        self.assertFalse(H.js(SHOWN_JS + "('.lane-bar')"))
        # Board -> Hello by its link -> Back: the lane tabs are back.
        H.goto("/", "390", "light")
        H.js("document.querySelector('a.plugin-nav').click()")
        H.wait("location.pathname === '/hello'", what="hello")
        H.js("history.back()")
        H.wait("location.pathname === '/'", what="board")
        time.sleep(1.0)
        self.assertTrue(H.js(SHOWN_JS + "('.lane-bar')"))
        self.assertNoErrors()

    # Found by this QA: on a phone, a page opened by its URL (/hello, and
    # the same from /inbox, /insights, /settings; not /squads), then Board in
    # the header: the board showed without its lane tabs until a reload.
    # qa-bug-phone-lane-tabs-missing-after-page; fixed in board-fixes-s12
    # (2157705 and 338fe85, merged 3040580), re-tested by qa-s13-board
    # (every page, by URL and by link, Back and Forward:
    # tests/qa/test_board_s13.py PhoneAfterEveryPage).
    def test_phone_lane_tabs_back_after_a_page_opened_by_url(self):
        bad = {}
        for path in ("/hello", "/inbox", "/insights", "/settings"):
            H.goto(path, "390", "light")
            time.sleep(0.4)
            H.js("document.getElementById('nav-board').click()")
            H.wait("location.pathname === '/'", what="board")
            time.sleep(1.5)
            if not H.js(SHOWN_JS + "('.lane-bar')"):
                bad[path] = H.js("document.getElementById('lane-bar').hidden")
            if path == "/hello":
                H.js("window.scrollTo(0, 0)")
                lib.shot_clip(H, "s12-phone-no-lane-tabs-390-light")
        self.assertEqual(bad, {}, BUG + "no lane tabs after Board")

    # Found by this QA: the skip link "Skip to In progress" (#skip-board,
    # href #board) was the first Tab stop on pages that hide the board.
    # qa-bug-skip-link-on-pages-without-board; fixed in board-fixes-s12
    # (88f45eb, merged 3040580), re-tested by qa-s13-board.
    def test_skip_link_only_where_the_board_is(self):
        bad = {}
        for path in ("/hello", "/insights", "/settings/milestones", "/inbox", "/triage"):
            H.goto(path, "1440", "light")
            f = H.js("""(() => { const s = document.getElementById('skip-board'); if (!s) return null;
              const t = document.querySelector(s.getAttribute('href'));
              return {usable: getComputedStyle(s).display !== 'none' && !s.hidden, target: !!(t && t.offsetParent)}; })()""")
            if f and f["usable"] and not f["target"]:
                bad[path] = f
            if path == "/hello":
                H.focus("#skip-board")
                lib.shot_clip(H, "s12-skip-link-hello-1440-light", "header.top", 40)
        self.assertEqual(bad, {}, BUG + "skip link to a hidden board")


# ====================================================================== accessibility

class AccessibilityS12(Base):

    def walk(self, n):
        return [dict(f, id=H.js("(document.activeElement || {}).id || ''")) for f in qa.tab_walk(H, n)]

    def test_milestones_tab_order(self):
        H.goto("/settings/milestones", "1440", "light")
        H.wait("document.querySelectorAll('#settings-milestones .ms-row').length >= 4", what="rows")
        seq = qa.tab_walk(H, 80)
        cut = next((i for i, f in enumerate(seq) if f["desc"] == "body"), len(seq))
        seq = seq[:cut]
        names_ = [f.get("name") for f in seq]
        print("milestones Tab:", names_, file=sys.stderr)
        self.assertEqual([f["desc"] for f in seq if not f.get("name")], [], "unnamed stop")
        ringed = {f["desc"] for f in seq if f.get("ring")}
        self.assertEqual(sorted({f["desc"] for f in seq} - ringed), [], "no focus ring")
        # In each row: its sprints, Add a sprint, then Edit, Close, Move up,
        # Move down, in the order they show.
        i = names_.index("Add milestone")
        self.assertLess(i, names_.index("Edit"))
        for a, b in (("Edit", "Close"), ("Close", "Move down")):
            self.assertLess(names_.index(a), names_.index(b))
        self.assertIn("Take Board polish out of " + qa.MILESTONE, names_)
        self.assertIn("Add the sprint to Q1 platform", names_)
        # Move buttons are named by their row (aria-describedby the name).
        d = H.js("[...document.querySelectorAll('#settings-milestones [data-action=up], #settings-milestones [data-action=down]')]"
                 ".map(b => document.getElementById(b.getAttribute('aria-describedby')).textContent)")
        self.assertTrue(d and all(d), d)

    def test_ax_names_new_states(self):
        bad = {}
        states = (
            ("milestones", "/settings/milestones", None),
            ("milestone confirm", "/settings/milestones", lambda: (H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close"))),
                                                                   H.wait("!!document.querySelector('.ms-confirm')"))),
            ("model confirm", "/settings/models", lambda: (H.click('[data-k="remove:gpt-qa"]'),
                                                           H.wait("!!document.querySelector('.model-confirm')"))),
            ("sprint updates", "/", lambda: (H.click("#sprint-update-open"),
                                             H.wait("!document.getElementById('su-pop').hidden"))),
            ("hello", "/hello", None),
            ("insights", "/insights", None))
        for name, path, opener in states:
            H.close_dialogs()
            H.goto(path, "1440", "light")
            time.sleep(0.4)
            if opener:
                opener()
                time.sleep(0.3)
            missing, roles = qa.ax_problems(H)
            if missing:
                bad[name] = missing
        H.close_dialogs()
        self.assertEqual(bad, {})
        H.goto("/", "1440", "light")
        H.click("#sprint-update-open")
        H.wait("!document.getElementById('su-pop').hidden", what="pop")
        ax = [((n.get("role") or {}).get("value"), ((n.get("name") or {}).get("value") or ""))
              for n in H.ax_nodes() if not n.get("ignored")]
        self.assertIn(("dialog", "Updates on Board polish"), ax)
        self.assertTrue([1 for r, n in ax if r in ("group", "radiogroup") and n == "Health"], ax)
        self.assertEqual(len([1 for r, n in ax if r == "radio" and n in ("On track", "At risk", "Off track")]), 3)
        self.assertIn(("textbox", "Your update"), ax)
        H.key("Escape")

    def test_contrast_both_themes(self):
        r = qa.contrast_check()
        print("contrast_check:", r["summary"], file=sys.stderr)
        self.assertEqual(r["rc"], 0, r["summary"])
        st, u = H.api("POST", "/api/sprint-updates/%s/%s" % (P, "Board%20polish"),
                      {"health": "off-track", "body": "QA: contrast of an own update."})
        bad = {}
        try:
            for theme in qa.THEMES:
                for path, roots, opener in (
                        ("/settings/milestones", ["#settings-milestones"], None),
                        ("/settings/milestones", [".ms-confirm"], lambda: (H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close"))),
                                                                           H.wait("!!document.querySelector('.ms-confirm')"))),
                        ("/settings/models", [".model-confirm"], lambda: (H.click('[data-k="remove:gpt-qa"]'),
                                                                          H.wait("!!document.querySelector('.model-confirm')"))),
                        ("/", ["#sprint-strip"], None),
                        ("/", ["#su-pop"], lambda: (H.click("#sprint-update-open"),
                                                    H.wait("!document.getElementById('su-pop').hidden"),
                                                    H.click(lib.mark(H, "document.querySelector('#su-pop .su-del')")))),
                        ("/hello", [".plugin-page", "header.top"], None)):
                    H.close_dialogs()
                    H.goto(path, "1440", theme)
                    time.sleep(0.3)
                    if opener:
                        opener()
                        time.sleep(0.3)
                    c = lib.contrast(H, roots)
                    if not c["checked"] or c["fails"]:
                        bad["%s %s %s" % (theme, path, roots)] = c
        finally:
            H.close_dialogs()
            H.api("DELETE", "/api/sprint-updates/%s/%s/%s" % (P, "Board%20polish", u["id"]))
        self.assertEqual(bad, {})


# ====================================================================== sweep

S12_PAGES = (("board", "/"), ("settings", "/settings"), ("settings-milestones", "/settings/milestones"),
             ("settings-board", "/settings/board"), ("settings-models", "/settings/models"),
             ("settings-server", "/settings/server"), ("settings-plugins", "/settings/plugins"),
             ("inbox", "/inbox"), ("triage", "/triage"), ("squads", "/squads"), ("squad-web", "/squad/web"),
             ("insights", "/insights"), ("hello", "/hello"))


def open_requests():
    if H.width == "390":
        H.js("document.getElementById('new-task-fab').click()")
        H.wait("document.getElementById('ask') && document.getElementById('ask').open")
    else:
        H.click("#requests-toggle")
        H.wait("!document.getElementById('requests-panel').hidden")


def open_updates():
    if not H.visible("#sprint-update-open"):
        H.click("#sprint-toggle")
        time.sleep(0.3)
    H.click("#sprint-update-open")
    H.wait("!document.getElementById('su-pop').hidden")


STATES = (("requests", "/", open_requests),
          ("sprint-updates", "/", open_updates),
          ("milestone-confirm", "/settings/milestones",
           lambda: (H.click(lib.mark(H, lib.ms_button(qa.MILESTONE, "close"))), H.wait("!!document.querySelector('.ms-confirm')"))),
          ("model-confirm", "/settings/models",
           lambda: (H.click('[data-k="remove:gpt-qa"]'), H.wait("!!document.querySelector('.model-confirm')"))))


class PageSweepS12(unittest.TestCase):
    """Every page and the new states x 390/1024/1440 x light/dark: no
    sideways scroll, nothing off-screen or clipped, no overlap, the header
    one row from 1024, no page, console or network error."""

    def setUp(self):
        H.close_dialogs()

    def test_pages(self):
        rows = qa.probe_matrix(H, pages=S12_PAGES)
        bad = {}
        for r in rows:
            probs = qa.layout_problems(r["layout"], r["width"])
            errs = [e for e in r["errors"] if "favicon" not in e[1]]
            if probs or errs:
                bad["%s %s %s" % (r["page"], r["width"], r["theme"])] = probs + errs
        print("sweep: %d rows, %d with problems" % (len(rows), len(bad)), file=sys.stderr)
        self.assertEqual(len(rows), len(S12_PAGES) * 6)
        self.assertEqual(bad, {})

    def test_states(self):
        bad, n = {}, 0
        for width in WIDTHS:
            for theme in qa.THEMES:
                for name, path, opener in STATES:
                    key = "%s %s %s" % (name, width, theme)
                    H.close_dialogs()
                    H.goto(path, width, theme)
                    H.errors()
                    try:
                        opener()
                    except (qa.QAError, bs.ShotError, AssertionError) as e:
                        bad[key] = ["did not open: %s" % e]
                        continue
                    time.sleep(0.4)
                    n += 1
                    H.shot("s12-state-%s-%s-%s" % (name, width, theme))
                    probs = qa.layout_problems(H.layout(), width)
                    errs = page_errors(allow=(r"409 \(Conflict\)",))
                    if probs or errs:
                        bad[key] = probs + errs
        print("states: %d rows" % n, file=sys.stderr)
        self.assertEqual(bad, {})


if __name__ == "__main__":
    unittest.main()
