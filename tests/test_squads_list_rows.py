"""The Squads list as rows (squads-list-rows; docs/design/squads.md
sections 3, 4, 7 and 14-16): squad-state.js turns each row's lead.state
(and the lead's question, from squad-thread-data.js) into a word, a
sentence and one action; squads.js draws the rows by name with the page
head's sentence; squad-lead-actions.js and squad-stop-confirm.js start,
resume and stop a lead through the board's routes.

- Static: the modules' shape, the stylesheet, where the counts come from.
- node: squad-state.js's words, sentences and actions for every state,
  the head sentence, the sprint band, money.
- Chrome (PM_BROWSER_TESTS=1): a store seeded with one squad per state
  (tests/squads_rows_seed.py, the server's own states with fake leads) at
  1440 and 1024, light and dark; the page head; no overflow at 390, 1024
  and 1440; names and keyboard order; rows that don't move; a refusal and
  the network refusal shown in place; the Stop confirm and a poll; Answer.
  Then with the scripted fake lead (PM_CLAUDE_BIN, as
  tests/test_squad_actions.py): Start shows Starting then Running, a
  double click starts one lead, Stop and Resume. PM_SHOTS_DIR=<dir> keeps
  the screenshots. No real claude is started.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, squad_state, server
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, ROOT, load_shots
from tests.test_board_leftovers_4 import Browser

read = board_files.read
NODE = shutil.which("node")
MODULES = ("squads.js", "squad-state.js", "squad-lead-actions.js", "squad-stop-confirm.js")
CSS = "css/876-squads-list.css"


class SquadsRowsModulesTest(unittest.TestCase):
    def test_shape(self):
        for name in MODULES:
            with self.subTest(name=name):
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
                self.assertIn(name, board_files.MODULES)
        # The words are a pure module: no imports, no DOM, no fetch.
        js = read("squad-state.js")
        self.assertNotRegex(js, r"(?m)^import ")
        for word in ("document", "fetch(", "window."):
            self.assertNotIn(word, js)

    def test_counts_come_from_the_thread_data_module(self):
        for name in MODULES:
            js = read(name)
            self.assertNotIn("/api/squad-messages", js, name)
            self.assertNotIn('"/read"', js, name)
        self.assertIn('import { questionFor } from "/squad-thread-data.js";', read("squads.js"))
        # Messages stays squad-thread-entry.js's button (no badge on it,
        # in the row nor, since squad-page-head, in the crumb).
        self.assertNotIn("sq-card-btn", read("squads.js"))
        entry = read("squad-thread-entry.js")
        self.assertNotIn("Question for you", entry)

    def test_routes_and_no_confirm_for_start(self):
        js = read("squad-lead-actions.js")
        self.assertIn('api("POST", url(name, verb), {})', js)
        self.assertIn('"Starting…"', read("squad-state.js"))
        self.assertIn('"Resuming…"', read("squad-state.js"))
        conf = read("squad-stop-confirm.js")
        for words in ('"Stop the lead of squad "', '"Stop the lead"', '"Cancel"',
                      "Nothing is in progress, so no work is lost.",
                      "Resume, or a message to the squad, starts it again.",
                      "The tasks stay In progress. Resume starts the lead again and tells it to pick them up."):
            self.assertIn(words, conf)

    def test_stylesheet(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        self.assertLess(int(CSS.split("/")[1][:3]), 900)
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))
        for sel in (".squad-card.sq-row", ".sq-acts", ".sq-band", '[data-act="you"]', "@media (max-width: 640px)"):
            self.assertIn(sel, css)

    def test_empty_state(self):
        html = board_files.served("index.html")
        self.assertIn("<h3>No squads yet</h3>", html)
        self.assertIn('id="squads-ask"', html)
        self.assertIn("Should part of this project be a squad?", read("squads.js"))


# ---------------------------------------------------------------- node

def row(state=None, **kw):
    r = {"name": "qa", "supervisor": False, "lead": {"state": state, "since": None, "was": None},
         "liveness": "dead", "running": [], "ready_titles": [],
         "sprint": {"name": "Sprint 21", "counts": {}, "total": 0, "done": 0, "ready": 0,
                    "in_progress": 0, "empty": True, "duplicates": 0},
         "lead_controls": {"liveness": "dead", "can_start": True, "can_resume": True,
                           "can_stop": False, "budget": 20, "cap": None}}
    r.update(kw)
    return r


T = lambda slug, title: {"slug": slug, "title": title}  # noqa: E731
READY3 = dict(ready_titles=[T("a", "QA pass: the board"), T("b", "QA pass: the CLI"), T("c", "QA pass: squads")],
              sprint={"name": "Sprint 21", "counts": {"backlog": 3}, "total": 3, "done": 0, "ready": 3,
                      "in_progress": 0, "empty": False, "duplicates": 0})
RUN2 = dict(running=[T("p", "Plugin settings page"), T("h", "Hook timeouts")])
CASES = {
    "waiting": (row("has_work", **READY3), {"questions": [{"question": "Rows or cards for the Squads list?"}],
                                             "created": "2026-11-30T08:00:00Z"}),
    "ended_early": (row("ended_early", running=[T("r", "Release notes from fragments"), T("t", "Tag and push check")]), None),
    "max_turns": (row("max_turns", sprint=dict(READY3["sprint"]),
                      lead_controls=dict(row()["lead_controls"], cap={"reason": "max_turns", "text": "The lead stopped at its turn cap. Raise it from a terminal, then resume.", "fix": "pm squad resume qa --max-turns 800"})), None),
    "budget": (row("budget", sprint=dict(READY3["sprint"])), None),
    "error": (row("error", sprint=dict(READY3["sprint"])), None),
    "unreachable": (row("unreachable"), None),
    "has_work": (row("has_work", **READY3), None),
    "has_work_left": (row("has_work", **dict(READY3, running=[T("d", "Half done")])), None),
    "starting": (row("starting"), None),
    "stopping": (row("stopping", liveness="alive"), None),
    "waking": (row("waking"), None),
    "running": (row("running", liveness="alive", lead_controls=dict(row()["lead_controls"], liveness="alive", can_stop=True), **RUN2), None),
    "running_idle": (row("running", liveness="alive", lead_controls=dict(row()["lead_controls"], liveness="alive", can_stop=True)), None),
    "unknown": (row("unknown", lead={"state": "unknown", "since": None, "was": "running"}), None),
    "not_started": (row("not_started", ready_titles=[T("m", "Phone layout for Roadmap"), T("n", "Phone layout for Insights")],
                        sprint={"name": "Sprint 21", "counts": {"backlog": 2}, "total": 2, "done": 0, "ready": 2,
                                "in_progress": 0, "empty": False, "duplicates": 0}), None),
    "stopped": (row("stopped"), None),
    "archived": (row("archived"), None),
    # The facts the row gained (squads-rows-wake-cause-and-turn-cap); each
    # case above without them keeps the old words.
    "max_turns_cap": (row("max_turns", sprint=dict(READY3["sprint"]),
                          lead_controls=dict(row()["lead_controls"], max_turns=400)), None),
    "unreachable_why": (row("unreachable", wake_failed={"at": "2026-11-30T09:55:00Z", "cause": None,
                                                        "why": "type research of squad qa asks for web access "
                                                               "(WebFetch, WebSearch), which you haven't granted "
                                                               "to this squad"}), None),
    "stopped_finished": (row("stopped", sprint={"name": "Sprint 21", "counts": {"done": 2}, "total": 2, "done": 2,
                                                "ready": 0, "in_progress": 0, "empty": False, "duplicates": 0,
                                                "finished": "2026-11-28T10:00:00Z"}), None),
    "stopped_held": (row("stopped", held=True), None),
    "stopped_done_unknown": (row("stopped", sprint={"name": "Sprint 21", "counts": {"done": 2}, "total": 2,
                                                    "done": 2, "ready": 0, "in_progress": 0, "empty": False,
                                                    "duplicates": 0, "finished": None}), None),
}

RUN = r"""
import * as S from "./squad-state.mjs";
const cases = JSON.parse(process.argv[2]);
const now = Date.parse("2026-11-30T10:00:00Z");
const out = {};
for (const [k, [r, q]] of Object.entries(cases)) {
  const v = S.leadView(r, q, now);
  out[k] = { key: v.key, word: v.word, tone: v.tone, rule: v.rule, since: v.since, text: S.plain(v.sentence),
             action: v.action && v.action.label, primary: !!(v.action && v.action.primary),
             enabled: v.action ? v.action.enabled !== false : null, stop: v.stop, cap: v.cap && v.cap.fix,
             tasks: v.sentence.filter(p => p.task).map(p => p.task.slug) };
}
out.words = Object.fromEntries(S.STATES.map(k => [k, S.word(k)]));
out.head = [
  S.headSentence([{name: "design", key: "waiting"}, {name: "docs", key: "unknown"}, {name: "mobile", key: "not_started"},
                  {name: "plugins", key: "running"}, {name: "qa", key: "has_work"}, {name: "release", key: "ended_early"},
                  {name: "theory", key: "stopped"}]),
  S.headSentence([{name: "a", key: "running"}, {name: "b", key: "stopped"}, {name: "c", key: "stopped"}]),
  S.headSentence([{name: "a", key: "unreachable"}, {name: "b", key: "waiting"}, {name: "c", key: "waiting"}]),
  S.headSentence([{name: "press", key: "has_work", typeReason: "its type writing is not accepted yet"},
                  {name: "plain", key: "not_started"}])];
