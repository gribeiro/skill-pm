"""A squad's page head (squad-page-head; docs/design/squads.md sections 9,
4.2, 6, 7 and 14): on /squad/<name> the crumb gets the lead's state as a
badge and the squad row's action group (squad-lead-actions.js, the same
component as on the Squads list), and the lead panel under the goal says
since when, the state's sentence and the facts line; the Stop and Archive
confirms open in the panel. The board below is unchanged.

- Static: the module reuses the list's words, actions and sentence parts
  (nothing copied), the stylesheet, the crumb's Messages button without
  the "Question for you" badge.
- node: squad-state.js's panelSince() and facts().
- Chrome (PM_BROWSER_TESTS=1), on the store of tests/squads_rows_seed.py
  (one squad per state, the server's own states with fake leads): every
  state at 1440 light and dark and at 1024; the head's height; no overflow
  at 390; names and Tab order; a poll moves nothing; the Stop confirm by
  keyboard; Answer opens the thread at the question; a refusal in place;
  a never-run and an archived squad. Then against the scripted fake lead
  (PM_CLAUDE_BIN): Start from the head shows Starting then Running, a
  double click starts one lead, Stop then Resume. PM_SHOTS_DIR=<dir> keeps
  the screenshots. No real claude is started.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pmtool import db
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_list_rows import NO_OVERFLOW, Page, _SeededChrome

read = board_files.read
NODE = shutil.which("node")
MODULE = "squad-page-head.js"
CSS = "css/877-squad-page-head.css"


class SquadPageHeadModuleTest(unittest.TestCase):
    def test_shape_and_reuse(self):
        js = read(MODULE)
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertIn(MODULE, board_files.MODULES)
        # The same component as the row: the words, the actions, the
        # sentence's nodes and Archive come from the list's modules.
        for imp in ('import { facts, leadView, panelSince } from "/squad-state.js";',
                    'import { paintActions } from "/squad-lead-actions.js";',
                    'import { archiveFoot } from "/squad-archive.js";',
                    'import { sayParts } from "/squads.js";',
                    'import { questionFor } from "/squad-thread-data.js";'):
            self.assertIn(imp, js)
        for copied in ("api(", "/api/", '"Resume"', '"Start"', '"Stop the lead', "Starting…"):
            self.assertNotIn(copied, js)
        self.assertIn("export function sayParts", read("squads.js"))
        self.assertIn("export function archiveFoot", read("squad-archive.js"))
        # The Stop confirm opens where the caller says (the head's panel).
        self.assertIn("conf.open(stop, p.conf)", read("squad-lead-actions.js"))

    def test_messages_button_has_no_question_badge(self):
        entry = read("squad-thread-entry.js")
        self.assertNotIn("Question for you", entry)
        self.assertNotIn("asks you a question\" :", entry)
        self.assertIn("ui.paintSquadHead", entry)

    def test_stylesheet(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        self.assertLess(int(CSS.split("/")[1][:3]), 900)
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))
        for sel in (".sq-head-panel", "#crumb .sq-head-acts", '[data-act="you"]', "@media (max-width: 640px)"):
            self.assertIn(sel, css)


# ---------------------------------------------------------------- node

RUN = r"""
import * as S from "./squad-state.mjs";
const now = Date.parse("2026-11-30T10:00:00Z");
const v = (key, since) => ({ key, since });
const out = {};
out.since = ["waiting", "running", "unknown", "unreachable", "not_started", "starting", "stopping", "waking",
             "archived", "has_work", "ended_early", "stopped"].map(k => S.panelSince(v(k, k === "not_started" ? "" :
             (["waiting", "running", "unknown"].includes(k) ? "for 25 min" : "2 days ago"))));
out.since.push(S.panelSince(v("stopped", "")));
const spend = { cost_usd: 251.4, runs: 14, sessions: 3, turns: 4210, denials: 2, denied: ["rm", "curl"],
                run_cost_usd: 4.1, budget: 30 };
