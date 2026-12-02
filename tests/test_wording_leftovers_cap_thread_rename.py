"""Four wording leftovers (wording-leftovers-cap-thread-rename).

1. A QA squad's lead stopped at its budget cap: ``pm squad ps``, ``pm
   status --squads``, ``pm squad show`` and the rollup's
   ``resume_reason`` (``squads.resume_info``) never say "pass a higher
   --budget" past the QA cap (``squad_reach.stop_text``, built on
   ``raise_cap_command`` and ``qa_cap_words`` as the notices are). Other
   squads keep ``squad_runtime.STOP_TEXT``.
2. squad-state.js (node): a QA squad's "Hit its budget" sentence says
   Resume runs at the QA cap (``lead_controls.cap.qa_cap``), not "with the
   same budget".
3. squad-thread-data.js ``writeWords`` (node): what a write says after
   "Sent to squad NAME" when the lead can't be reached because a launch
   claim is stuck: the notice's ``retry``, not "pm squad wake NAME tries
   again".
4. Sprint rename in Simple view (Chrome, PM_BROWSER_TESTS=1): the strip's
   Rename button stays hidden, the command menu's "Rename sprint X…" opens
   the form, renames, and Esc gives focus back; the retro's "carried to"
   goes through sprintText().
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pmtool import launch_claim, qa, squad_reach, squads
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_page_data import P, PageDataCase, result

NODE = shutil.which("node")
STATIC = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "pmtool", "static")

AT_CAP = ("stopped at the budget cap: the QA cap ($60 a run) is the user's "
          "to raise, in Settings > Project > QA budget; then pm squad resume "
          "qa, with no budget flag, runs it at the new cap")
BELOW_CAP = ("stopped at the budget cap (pm squad resume qa --budget 40 "
             "raises it; no agent passes more than the QA cap of $60 a run)")
PLAIN = "stopped at the budget cap (pass a higher --budget)"


class QAStopText(PageDataCase):
    """Item 1: the CLI and the rollup, for a QA squad at its budget cap."""

    def capped(self, name, budget):
        qa.set_budget(self.conn, P, 60)
        self.squad(name, (name + "-1", "backlog"))
        self.lead(name, results=[result("error_max_budget_usd",
                                        "budget_exhausted")],
                  exit={"returncode": 0}, budget=budget)
        squads.clear_liveness_cache()

    def texts(self, name):
        ps = self.ok("-p", P, "squad", "ps")
        status = self.ok("-p", P, "status", "--squads")
        show = self.ok("-p", P, "squad", "show", name)
        reason = {r["name"]: r for r in self.j(
            "-p", P, "status", "--squads")["squads"]}[name]["resume_reason"]
        return ps, status, show, reason

    def test_at_the_cap_the_user_raises_it(self):
        self.capped("qa", 60.0)
        ps, status, show, reason = self.texts("qa")
        self.assertIn("last segment: " + AT_CAP, ps)
        self.assertIn("resume: pm squad resume qa (%s; 1 ready: qa-1)"
                      % AT_CAP, ps)
        for text in (status, show):
            self.assertIn("; resume: pm squad resume qa (%s)" % AT_CAP, text)
        self.assertEqual(reason, AT_CAP + "; 1 ready: qa-1")
        for text in (ps, status, show, reason):
            self.assertNotIn("--budget", text)
            self.assertNotIn("pass a higher", text)

    def test_below_the_cap_the_command_stops_at_it(self):
        self.capped("qa", 20.0)
        ps, status, show, reason = self.texts("qa")
        self.assertIn("last segment: " + BELOW_CAP, ps)
        self.assertIn(BELOW_CAP, status)
        self.assertIn(BELOW_CAP, show)
        self.assertTrue(reason.startswith(BELOW_CAP), reason)

    def test_another_squad_is_as_before(self):
        self.capped("web", 60.0)
        ps, status, show, reason = self.texts("web")
        self.assertIn("last segment: " + PLAIN, ps)
        self.assertIn("; resume: pm squad resume web (%s)" % PLAIN, status)
        self.assertEqual(reason, PLAIN + "; 1 ready: web-1")

    def test_the_functions(self):
        qa.set_budget(self.conn, P, 60)
        self.squad("qa")
        self.assertEqual(squad_reach.stop_text(self.conn, P, "qa", "budget",
                                               budget=60), AT_CAP)
        self.assertEqual(squad_reach.stop_text(self.conn, P, "qa", "budget",
                                               budget=20), BELOW_CAP)
        # A user's override past the cap: Resume runs at the cap; the user
        # raises it.
        self.assertEqual(squad_reach.stop_text(self.conn, P, "qa", "budget",
                                               budget=200), AT_CAP)
        self.assertEqual(squad_reach.stop_text(self.conn, P, "qa",
                                               "max_turns"),
                         "stopped at the turn cap (pass a higher --max-turns)")
        sq = squads.get_squad(self.conn, P, "qa")
        info = squads.resume_info(sq, ["qa-1"], [], alive=False,
                                  stop_reason="budget", stop_text=AT_CAP)
        self.assertEqual(info["resume_reason"], AT_CAP + "; 1 ready: qa-1")
        info = squads.resume_info(sq, ["qa-1"], [], alive=False,
                                  stop_reason="budget")
        self.assertEqual(info["resume_reason"], PLAIN + "; 1 ready: qa-1")

    def test_the_rows_cap_carries_the_qa_cap(self):
        self.capped("qa", 60.0)
        self.capped("web", 60.0)
        rows = self.api_rows()
        self.assertEqual(rows["qa"]["lead_controls"]["cap"]["qa_cap"], 60.0)
        self.assertIsNone(rows["web"]["lead_controls"]["cap"]["qa_cap"])


STATE_RUN = r"""
import * as S from "./squad-state.mjs";
const rows = JSON.parse(process.argv[2]);
const out = {};
for (const [k, r] of Object.entries(rows)) out[k] = S.plain(S.sentence("budget", r, null, "", 0));
console.log(JSON.stringify(out));
"""


def node(files, run, arg):
    tmp = tempfile.mkdtemp()
    try:
        for name, text in dict(files, **{"run.mjs": run}).items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                              json.dumps(arg)], cwd=tmp, capture_output=True,
                             text=True, timeout=60)
    finally:
        shutil.rmtree(tmp, True)
    if res.returncode:
        raise AssertionError(res.stderr)
    return json.loads(res.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class QAResumeSentence(unittest.TestCase):
    """Item 2: the Squads row's "Hit its budget" sentence, in node."""

    def test_sentence(self):
        def row(budget, qa_cap):
            return {"name": "qa", "sprint": {"ready": 3},
                    "lead_controls": {"budget": budget, "cap": {
                        "reason": "budget", "text": "", "fix": None,
                        "qa_cap": qa_cap}}}
        out = node({"squad-state.mjs": board_files.read("squad-state.js")},
                   STATE_RUN, {"override": row(100, 60), "at": row(60, 60),
                               "other": row(20, None),
                               "old": {"name": "web", "sprint": {"ready": 3},
                                       "lead_controls": {"budget": 20}}})
        self.assertEqual(out["override"], "The lead stopped at its $100 "
                         "budget for one run, with 3 tasks left. Resume "
                         "starts a new run at the QA cap ($60).")
        self.assertEqual(out["at"], "The lead stopped at its $60 budget for "
                         "one run, with 3 tasks left. Resume starts a new "
                         "run at the QA cap ($60).")
        for k in ("other", "old"):
            self.assertEqual(out[k], "The lead stopped at its $20 budget "
                             "for one run, with 3 tasks left. Resume starts "
                             "a new run with the same budget.")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class QAResumeSentenceInChrome(unittest.TestCase):
    """Item 2 in Chrome: the Squads list's seeded store (project every),
    its squad "money" (stopped at a $20 budget) made the QA squad with a
    QA cap of $15, as after a user's override at a terminal."""

    @classmethod
    def setUpClass(cls):
        from tests import squads_rows_seed as srs
        from tests.test_squads_list_rows import Page, serve
        from pmtool import db
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        path, env, procs = srs.store(tmp)
        env.start()
        cls.addClassCleanup(env.stop)
        for p in srs.patches(procs):
            p.start()
            cls.addClassCleanup(p.stop)
        srs.fresh_caches()
        cls.addClassCleanup(srs.fresh_caches)
        conn = db.connect(path)
        try:
            srs.seed(conn, tmp, procs)
            qa.configure(conn, "every", squad="money")
            qa.set_budget(conn, "every", 15)
        finally:
            conn.close()
        cls.b = Page(cls.addClassCleanup, serve(path, cls.addClassCleanup).url)

    def test_sentence(self):
        b = self.b
        row = '#squads-grid .squad-card[data-squad="money"] .sq-say'
        for w, h, scheme in ((1440, 1600, "light"), (390, 844, "dark")):
            with self.subTest(w=w):
                b.size(w, h)
                b.media(scheme)
                b.open("/squads?project=every")
                b.wait("!!document.querySelector(%s)" % json.dumps(row), 15)
                self.assertEqual(
                    b.js("document.querySelector(%s).textContent" % json.dumps(row)),
                    "The lead stopped at its $20 budget for one run, with 1 task "
                    "left. Resume starts a new run at the QA cap ($15).")
                self.assertTrue(b.js("document.documentElement.scrollWidth <= "
                                     "window.innerWidth"))
                b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1"
                     % json.dumps(row))
                if os.environ.get("PM_SHOTS_DIR"):
                    time.sleep(0.4)
                    b.shot("qa-resume-sentence-%d-%s" % (w, scheme))