out.sprint = [S.sprintView({name: "Sprint 21", counts: {backlog: 2, review: 1, done: 2}, total: 5, done: 2, empty: false}),
              S.sprintView({name: "Sprint 21", counts: {}, total: 0, done: 0, empty: true}),
              S.sprintView({name: null, counts: {done: 3}, total: 3, done: 3, empty: false})];
out.money = [S.money(251.4), S.money(4.1), S.money(null), S.money(1234.5)];
out.since = [S.sinceText("2026-11-30T09:35:00Z", "for", now), S.sinceText("2026-11-28T10:00:00Z", "ago", now),
             S.sinceText("2026-11-30 09:20:00", "ago", now), S.sinceText(null, "ago", now)];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SquadStateWordsTest(unittest.TestCase):
    """squad-state.js in node: every state's word, sentence and action."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        for name, text in (("squad-state.mjs", read("squad-state.js")), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(CASES)], cwd=tmp,
                             capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_words_are_the_servers(self):
        self.assertEqual(self.out["words"], squad_state.WORDS)

    def test_each_state(self):
        # (word, action, primary, Stop shown, sentence)
        want = {
            "waiting": ("Waiting for you", "Answer", True, False,
                        "The lead asks: “Rows or cards for the Squads list?” Answering wakes it up."),
            "ended_early": ("Ended early", "Resume", True, False,
                            "The lead stopped while 2 tasks were in progress: Release notes from fragments and "
                            "Tag and push check. Their workers were probably cut off. Resume tells the lead to "
                            "look for unsaved work and restart them."),
            "max_turns": ("Hit its turn limit", "Resume", True, False,
                          "The lead stopped at its turn limit with 3 tasks left. Resume gives it the same number "
                          "of turns again."),
            "budget": ("Hit its budget", "Resume", True, False,
                       "The lead stopped at its $20 budget for one run, with 3 tasks left. Resume starts a new "
                       "run with the same budget."),
            "error": ("Stopped by an error", "Resume", True, False,
                      "The lead's last run ended with an error, with 3 tasks left. pm squad logs qa shows why; "
                      "Resume tries again."),
            "unreachable": ("Can't be woken", "See why", False, False, None),
            "has_work": ("Has work again", "Resume", True, False,
                         "The lead is stopped and 3 tasks are ready: QA pass: the board, QA pass: the CLI and "
                         "QA pass: squads."),
            "has_work_left": ("Has work again", "Resume", True, False,
                              "The lead is stopped and 3 tasks are ready: QA pass: the board, QA pass: the CLI and "
                              "QA pass: squads, and 1 task was left in progress: Half done; Resume tells the lead "
                              "to look for unsaved work first."),
            "starting": ("Starting", None, False, False,
                         "The lead is starting. It reads the goal, its tasks and your messages first."),
            "stopping": ("Stopping", None, False, False, "The lead and its workers are stopping."),
            "waking": ("Waking up", None, False, False,
                       "The lead was stopped; it is being woken up to read your message."),
            "running": ("Running", None, False, True, "Working on Plugin settings page and Hook timeouts."),
            "running_idle": ("Running", None, False, True, "Running, between tasks."),
            "unknown": ("Can't check now", None, False, False,
                        "The computer is too busy to tell whether the lead is running (last known: running). "
                        "Nothing to do: this page checks again by itself."),
            "not_started": ("Not started", "Start", False, False,
                            "The lead has never run. 2 tasks are ready: Phone layout for Roadmap and Phone layout "
                            "for Insights. Start it when you want the squad to work."),
            "stopped": ("Stopped", None, False, False,
                        "Nothing to do: no task of Sprint 21 is ready. Writing to the squad wakes the lead."),
            "archived": ("Archived", "Restore", False, False, None),
        }
        for k, (word, action, primary, stop, text) in want.items():
            with self.subTest(case=k):
                got = self.out[k]
                self.assertEqual((got["word"], got["action"], got["primary"], got["stop"]),
                                 (word, action, primary, stop))
                if text:
                    self.assertEqual(got["text"], text)
        self.assertEqual(self.out["waiting"]["since"], "for 2 h")
        # The row's facts in the sentences; without them, the words above.
        self.assertEqual(self.out["max_turns_cap"]["text"],
                         "The lead stopped at its limit of 400 turns with 3 tasks left. Resume gives it another 400.")
        self.assertEqual(self.out["unreachable"]["text"],
                         "Your messages are waiting, but the lead could not be woken. See why opens the thread at "
                         "the notice that says why.")
        self.assertEqual(self.out["unreachable_why"]["text"],
                         "Your messages are waiting, but the lead could not be woken: type research of squad qa asks "
                         "for web access (WebFetch, WebSearch), which you haven't granted to this squad. See why "
                         "opens the thread at the notice that says what to do.")
        self.assertEqual(self.out["stopped_finished"]["text"],
                         "Finished its tasks of Sprint 21 2 days ago. Nothing to do: no task of Sprint 21 is ready. "
                         "Writing to the squad wakes the lead.")
        # Stopped by you (thread-header-for-held-lead): a message wakes nobody.
        self.assertEqual(self.out["stopped_held"]["text"],
                         "Nothing to do: no task of Sprint 21 is ready. You stopped the lead, so a message is "
                         "stored and doesn't wake it; Resume has it read your messages.")
        self.assertEqual(self.out["stopped_done_unknown"]["text"],
                         "Finished its tasks of Sprint 21. Nothing to do: no task of Sprint 21 is ready. Writing to "
                         "the squad wakes the lead.")
        self.assertEqual(self.out["has_work"]["tasks"], ["a", "b", "c"])
        self.assertEqual(self.out["max_turns"]["cap"], "pm squad resume qa --max-turns 800")
        self.assertIsNone(self.out["has_work"]["cap"])
        # Rows that ask you to act carry a rule; the others don't.
        rules = {k: self.out[k]["rule"] for k in want}
        self.assertEqual({k for k, v in rules.items() if v},
                         {"waiting", "ended_early", "max_turns", "budget", "error", "unreachable", "has_work",
                          "has_work_left"})
        self.assertEqual(self.out["stopped"]["tone"], "neutral")   # not amber: the normal state

    def test_head_sentence(self):
        h = self.out["head"]
        self.assertEqual(h[0], "design is waiting for you; qa and release need a resume. The other 4: 1 running, "
                               "1 not started, 1 stopped with nothing to do, 1 can't be checked right now.")
        self.assertEqual(h[1], "Nothing needs you. 3 squads: 1 running, 2 stopped with nothing to do.")
        self.assertEqual(h[2], "b and c are waiting for you; a can't be woken.")
        self.assertEqual(h[3], "press needs you because its type writing is not accepted yet. "
                               "The other 1: 1 not started.")

    def test_sprint_money_since(self):
        s = self.out["sprint"]
        self.assertEqual((s[0]["label"], s[0]["text"], s[0]["aria"]),
                         ("Sprint 21", "2 of 5 done", "Sprint 21: 2 of 5 done, 2 not started, 1 in review"))
        self.assertEqual([g["lane"] for g in s[0]["segs"]], ["backlog", "review", "done"])
        self.assertEqual((s[1]["none"], s[1]["segs"]), ("No tasks in Sprint 21", []))
        self.assertTrue(s[2]["label"].startswith("No active sprint"))
        self.assertEqual(self.out["money"], ["$251", "$4.10", "", "$1,235"])
        self.assertEqual(self.out["since"], ["for 25 min", "2 days ago", "40 min ago", ""])


# ---------------------------------------------------------------- Chrome

class Page(Browser):
    """The board_leftovers page driver on a server the test started."""

    def __init__(self, cleanup, url):  # noqa: super().__init__ seeds its own store
        self.shots = shots = load_shots()
        if not shots.find_chrome():
            raise unittest.SkipTest("Chrome not found")
        self.tmp = tempfile.mkdtemp()
        cleanup(shutil.rmtree, self.tmp, True)
        self.url = url
        chrome = shots.Chrome(shots.find_chrome(), pathlib.Path(self.tmp) / "prof")
        cleanup(chrome.close)
        chrome.wait_port()
        ws = shots.WebSocket(chrome.page_ws_url())
        cleanup(ws.close)
        self.cdp = shots.CDP(ws)
        self.cdp.call("Page.enable")
        from tests import theme_env
        self.theme = theme_env.apply(self.cdp)

    def media(self, scheme):
        self.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])


def serve(path, cleanup):
    srv = server.BoardServer("127.0.0.1", 0, db_path=path)
    srv.quiet = True
    th = threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True)
    th.start()
    cleanup(lambda: (srv.shutdown(), srv.server_close(), th.join(5)))
    return srv


ROW = '#squads-grid .squad-card[data-squad="%s"]'
ROWS = "[...document.querySelectorAll('#squads-grid .sq-row:not(.sq-arch-card)')].map(n => n.dataset.squad)"
VIEW = """(n => { const r = document.querySelector('#squads-grid .squad-card[data-squad="' + n + '"]');
  if (!r) return null;
  const t = s => { const x = r.querySelector(s); return x ? x.textContent.replace(/\\s+/g, ' ').trim() : null; };
  const act = r.querySelector('.sq-acts > .sq-act');
  return { state: r.dataset.state, act: r.dataset.act || '', word: t('.sq-word'), since: t('.sq-since'),
           say: t('.sq-say'), meta: t('.sq-meta'), sprint: t('.sq-sprint'), action: act ? act.textContent : null,
           primary: !!(act && act.classList.contains('primary')),
           buttons: [...r.querySelectorAll('.sq-acts > button')].map(b => b.innerText.replace(/\\s+/g, ' ').trim()),
           quote: t('.sq-say q'),
           names: [...r.querySelectorAll('.sq-acts > button')].map(b => b.getAttribute('aria-label') || b.textContent),
           note: t('.sq-act-note'), bad: !!r.querySelector('.sq-act-note.sq-bad'), cap: t('.sq-cap') }; })(%s)"""
NO_OVERFLOW = "document.documentElement.scrollWidth <= window.innerWidth"


class _SeededChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests import squads_rows_seed as srs
        cls.srs = srs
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
        finally:
            conn.close()
        cls.db_path = path
        srv = serve(path, cls.addClassCleanup)
        cls.b = Page(cls.addClassCleanup, srv.url)
        cls.b.cdp.call("Runtime.enable")

    def setUp(self):
        self.b.size(1440, 900)
        self.b.media("light")

    def squads(self, project="demo", w=1440, h=900, scheme="light"):
        b = self.b
        b.size(w, h)
        b.media(scheme)
        b.open("/squads?project=" + project)
        b.wait("!!document.querySelector('#squads-grid .sq-row .sq-card-btn') && "
               "!!document.querySelector('#squads-grid .sq-row[data-state]') && "
               "document.getElementById('squads-summary').textContent.length > 0", 15)
        # The thread brief (questions) lands after the rows: wait for it.
        if project == "demo":
            b.wait("document.querySelector('%s').dataset.state === 'waiting'" % (ROW % "design"), 10)
        time.sleep(0.3)
        return b

    def view(self, name):
        return self.b.js(VIEW % json.dumps(name))

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def refresh(self):
        self.b.js("import('/core.js').then(m => m.refresh()), 1")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadsRowsSeededChromeTest(_SeededChrome):
    def test_1_every_state_word_sentence_and_action(self):
        for project in ("demo", "every"):
            for w in (1440, 1024):
                for scheme in ("light", "dark"):
                    with self.subTest(project=project, w=w, scheme=scheme):
                        self.squads(project, w, 1400 if project == "demo" else 1600, scheme)
                        for name, (key, word, action) in sorted(self.srs.EXPECT[project].items()):
                            v = self.view(name)
                            self.assertIsNotNone(v, name)
                            self.assertEqual((v["state"], v["word"], v["action"]), (key, word, action), name)
                            self.assertTrue(v["say"], name)
                            # Only its action: Start/Resume/Answer/See why, then Messages, Stop, Archive.
                            rest = [x for x in v["buttons"] if x not in (action,)]
                            self.assertEqual(rest[0].split(" ")[0], "Messages", (name, v["buttons"]))
                            self.assertEqual(rest[-1], "Archive", (name, v["buttons"]))
                            self.assertEqual("Stop" in rest, key == "running", (name, v["buttons"]))
                        self.assertTrue(self.b.js(NO_OVERFLOW))
                        self.b.shot("squads-rows-%s-%d-%s" % (project, w, scheme))
        self.squads("demo")
        d = self.view("design")
        self.assertEqual(d["act"], "you")
        self.assertTrue(d["primary"])
        self.assertEqual(d["quote"], "Rows or cards for the Squads list?")
        self.assertEqual(d["buttons"], ["Answer", "Messages 1 new", "Archive"])   # no "Question for you" badge
        self.assertIn("1 task needs you", d["meta"])
        self.assertIn("$38 so far", d["meta"])
        self.assertEqual(d["since"], "for 2 h")
        self.assertIn("2 of 5 done", d["sprint"])
        self.assertEqual(self.view("theory")["sprint"], "No tasks in Sprint 21")
        self.assertEqual(self.view("mobile")["meta"], "Never run")
        self.assertFalse(self.view("mobile")["primary"])
        self.assertIn("last known: running", self.view("docs")["say"])
        self.assertIn("Working on Plugin settings page and Hook timeouts.", self.view("plugins")["say"])
        sup = self.b.js(VIEW % json.dumps("(supervisor)"))
        self.assertIn("1 task needs you", sup["meta"])
        self.assertIn("1 task waits on the PM", sup["meta"])
        self.assertEqual(sup["buttons"], [])
        self.squads("every")
        cap = self.view("turns")["cap"]
        self.assertIn("pm squad resume turns --max-turns 800", cap)   # twice its stored 400
        self.assertIn("The lead stopped at its turn cap (400 turns).", cap)
        self.assertEqual(self.view("turns")["say"], "The lead stopped at its limit of 400 turns with 1 task left. "
                         "Resume gives it another 400.")
        self.assertEqual(self.view("far")["say"], "Your messages are waiting, but the lead could not be woken: "
                         + self.srs.FAR_SHORT + ". See why opens the thread at the notice that says what to do.")
        self.assertIn("pm squad resume money --budget 40", self.view("money")["cap"])  # twice its $20
        self.assertIsNone(self.view("halted")["cap"])
        self.assertIn("left in progress: Half done", self.view("halted")["say"])

    def test_2_page_head(self):
        self.squads("demo")
        self.assertEqual(self.b.js("document.getElementById('squads-summary').textContent"),
                         "design is waiting for you; qa and release need a resume. The other 4: 1 running, "
                         "1 not started, 1 stopped with nothing to do, 1 can't be checked right now.")
        self.assertEqual(self.b.js("document.getElementById('sq-arch-count').textContent"),
                         "1 archived squad not shown")
        # Rows by name, the supervisor's last.
        self.assertEqual(self.b.js(ROWS), ["design", "docs", "mobile", "plugins", "qa", "release", "theory",
                                           "(supervisor)"])

    def test_3_no_overflow(self):
        for project in ("demo", "every"):
            for w, touch in ((390, True), (1024, False), (1440, False)):
                with self.subTest(project=project, w=w):
                    self.squads(project)
                    self.b.size(w, 900, touch)
                    time.sleep(0.3)
                    self.assertTrue(self.b.js(NO_OVERFLOW), w)
                    if w == 390:
                        self.b.shot("squads-rows-%s-390" % project)
        # Show archived on: the archived row too.
        self.squads("demo")
        self.click("#sq-arch-toggle")
        self.b.wait("!!document.querySelector('.sq-arch-card[data-archived-squad=spike]')", 8)
        self.assertEqual(self.b.js("document.querySelector('.sq-arch-card .sq-word').textContent"), "Archived")
        self.assertEqual(self.b.js("[...document.querySelectorAll('.sq-arch-card .sq-acts > button')]"
                                   ".map(b => b.textContent)"), ["Restore", "Messages"])
        for w in (390, 1024, 1440):
            self.b.size(w, 900, w == 390)
            time.sleep(0.2)
            self.assertTrue(self.b.js(NO_OVERFLOW), w)
        self.b.size(1440, 900)
        self.b.shot("squads-rows-archived-1440")
        self.click("#sq-arch-toggle")
        self.b.wait("!document.querySelector('.sq-arch-card')", 8)

    def test_4_names_and_keyboard_order(self):
        b = self.squads("demo")
        r = ROW % "qa"
        got = b.js("""(() => { const r = document.querySelector(%s);
          const ids = s => (r.getAttribute(s) || '').split(' ').map(i => document.getElementById(i).textContent.trim());
          return { label: ids('aria-labelledby'), desc: ids('aria-describedby'),
                   tag: r.tagName, band: r.querySelector('.sq-band').getAttribute('aria-label') }; })()""" % json.dumps(r))
        self.assertEqual(got["label"], ["qa"])
        self.assertEqual(got["desc"][0], "Has work again")
        self.assertTrue(got["desc"][1].startswith("The lead is stopped and 3 tasks are ready"))
        self.assertEqual(got["tag"], "ARTICLE")
        self.assertEqual(got["band"], "Sprint 21: 0 of 3 done, 3 not started")
        self.assertEqual(self.view("qa")["names"], ["Resume squad qa", "Messages with squad qa", "Archive squad qa"])
        self.assertEqual(self.view("plugins")["names"][-2:], ["Stop the lead of squad plugins", "Archive squad plugins"])
        # Tab from the name: task links, then the action, Messages, Archive.
        b.js("document.querySelector('%s .sq-name a').focus(), 1" % r)
        seen = []
        for _ in range(6):
            b.key("Tab")
            seen.append(b.js("(a => a.getAttribute('aria-label') || a.textContent.trim())(document.activeElement)"))
        self.assertEqual(seen, ["QA pass: the board", "QA pass: the CLI", "QA pass: squads", "Resume squad qa",
                                "Messages with squad qa", "Archive squad qa"])
        ring = b.js("getComputedStyle(document.activeElement).outlineStyle")
        self.assertNotEqual(ring, "none")

    def test_5_rows_do_not_move_on_a_state_change(self):
        b = self.squads("demo")
        before = b.js(ROWS)
        conn = db.connect(self.db_path)
        try:
            from pmtool import launch_claim
            claim = launch_claim.claim(conn, "demo", "squad", "mobile")
            self.refresh()
            b.wait("document.querySelector('%s').dataset.state === 'starting'" % (ROW % "mobile"), 10)
            self.assertEqual(b.js(ROWS), before)
            self.assertIn("1 starting", b.js("document.getElementById('squads-summary').textContent"))
            launch_claim.release(conn, claim)
        finally:
            conn.close()
        self.refresh()
        b.wait("document.querySelector('%s').dataset.state === 'not_started'" % (ROW % "mobile"), 10)
        self.assertEqual(b.js(ROWS), before)

    def test_6_a_refusal_is_shown_in_place(self):
        # mobile's project has no checkout the board knows: the start is
        # refused with the CLI's reason, in the row, nothing started.
        b = self.squads("demo")
        self.click(ROW % "mobile" + " .sq-act")
        b.wait("!!document.querySelector('%s .sq-act-note.sq-bad')" % (ROW % "mobile"), 15)
        v = self.view("mobile")
        self.assertRegex(v["note"], r"^[A-Z].+\.")
        self.assertEqual(v["action"], "Start")
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Start squad mobile")
        b.shot("squads-rows-refused")

    def test_7_needs_you_link_keeps_needs_you_on(self):
        # "1 task needs you" sets Needs you before the route changes: it is
        # still on once the squad's board has loaded, and after a poll.
        b = self.squads("demo")
        self.click(ROW % "design" + " .sq-needs")
        b.wait("location.pathname === '/squad/design' && !!document.querySelector('.card[data-id]')", 15)
        time.sleep(0.5)
        on = ("document.getElementById('needs').getAttribute('aria-pressed') === 'true' && "
              "[...document.querySelectorAll('.card[data-id]')].map(c => c.dataset.slug)")
        self.assertEqual(b.js(on), ["de-rev"])
        self.assertIn("d=", b.js("location.search"))
        self.refresh()
        time.sleep(1.0)
        self.assertEqual(b.js(on), ["de-rev"])
        b.js("document.getElementById('needs').click(), 1")   # off again for the next test
        b.wait("document.getElementById('needs').getAttribute('aria-pressed') === 'false'", 5)

    def test_8_stop_confirm_by_keyboard_and_a_poll(self):
        b = self.squads("demo")
        r = ROW % "plugins"
        b.js("document.querySelector('%s .sq-stop').focus(), 1" % r)
        b.key("Enter")
        b.wait("!!document.querySelector('%s .sq-stop-confirm')" % r, 5)
        self.assertEqual(b.js("document.activeElement.textContent"), "Stop the lead of squad plugins?")
        self.assertEqual(b.js("document.querySelector('%s .sq-stop-confirm li').textContent" % r),
                         "It is working on 2 tasks: Plugin settings page and Hook timeouts. Their workers stop "
                         "too, and work they haven't committed is lost.")
        self.assertEqual(b.js("[...document.querySelectorAll('%s .sq-stop-confirm button')].map(x => x.textContent)" % r),
                         ["Cancel", "Stop the lead"])
        self.assertEqual(b.js("document.querySelector('%s .sq-stop').getAttribute('aria-expanded')" % r), "true")
        b.shot("squads-rows-stop-confirm")
        # A poll: the confirm stays open, focus stays in it.
        self.refresh()
        time.sleep(1.0)
        self.assertTrue(b.js("!!document.querySelector('%s .sq-stop-confirm')" % r))
        self.assertTrue(b.js("!!document.activeElement.closest('.sq-stop-confirm')"))
        b.key("Escape")
        b.wait("!document.querySelector('%s .sq-stop-confirm')" % r, 5)
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Stop the lead of squad plugins")

    def test_9_answer_opens_the_thread_at_the_question(self):
        b = self.squads("demo")
        self.click(ROW % "design" + " .sq-act")
        b.wait("document.getElementById('sq-thread').open", 8)
        b.wait("document.activeElement.name === 'sq-q0'", 8)
        b.key("Escape")
        b.wait("!document.getElementById('sq-thread').open", 5)


# ---------------------------------------------------------------- the fake lead

try:
    from tests.test_squad_actions import BoardActionCase
except ImportError:   # pragma: no cover
    BoardActionCase = unittest.TestCase


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadsRowsActionsChromeTest(BoardActionCase):
    """Start, Resume and Stop from a row, against the scripted fake lead."""

    def setUp(self):
        super().setUp()
        c = self.conn()
        db.add_task(c, "demo", "api-1", "Ready one", squad="api")
        self.b = Page(self.addCleanup, self.srv.url)
        self.b.size(1440, 900)

    def page(self):
        b = self.b
        b.open("/squads?project=demo")
        b.wait("!!document.querySelector('%s .sq-card-btn')" % (ROW % "api"), 15)
        return b

    def row_state(self):
        return self.b.js("document.querySelector('%s').dataset.state" % (ROW % "api"))

    def seen(self, states, timeout=30):
        """The row's states over time until it shows the last of `states`."""
        out, end = [], time.monotonic() + timeout
        while time.monotonic() < end:
            s = self.row_state()
            if not out or out[-1] != s:
                out.append(s)
            if s == states[-1]:
                return out
            time.sleep(0.05)
        self.fail("row never showed %s: %s %s %s" % (states[-1], out, self.b.js(VIEW % json.dumps("api")),
                                                      self.board_events()[-2:]))

    def test_start_shows_starting_then_running(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        b = self.page()
        self.assertEqual(self.row_state(), "not_started")
        b.click(*b.center(ROW % "api" + " .sq-act"))
        states = self.seen(["starting", "running"])
        self.assertIn("starting", states)
        b.wait("/^The lead is running/.test(document.querySelector('%s .sq-act-note').textContent)" % (ROW % "api"), 15)
        b.shot("squads-rows-started")
        self.assertEqual(len(self.records()), 1)
        self.finish_lead()

    def test_double_click_starts_one_lead(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        b = self.page()
        x, y = b.center(ROW % "api" + " .sq-act")
        b.click(x, y)
        b.click(x, y)
        self.seen(["running"])
        time.sleep(1.0)
        self.assertEqual(len(self.records()), 1)
        starts = [e for e in self.board_events() if e.get("action") == "start"]
        self.assertEqual(len(starts), 1, starts)
        self.finish_lead()

    def test_stop_then_resume(self):
        self.plan([[{"wait_file": self.flag("go")}], [{"wait_file": self.flag("go2")}]])
        b = self.page()
        b.click(*b.center(ROW % "api" + " .sq-act"))
        self.seen(["running"])
        b.wait("!!document.querySelector('%s .sq-stop')" % (ROW % "api"), 10)
        b.click(*b.center(ROW % "api" + " .sq-stop"))
        b.wait("!!document.querySelector('%s .sq-stop-go')" % (ROW % "api"), 5)
        b.js("document.querySelector('%s .sq-stop-go').focus(), 1" % (ROW % "api"))
        b.key("Enter")
        self.seen(["has_work"], 40)
        self.wait_settled()
        b.wait("document.querySelector('%s .sq-act') && document.querySelector('%s .sq-act').textContent === 'Resume'"
               % (ROW % "api", ROW % "api"), 15)
        b.click(*b.center(ROW % "api" + " .sq-act"))
        b.wait("['Resuming…'].includes(document.querySelector('%s .sq-act') ? document.querySelector('%s .sq-act')"
               ".textContent : '') || document.querySelector('%s').dataset.state === 'running'"
               % (ROW % "api", ROW % "api", ROW % "api"), 10)
        self.seen(["running"])
        self.assertEqual(len(self.records()), 2)
        self.touch("go2")
        self.finish_lead()


if __name__ == "__main__":
    unittest.main()