const row = (extra) => Object.assign({ last_active: "2026-11-28T10:00:00Z", spend, lead_controls: { budget: 30 } }, extra);
const texts = list => list.map(f => f.text);
out.stopped = S.facts(row(), "has_work", now);
out.running = texts(S.facts(row({ last_active: "2026-11-30T09:59:40Z", lead_controls: { budget: 20 } }), "running", now));
out.nobudget = texts(S.facts(row({ lead_controls: { budget: null }, spend: Object.assign({}, spend, { budget: null, denials: 0 }) }), "stopped", now));
out.runningfree = texts(S.facts(row({ lead_controls: { budget: null }, spend: Object.assign({}, spend, { budget: null }) }), "running", now));
out.never = S.facts({ last_active: null, spend: null, lead_controls: {} }, "not_started", now);
out.one = texts(S.facts(row({ spend: { cost_usd: 3.2, runs: 1, turns: 1, denials: 1, denied: [] }, lead_controls: { budget: 12.5 } }), "error", now));
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SquadPageHeadWordsTest(unittest.TestCase):
    """squad-state.js in node: the lead panel's since and facts."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        for name, text in (("squad-state.mjs", read("squad-state.js")), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], cwd=tmp, capture_output=True, text=True,
                             timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_panel_since(self):
        self.assertEqual(self.out["since"], [
            "waiting for 25 min", "running for 25 min", "not checked for 25 min", "couldn't be woken 2 days ago",
            "never run", "", "", "", "", "stopped 2 days ago", "stopped 2 days ago", "stopped 2 days ago",
            "stopped"])

    def test_facts(self):
        o = self.out
        self.assertEqual([f["text"] for f in o["stopped"]],
                         ["Last active 2 days ago", "$251.40 so far over 14 runs", "4,210 turns", "budget $30 a run",
                          "2 commands refused"])
        self.assertEqual(o["stopped"][-1]["title"], "Refused: rm, curl")
        self.assertEqual(o["running"], ["Last active just now", "$251.40 so far over 14 runs", "4,210 turns",
                                        "this run $4.10 of its $20.00 budget", "2 commands refused"])
        self.assertEqual(o["nobudget"], ["Last active 2 days ago", "$251.40 so far over 14 runs", "4,210 turns"])
        self.assertEqual(o["runningfree"][3], "this run $4.10 so far")
        self.assertEqual(o["never"], [])
        self.assertEqual(o["one"], ["Last active 2 days ago", "$3.20 so far over 1 run", "1 turn",
                                    "budget $12.50 a run", "1 command refused"])


# ---------------------------------------------------------------- Chrome

HEAD = r"""(() => { const c = document.getElementById('crumb'), p = document.getElementById('sq-head-panel');
  const t = n => n ? n.textContent.replace(/\s+/g, ' ').trim() : null;
  const acts = c.querySelector('.sq-head-acts'), w = document.getElementById('sq-head-word');
  const bs = acts ? [...acts.querySelectorAll(':scope > button')] : [];
  const act = acts && acts.querySelector(':scope > .sq-act');
  const strip = document.getElementById('sprint-strip');
  return { word: w && !w.hidden ? t(w) : null, tone: w && w.dataset.tone, shown: !!p && !p.hidden,
    state: p && p.dataset.state, rule: (p && p.dataset.act) || '', since: p && t(p.querySelector('.sq-head-since')),
    say: p && t(p.querySelector('.sq-say')), facts: p && t(p.querySelector('.sq-head-facts')),
    quote: p && t(p.querySelector('.sq-say q')), status: t(document.getElementById('crumb-status')),
    statusShown: getComputedStyle(document.getElementById('crumb-status')).display !== 'none',
    buttons: bs.map(b => b.innerText.replace(/\s+/g, ' ').trim()),
    names: bs.map(b => b.getAttribute('aria-label') || b.textContent),
    action: act ? act.textContent : null, primary: !!(act && act.classList.contains('primary')),
    disabled: act ? act.getAttribute('aria-disabled') : null,
    cap: p && t(p.querySelector('.sq-cap')), note: p && t(p.querySelector('.sq-act-note')),
    bad: !!(p && p.querySelector('.sq-act-note.sq-bad')),
    head: Math.round((strip && !strip.hidden ? strip.getBoundingClientRect().top : p.getBoundingClientRect().bottom)
                     - c.getBoundingClientRect().top),
    panel: p && !p.hidden ? Math.round(p.getBoundingClientRect().height) : 0,
    cards: document.querySelectorAll('#board .card').length }; })()"""


class _HeadChrome(_SeededChrome):
    def page(self, name, project="demo", w=1440, h=900, scheme="light"):
        b = self.b
        b.size(w, h)
        b.media(scheme)
        b.open("/squad/%s?project=%s" % (name, project))
        b.wait("!!document.getElementById('sq-head-panel') && !document.getElementById('sq-head-panel').hidden"
               " && !!document.querySelector('#crumb .sq-head-acts .sq-crumb-btn')", 15)
        if (project, name) == ("demo", "design"):
            b.wait("document.getElementById('sq-head-panel').dataset.state === 'waiting'", 10)
        time.sleep(0.3)
        return b

    def head(self):
        return self.b.js(HEAD)

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))


ACT = "#crumb .sq-head-acts > .sq-act"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadPageHeadSeededChromeTest(_HeadChrome):
    def test_1_every_state(self):
        heights = {}
        for project in ("demo", "every"):
            for name, (key, word, action) in sorted(self.srs.EXPECT[project].items()):
                for w, scheme in ((1440, "light"), (1440, "dark"), (1024, "light")):
                    with self.subTest(squad=name, w=w, scheme=scheme):
                        self.page(name, project, w, 900, scheme)
                        v = self.head()
                        self.assertTrue(v["shown"], name)
                        self.assertEqual((v["state"], v["word"], v["action"]), (key, word, action), (name, v))
                        self.assertFalse(v["statusShown"], name)   # the old Idle/Running/Stopped pill
                        self.assertTrue(v["say"], name)
                        rest = [x for x in v["buttons"] if x != action]
                        self.assertEqual(rest[0].split(" ")[0], "Messages", (name, v["buttons"]))
                        self.assertEqual(rest[-1], "Archive", (name, v["buttons"]))
                        self.assertEqual("Stop" in rest, key == "running", (name, v["buttons"]))
                        self.assertGreater(v["cards"], -1)
                        self.assertTrue(self.b.js(NO_OVERFLOW), (name, w))
                        heights[(name, w)] = v["head"]
                        self.b.shot("squad-head-%s-%d-%s" % (name, w, scheme))
        # The head must not push the board far down (the panel's own
        # height and the crumb to the sprint strip, at 1440 and 1024).
        for (name, w), px in heights.items():
            self.assertLess(px, 320, (name, w, px))
        print("\nsquad page head heights (crumb top to sprint strip):",
              json.dumps({"%s@%d" % k: v for k, v in sorted(heights.items())}))

    def test_2_words_per_state(self):
        d = self.page("design").js(HEAD)
        self.assertEqual(d["rule"], "you")
        self.assertTrue(d["primary"])
        self.assertEqual(d["quote"], "Rows or cards for the Squads list?")
        self.assertEqual(d["since"], "waiting for 2 h")
        self.assertEqual(d["buttons"], ["Answer", "Messages 1 new", "Archive"])   # no "Question for you"
        self.assertIn("$38.20 so far over 1 run", d["facts"])
        q = self.page("qa").js(HEAD)
        self.assertEqual((q["rule"], q["since"]), ("amber", "stopped 2 days ago"))
        self.assertTrue(q["say"].startswith("The lead is stopped and 3 tasks are ready: QA pass: the board"), q)
        self.assertEqual(q["names"], ["Resume squad qa", "Messages with squad qa", "Archive squad qa"])
        self.assertIn("Last active 2 days ago", q["facts"])
        self.assertIn("$251.40 so far", q["facts"])
        p = self.page("plugins").js(HEAD)
        self.assertEqual(p["word"], "Running")
        self.assertTrue(p["since"].startswith("running for"), p)
        self.assertEqual(p["say"], "Working on Plugin settings page and Hook timeouts.")
        self.assertEqual(p["names"][-2:], ["Stop the lead of squad plugins", "Archive squad plugins"])
        t = self.page("theory").js(HEAD)
        self.assertEqual((t["word"], t["rule"], t["action"]), ("Stopped", "", None))
        self.assertEqual(t["buttons"], ["Messages", "Archive"])
        # Never run: "never run", Start (not primary), no facts line.
        m = self.page("mobile").js(HEAD)
        self.assertEqual((m["since"], m["action"], m["primary"], m["facts"]), ("never run", "Start", False, ""))
        self.assertIn("The lead has never run.", m["say"])
        self.assertIn("last known: running", self.page("docs").js(HEAD)["say"])
        self.assertIn("pm squad resume turns --max-turns 800", self.page("turns", "every").js(HEAD)["cap"])
        self.assertIn("pm squad resume money --budget USD", self.page("money", "every").js(HEAD)["cap"])

    def test_3_heights_and_no_overflow_at_390(self):
        for name in ("plugins", "theory", "qa", "design"):
            for w, touch in ((390, True), (1024, False), (1440, False)):
                with self.subTest(squad=name, w=w):
                    self.page(name)
                    self.b.size(w, 900, touch)
                    time.sleep(0.3)
                    self.assertTrue(self.b.js(NO_OVERFLOW), (name, w))
                    if w == 390:
                        self.b.shot("squad-head-%s-390" % name)

    def test_4_names_and_keyboard_order(self):
        b = self.page("qa")
        got = b.js("""(() => { const p = document.getElementById('sq-head-panel');
          const ids = s => (p.getAttribute(s) || '').split(' ').map(i => document.getElementById(i).textContent.trim());
          return { label: ids('aria-labelledby'), desc: ids('aria-describedby'),
                   group: document.querySelector('#crumb .sq-head-acts').getAttribute('aria-label') }; })()""")
        self.assertEqual(got["label"], ["Lead"])
        self.assertEqual(got["desc"][0], "Has work again")
        self.assertEqual(got["group"], "Actions for squad qa")
        # Tab from "Squads": the actions in the crumb, then the panel's
        # type (its top line, squads-page-type) and task links.
        b.js("document.querySelector('#crumb a').focus(), 1")
        seen = []
        for _ in range(7):
            b.key("Tab")
            seen.append(b.js("(a => a.getAttribute('aria-label') || a.textContent.trim())(document.activeElement)"))
        self.assertEqual(seen, ["Resume squad qa", "Messages with squad qa", "Archive squad qa", "Type build \u25B8",
                                "QA pass: the board", "QA pass: the CLI", "QA pass: squads"])

    def test_5_a_poll_moves_nothing(self):
        b = self.page("plugins")
        sel = "#crumb .sq-head-acts > .sq-stop"
        before = b.js("JSON.stringify(document.querySelector(%s).getBoundingClientRect())" % json.dumps(sel))
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        for _ in range(3):
            self.refresh()
            time.sleep(0.6)
            self.assertEqual(b.js("JSON.stringify(document.querySelector(%s).getBoundingClientRect())"
                                  % json.dumps(sel)), before)
            self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"),
                             "Stop the lead of squad plugins")

    def test_6_stop_confirm_by_keyboard(self):
        b = self.page("plugins")
        b.js("document.querySelector('#crumb .sq-stop').focus(), 1")
        b.key("Enter")
        b.wait("!!document.querySelector('#sq-head-panel .sq-stop-confirm')", 5)
        self.assertEqual(b.js("document.activeElement.textContent"), "Stop the lead of squad plugins?")
        self.assertIn("It is working on 2 tasks: Plugin settings page and Hook timeouts.",
                      b.js("document.querySelector('#sq-head-panel .sq-stop-confirm li').textContent"))
        self.assertEqual(b.js("[...document.querySelectorAll('#sq-head-panel .sq-stop-confirm button')]"
                              ".map(x => x.textContent)"), ["Cancel", "Stop the lead"])
        self.assertEqual(b.js("document.querySelector('#crumb .sq-stop').getAttribute('aria-expanded')"), "true")
        self.assertTrue(b.js(NO_OVERFLOW))
        b.shot("squad-head-stop-confirm")
        self.refresh()
        time.sleep(1.0)
        self.assertTrue(b.js("!!document.activeElement.closest('#sq-head-panel .sq-stop-confirm')"))
        b.key("Escape")
        b.wait("!document.querySelector('#sq-head-panel .sq-stop-confirm')", 5)
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Stop the lead of squad plugins")
        # The archive confirm opens in the panel too.
        self.click("#crumb .sq-head-acts > .sq-arch-btn")
        b.wait("!!document.querySelector('#sq-head-panel .sq-arch-confirm:not([hidden])')", 8)
        b.shot("squad-head-archive-confirm")
        b.key("Escape")
        b.wait("!document.querySelector('#sq-head-panel .sq-arch-confirm:not([hidden])')", 5)

    def test_7_answer_opens_the_thread_at_the_question(self):
        b = self.page("design")
        self.click(ACT)
        b.wait("document.getElementById('sq-thread').open", 8)
        b.wait("document.activeElement.name === 'sq-q0'", 8)
        b.key("Escape")
        b.wait("!document.getElementById('sq-thread').open", 5)
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Answer squad design")

    def test_8_a_refusal_is_shown_in_place(self):
        # mobile's project has no checkout the board knows: refused in place.
        b = self.page("mobile")
        self.click(ACT)
        b.wait("!!document.querySelector('#sq-head-panel .sq-act-note.sq-bad')", 15)
        v = self.head()
        self.assertRegex(v["note"], r"^[A-Z].+\.")
        self.assertEqual(v["action"], "Start")
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Start squad mobile")
        b.shot("squad-head-refused")

    def test_9_archived_squad_keeps_its_banner(self):
        b = self.b
        b.size(1440, 900)
        b.open("/squad/spike?project=demo")
        b.wait("document.getElementById('sq-arch-banner') && !document.getElementById('sq-arch-banner').hidden", 15)
        time.sleep(0.5)
        v = self.head()
        self.assertFalse(v["shown"])
        self.assertIsNone(v["word"])
        self.assertTrue(v["statusShown"])
        self.assertEqual(v["status"], "Archived")
        self.assertTrue(b.js("!!document.querySelector('#crumb > .sq-crumb-btn')"))
        b.shot("squad-head-archived")
        # Back to a live squad: the head again, Messages in its group.
        self.page("qa")
        self.assertEqual(self.head()["buttons"], ["Resume", "Messages", "Archive"])


# ---------------------------------------------------------------- the fake lead

try:
    from tests.test_squad_actions import BoardActionCase
except ImportError:   # pragma: no cover
    BoardActionCase = unittest.TestCase


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadPageHeadActionsChromeTest(BoardActionCase):
    """Start, Stop and Resume from the head, against the scripted fake lead."""

    def setUp(self):
        super().setUp()
        db.add_task(self.conn(), "demo", "api-1", "Ready one", squad="api")
        self.b = Page(self.addCleanup, self.srv.url)
        self.b.size(1440, 900)

    def page(self):
        b = self.b
        b.open("/squad/api?project=demo")
        b.wait("!!document.querySelector('#crumb .sq-head-acts .sq-crumb-btn') && "
               "!!document.getElementById('sq-head-panel').dataset.state", 15)
        return b

    def head_state(self):
        return self.b.js("document.getElementById('sq-head-panel').dataset.state")

    def seen(self, states, timeout=30):
        out, end = [], time.monotonic() + timeout
        while time.monotonic() < end:
            s = self.head_state()
            if not out or out[-1] != s:
                out.append(s)
            if s == states[-1]:
                return out
            time.sleep(0.05)
        self.fail("the head never showed %s: %s %s" % (states[-1], out, self.b.js(HEAD)))

    def test_start_shows_starting_then_running(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        b = self.page()
        self.assertEqual(self.head_state(), "not_started")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(ACT))
        b.key("Enter")
        b.wait("(a => a && (a.textContent === 'Starting…' && a.getAttribute('aria-disabled') === 'true'))"
               "(document.querySelector(%s)) || document.getElementById('sq-head-panel').dataset.state !== "
               "'not_started'" % json.dumps(ACT), 10)
        states = self.seen(["starting", "running"])
        self.assertIn("starting", states)
        b.wait("/^The lead is running/.test((document.querySelector('#sq-head-panel .sq-act-note') || {}).textContent"
               " || '')", 15)
        # The action went away with the state: focus is on Messages, not the page.
        self.assertEqual(b.js("document.activeElement.classList.contains('sq-crumb-btn')"), True)
        b.shot("squad-head-started")
        self.assertEqual(len(self.records()), 1)
        self.finish_lead()

    def test_double_click_starts_one_lead(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        b = self.page()
        x, y = b.center(ACT)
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
        b.click(*b.center(ACT))
        self.seen(["running"])
        b.wait("!!document.querySelector('#crumb .sq-stop')", 10)
        b.click(*b.center("#crumb .sq-stop"))
        b.wait("!!document.querySelector('#sq-head-panel .sq-stop-go')", 5)
        b.js("document.querySelector('#sq-head-panel .sq-stop-go').focus(), 1")
        b.key("Enter")
        self.seen(["has_work"], 40)
        self.wait_settled()
        b.wait("(a => a && a.textContent === 'Resume')(document.querySelector(%s))" % json.dumps(ACT), 15)
        b.click(*b.center(ACT))
        b.wait("(document.querySelector(%s) || {}).textContent === 'Resuming…' || "
               "document.getElementById('sq-head-panel').dataset.state === 'running'" % json.dumps(ACT), 10)
        self.seen(["running"])
        self.assertEqual(len(self.records()), 2)
        self.touch("go2")
        self.finish_lead()


if __name__ == "__main__":
    unittest.main()