WRITE_RUN = r"""
import { writeWords } from "./data.mjs";
const cases = JSON.parse(process.argv[2]);
const out = {};
for (const [k, [lead, notes]] of Object.entries(cases))
  out[k] = "Sent to squad web" + writeWords(lead, "web", {notices: notes});
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class AfterWriteWords(unittest.TestCase):
    """Item 3: the announcement after a write, in node."""

    def test_stuck_says_what_tries_again(self):
        retry = launch_claim.retry_text({"pid": 4242, "stop": "kill 4242"},
                                        "web")
        js = board_files.read("squad-thread-data.js").replace(
            'from "/core.js"', 'from "./core.mjs"').replace(
            'from "/request-wait.js"', 'from "./wait.mjs"')
        stuck = {"kind": "wake_failed", "cause": "stuck", "retry": retry}
        other = {"kind": "wake_failed", "cause": None, "retry": None}
        woken = {"kind": "woken", "cause": None, "retry": None}
        out = node({"data.mjs": js,
                    "core.mjs": "export function api() {}\nexport function "
                                "enc(s) { return s; }\nexport function "
                                "squadRow() { return null; }\n",
                    "wait.mjs": "export function span() { return '1 min'; }\n"},
                   WRITE_RUN, {"stuck": ["unreachable", [other, stuck]],
                               "older_stuck": ["unreachable", [stuck, other]],
                               "other": ["unreachable", [other]],
                               "waking": ["waking", [stuck, woken]],
                               "running": ["running", []]})
        self.assertEqual(out["stuck"], "Sent to squad web, but its lead "
                         "can't be reached: another start of this lead looks "
                         "stuck; once pm process 4242 has stopped (kill "
                         "4242), your next message or Start tries again (or "
                         "pm squad wake web)")
        for k in ("older_stuck", "other"):
            self.assertEqual(out[k], "Sent to squad web, but its lead can't "
                             "be reached: pm squad wake web tries again")
        self.assertEqual(out["waking"], "Sent to squad web: its lead had "
                         "stopped and is being woken up to read it")
        self.assertEqual(out["running"], "Sent to squad web: its lead reads "
                         "it between tasks")

    def test_the_thread_uses_it(self):
        js = board_files.read("squad-thread.js")
        self.assertIn("return writeWords(r && r.lead, at.name, r && r.thread);",
                      js)
        self.assertNotIn("tries again\" : \"\"", js)
        for name in ("squad-thread.js", "squad-thread-data.js",
                     "squad-lead-actions.js"):
            self.assertLessEqual(len(board_files.read(name).splitlines()),
                                 400, name)


class RenameSources(unittest.TestCase):
    """Item 4, in the sources."""

    def test_simple_view_keeps_the_form(self):
        css = board_files.read("css/660-simple-view.css")
        self.assertIn(":root[data-simple] #sprint-strip > :not(.sprint-head, "
                      ".sprint-rename),", css)
        # The button stays hidden: not in the head's list of what stays.
        self.assertIn(":root[data-simple] #sprint-strip > .sprint-head > "
                      ":not(h2, .sprint-status, .sprint-dates, .sprint-count, "
                      ".closed-note)", css)

    def test_retro_carried_to(self):
        self.assertIn('"to " + sprintText(r.carried_to)',
                      board_files.read("sprint.js"))


RLO = "‮"


def _prepare(conn):
    """The closed sprint's retro names, as carried_to, a sprint name
    stored with a bidi override (as a database from before 2026-12-01)."""
    from pmtool import db
    s = [x for x in db.list_sprints(conn, "demo") if x["status"] == "closed"][0]
    retro = dict(s.get("retro") or {}, carried=["a", "b"],
                 carried_to="Boa" + RLO + "rd polish")
    with conn:
        conn.execute("UPDATE sprints SET retro = ? WHERE id = ?",
                     (json.dumps(retro), s["id"]))
    _prepare.closed = s["name"]


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SimpleViewRenameInChrome(unittest.TestCase):
    """Item 4 in Chrome: the command menu renames in Simple view, at 1440
    and at 390; the retro's carried-to line has no bidi control."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=10, prepare=_prepare)

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.4)
            self.b.shot(name)

    def simple(self, on):
        b = self.b
        b.js("import('/simple-view.js').then(m => m.setSimpleView(%s, true))"
             % ("true" if on else "false"))
        b.wait("document.documentElement.hasAttribute('data-simple') === %s"
               % ("true" if on else "false"))

    def pick(self, name):
        self.b.js("(() => { const s = document.getElementById('sprint');"
                  " s.value = 's:%s'; s.dispatchEvent(new Event('change')); })()"
                  % name)
        self.b.wait("document.getElementById('sprint-name').textContent === %s"
                    % json.dumps(name))

    def menu(self, query):
        b = self.b
        time.sleep(0.3)
        for t in ("keyDown", "keyUp"):
            b.cdp.call("Input.dispatchKeyEvent", type=t, key="k", code="KeyK",
                       windowsVirtualKeyCode=75, modifiers=2)  # Ctrl
        b.wait("document.getElementById('cmdk').open")
        b.cdp.call("Input.insertText", text=query)
        time.sleep(0.3)

    def rename_by_menu(self, old, new, w, h, touch, scheme):
        b = self.b
        b.size(w, h, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])
        b.open("/?project=demo")
        self.simple(True)
        self.pick(old)
        # The strip's button stays hidden in Simple view.
        self.assertEqual(b.js("document.getElementById('sprint-rename-open')"
                              ".getClientRects().length"), 0)
        b.js("document.getElementById('sprint-name').closest('#sprint-strip')"
             ".scrollIntoView(), 1")
        # A header control Simple view keeps.
        before = b.js("(() => { const n = ['settings-open', 'simple-head', 'filters-toggle'].map(i => "
                      "document.getElementById(i)).filter(n => n && "
                      "n.getClientRects().length)[0]; n.focus(); "
                      "return document.activeElement.id; })()")
        self.assertTrue(before)
        self.menu("Rename sprint")
        self.assertIn("Rename sprint %s…" % old,
                      b.js("document.getElementById('cmdk-list').textContent"))
        b.key("Enter")
        b.wait("document.activeElement.id === 'sprint-rename-name'")
        self.assertTrue(b.js("document.getElementById('sprint-rename')"
                             ".getClientRects().length > 0"))
        self.assertEqual(b.js("document.activeElement.value"), old)
        self.assertTrue(b.js("document.documentElement.scrollWidth <= "
                             "window.innerWidth"))
        self.shot("simple-rename-open-%d-%s" % (w, scheme))
        # Esc: closed, focus back where it was (the button can't take it).
        b.key("Escape")
        b.wait("document.getElementById('sprint-rename').hidden")
        self.assertEqual(b.js("document.activeElement.id"), before)
        self.menu("Rename sprint")
        b.key("Enter")
        b.wait("document.activeElement.id === 'sprint-rename-name'")
        b.js("document.getElementById('sprint-rename-name').select(), 1")
        b.cdp.call("Input.insertText", text=new)
        b.key("Enter")
        b.wait("document.getElementById('sprint').value === %s"
               % json.dumps("s:" + new), 10)
        b.wait("document.getElementById('sprint-name').textContent === %s"
               % json.dumps(new))
        b.wait("document.getElementById('sprint-rename').hidden")
        self.assertEqual(b.js("document.activeElement.id"), before)

    def test_rename_from_the_menu(self):
        try:
            self.rename_by_menu("Later", "Later on", 1440, 900, False, "light")
            self.rename_by_menu("Later on", "Much later", 390, 844, True,
                                "dark")
        finally:
            self.b.size(1440, 900)
            self.simple(False)

    def show_closed(self):
        self.b.js("(() => { const c = document.querySelector('#closed-wrap input');"
                  " if (c && !c.checked) c.click(); return 1; })()")
        self.b.wait("[...document.getElementById('sprint').options].some("
                    "o => o.value === %s)" % json.dumps("s:" + _prepare.closed))

    def test_retro_carried_to_has_no_bidi_control(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        self.show_closed()
        self.pick(_prepare.closed)
        b.wait("!document.getElementById('sprint-retro').hidden")
        text = b.js("document.getElementById('sprint-retro').textContent")
        self.assertIn("to Board polish", text)
        self.assertNotIn(RLO, text)
        b.js("document.getElementById('sprint-retro').scrollIntoView(), 1")
        self.shot("retro-carried-to-1440")
        b.size(390, 844, touch=True)
        b.open("/?project=demo")
        self.show_closed()
        self.pick(_prepare.closed)
        if b.js("document.getElementById('sprint-strip').classList"
                ".contains('compact')"):
            b.js("document.querySelector('#sprint-toggle').click()")
        b.wait("!document.getElementById('sprint-retro').hidden")
        self.assertNotIn(RLO, b.js(
            "document.getElementById('sprint-retro').textContent"))
        b.js("document.getElementById('sprint-retro').scrollIntoView(), 1")
        self.shot("retro-carried-to-390")
        b.size(1440, 900)


if __name__ == "__main__":
    unittest.main()
