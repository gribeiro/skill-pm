"""Real Chrome against a seeded board and a bounded fake saved-job runner."""

from contextlib import closing
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

from pmtool import db, kb, lan_passcode, lan_serve, models, server, skill_runtime, skills, text_mask, triage
from tests import skill_fakes
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests import test_skills_board as definitions

DISCLOSURE = definitions.DISCLOSURE

PAGE = "/skills?project=demo"
CARD = ".skills-card[data-slug='review']"
CONTROL = CARD + " .skill-run-actions button:last-child"
RESULT = CARD + " .skill-result-link"
DETAIL = ".skill-run-detail:not([hidden])"
ANSWER = "#needs-strip .skill-answer-field"
COMMANDS = ("triage accept", "triage add", "kb add", "sprint update", "skill done", "skill ask")


def prepare(conn):
    models.add_model(conn, "fake-review", "anthropic", model_id="fixture", runner="claude")
    models.add_model(conn, "fake-priced", "openai", model_id="fixture", runner="codex",
                     options={"price": {"input": 1, "output": 2}})
    for slug, title in [("review", "Review findings"), ("estimate", "Estimate only"), ("other", "Other job"), ("linked", "Link project records")]:
        skills.add(conn, "demo", {
            "slug": slug, "title": title, "description": "Read project records and summarize the outcome.",
            "instructions": "Review the fixture.", "model": "fake-priced" if slug == "estimate" else "fake-review",
            "commands": list(COMMANDS),
        }, writer=text_mask.USER)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SkillBoardRunsInChrome(unittest.TestCase):
    tap = definitions.SkillBoardDefinitionsInChrome.tap
    focus = definitions.SkillBoardDefinitionsInChrome.focus
    enter_on = definitions.SkillBoardDefinitionsInChrome.enter_on
    assert_focus = definitions.SkillBoardDefinitionsInChrome.assert_focus

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)
        cls.root = Path(cls.b.tmp)
        cls.record = cls.root / "runner.jsonl"
        cls.pids = cls.root / "pids"
        for name in ("claude", "codex"):
            script = cls.root / ("fake-" + name)
            script.write_text(skill_fakes.FAKE % {"python": sys.executable})
            script.chmod(0o700)
        env = patch.dict(os.environ, {
            "PM_DB": str(cls.b.db_path), "PM_HOME": str(cls.root / "pm"),
            "PM_CLAUDE_BIN": str(cls.root / "fake-claude"), "PM_CODEX_BIN": str(cls.root / "fake-codex"),
            "PM_SECRETS": "file", "FAKE_RECORD": str(cls.record), "FAKE_PIDS": str(cls.pids),
            "PM_LAN_LOOPBACK_TEST": "1",
        })
        env.start()
        cls.addClassCleanup(env.stop)
        cls.addClassCleanup(cls.reap)

    @classmethod
    def reap(cls):
        with closing(db.connect(cls.b.db_path)) as conn:
            for project, run in conn.execute("SELECT project, id FROM skill_runs WHERE ended IS NULL").fetchall():
                skill_runtime.stop(conn, project, run)

    def mode(self, mode="done", commands=(), resumed=()):
        def lines(items):
            return "\n".join(json.dumps(["pm", *item]) for item in items)
        self.env = patch.dict(os.environ, FAKE_MODE=mode, FAKE_PM=lines(commands), FAKE_PM2=lines(resumed))
        self.env.start()
        self.addCleanup(self.env.stop)

    def enter(self, width, scheme, path=PAGE, wait_card=True):
        self.b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme},
            {"name": "prefers-reduced-motion", "value": "reduce"},
        ])
        self.b.open(path, rendered=False)
        if wait_card:
            self.wait(CARD + " .skill-run-actions button")
            self.assertEqual(self.b.js("matchMedia('(prefers-color-scheme: dark)').matches"), scheme == "dark")
            self.layout(width)

    def wait(self, selector, value=None):
        expr = "document.querySelector(%r)" % selector
        if value is not None:
            expr += "?.textContent.includes(%r)" % value
        return self.b.wait("!!(" + expr + ")", 25)

    def layout(self, width):
        self.assertEqual(self.b.js("innerWidth"), width)
        self.assertTrue(self.b.js("document.documentElement.scrollWidth === document.documentElement.clientWidth"))

    def screenshot(self, state, width, scheme):
        folder = os.getenv("PM_SKILLS_SHOTS")
        if folder:
            shot(self.b, Path(folder) / ("%s-%s-%s.png" % (state, width, scheme)))

    def start(self, keyboard, control=CONTROL):
        self.b.wait("document.querySelector(%r).getAttribute('aria-disabled') === 'false'" % control, 20)
        self.assertEqual(self.b.js("document.querySelector(%r).textContent" % control), "Run")
        self.assertEqual(self.b.js("document.getElementById(document.querySelector(%r)"
                                   ".getAttribute('aria-describedby')).textContent" % control), DISCLOSURE)
        if keyboard:
            self.enter_on(control)
            self.b.key("Enter")  # a pending or running job must not launch twice
        else:
            self.tap(control)
            self.focus(control)

    def browser_post(self, path, body):
        return self.b.js("""
          import('/core.js').then(({ api }) => api('POST', %s, %s)
            .then(() => ({ok: true}), error => ({status: error.status, ...error.body})))
        """ % (json.dumps(path), json.dumps(body)))

    def latest(self, slug="review"):
        with closing(db.connect(self.b.db_path)) as conn:
            return conn.execute("SELECT r.* FROM skill_runs r JOIN skill_jobs j ON j.id=r.job_id "
                                "WHERE j.slug=? ORDER BY r.id DESC", (slug,)).fetchone()

    def back(self):
        self.b.js("history.back()")

    def test_run_stop_failure_and_question_across_viewports_and_themes(self):
        for width in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(width=width, scheme=scheme):
                    self.exercise(width, scheme)

    def exercise(self, width, scheme):
        self.enter(width, scheme)
        keyboard = scheme == "dark"
        action = self.enter_on if keyboard else self.tap
        old = self.latest()
        mode = "stubborn" if width == 1440 and scheme == "dark" else "sleep"
        with patch.dict(os.environ, FAKE_MODE=mode, FAKE_PM=""):
            self.pids.unlink(missing_ok=True)
            self.start(keyboard)
            self.wait(CARD + " [data-run-state=running]")
            self.assert_focus(CONTROL)
            self.b.wait("document.querySelector(%r).textContent === 'Stop'" % CONTROL)
            until = time.monotonic() + 15
            while not self.pids.exists() or not self.pids.stat().st_size:
                self.assertLess(time.monotonic(), until)
                time.sleep(0.05)
            self.screenshot("running", width, scheme)
            action(CONTROL)
            self.wait(CARD + " [data-run-state=stopped]")
            self.assert_focus(CONTROL)
            pids = [int(pid) for pid in self.pids.read_text().split()]
            self.assertEqual(len(pids), 2 if mode == "stubborn" else 1)
            self.assertFalse(any(skill_fakes.SkillRunCase.alive(self, pid) for pid in pids))
            stopped = self.latest()
            with closing(db.connect(self.b.db_path)) as conn:
                count = conn.execute("SELECT COUNT(*) FROM skill_runs WHERE job_id=? AND id>?",
                                     (stopped["job_id"], old["id"] if old else 0)).fetchone()[0]
            self.assertEqual(count, 1)
        commands = [["triage", "add", "Partial finding", "--detail", "Preserved from the failed run."]]
        with patch.dict(os.environ, FAKE_MODE="fail",
                        FAKE_PM=json.dumps(["pm", *commands[0]])):
            self.start(False)
            self.wait(CARD + " [data-run-state=failed]")
            self.wait(CARD + " .skills-run-attention", "The agent exited with an error.")
            self.wait(CARD + " .skill-card-outcome", "fake runner failed on purpose")
            self.wait(CARD + " .skill-card-outcome", "Cost not known")
            self.wait(CARD + " .skill-card-outcome a", "Triage")
            self.layout(width)
            self.screenshot("failed", width, scheme)
        self.mode(commands=[["skill", "ask", "--text", "Which finding should I include?"]],
                  resumed=[["skill", "done", "--summary", "Included the selected finding."]])
        self.start(keyboard)
        self.wait(CARD + " [data-run-state=waiting]")
        waiting = self.latest()
        action(CARD + " .skill-run-actions button:first-of-type")
        self.wait(ANSWER)
        self.assert_focus(ANSWER)
        self.assertEqual(self.b.js("document.querySelector(%r).labels[0].textContent" % ANSWER), "Your answer")
        self.assertFalse(self.b.js("!!document.querySelector('.needs-row[data-key^=\"skill:\"] + .needs-line .needs-choice')"))
        if width == 390 and scheme == "light":
            self.b.cdp.call("Input.insertText", text="\u00e9" * 16_000 + "x")
            action(".skill-answer .needs-send")
            self.wait(".skill-answer .field-error:not([hidden])",
                      "Enter an answer from 1 to 32,000 UTF-8 bytes.")
            self.assert_focus(ANSWER)
            self.b.js("document.querySelector(%r).select()" % ANSWER)
        self.b.cdp.call("Input.insertText", text="Include the search finding.")
        self.b.key("Enter")
        self.b.cdp.call("Input.insertText", text="Keep <b>both details</b>.")
        answer = "Include the search finding.\nKeep <b>both details</b>."
        self.assertEqual(self.b.js("document.querySelector(%r).value" % ANSWER), answer)
        self.screenshot("multiline-answer", width, scheme)
        action(".skill-answer .needs-send")
        self.b.wait("!document.querySelector('.skill-answer')", 25)
        if width == 390 and scheme == "light":
            stale = self.browser_post("/api/needs/demo/answer", {
                "key": "skill:%s" % waiting["id"], "seen": {"ask_id": json.loads(waiting["question_json"])["ask_id"]},
                "answers": [{"selected": [], "other": "Try twice."}],
            })
            self.assertEqual(stale, {"status": 409, "error": "This question has changed.", "stale": True})
        self.back()
        self.wait(CARD + " [data-run-state=succeeded]")
        self.wait(CARD + " .skill-card-outcome", "Included the selected finding.")
        self.wait(CARD + " .skill-run-cost", "Runner reported $0.0246")
        self.assertEqual(self.latest()["id"], waiting["id"])
        self.assertEqual(self.latest()["segment"], 2)
        self.screenshot("result-card", width, scheme)
        action(RESULT)
        answer_display = DETAIL + " .skill-run-text:has(+ h4:last-of-type)"
        self.wait(answer_display, answer)
        self.assertEqual(self.b.js("document.querySelector(%r).textContent" %
                                   answer_display), answer)
        self.assertEqual(self.b.js("getComputedStyle(document.querySelector(%r)).whiteSpace" %
                                   answer_display), "pre-wrap")
        self.layout(width)
        self.screenshot("result", width, scheme)
        self.back()
        self.b.wait("!location.hash")
        self.assert_focus(RESULT)

    def test_references_deleted_history_and_a_second_run_while_detail_is_open(self):
        card = ".skills-card[data-slug=linked]"
        with closing(db.connect(self.b.db_path)) as conn:
            first = triage.add_item(conn, "demo", "Search finding", "A reproducible finding.", source="pm")
            triage.add_item(conn, "demo", "Unrelated", "This must never render as a result link.", source="pm")
            job = skills.show(conn, "demo", "linked")["job"]
            snapshot = json.dumps({"slug": "linked", "title": "Earlier run",
                                   "model": "fake-review", "max_minutes": 10})
            now = db.now()
            with db.write_tx(conn):
                conn.executemany(
                    "INSERT INTO skill_runs (project, job_id, job_revision, snapshot_json,"
                    " state, started, updated, ended) VALUES ('demo', ?, ?, ?, 'succeeded', ?, ?, ?)",
                    [(job["id"], job["revision"], snapshot, now, now, now)] * 21)
        self.mode(commands=[
            ["triage", "accept", str(first["id"])],
            ["kb", "add", "run-notes", "Run notes", "--summary", "Recorded"],
            ["sprint", "update", "on-track", "--body", "Published progress from the fake."],
            ["skill", "done", "--summary", "Updated project records.", "--detail", "<b>Plain result</b>"],
        ])
        self.enter(1440, "light")
        self.start(False, card + " .skill-run-actions button:last-child")
        self.wait(card + " [data-run-state=succeeded]")
        self.wait(card + " .skill-card-outcome", "Updated project records.")
        self.tap(card + " .skills-card-actions")
        self.tap(card + " [role=menuitem]:nth-child(3)")
        self.wait(".skill-history-row:first-child", "Link project records")
        self.assertEqual(self.b.js("document.querySelector('.skills-history select').value"), "linked")
        self.tap(".skills-history > .skills-history-head button")
        self.assert_focus(card + " .skills-card-actions")
        self.tap(card + " .skill-result-link")
        self.wait(DETAIL + " .skill-run-detail-body", "<b>Plain result</b>")
        self.assertFalse(self.b.js("!!document.querySelector('.skill-run-detail-body b')"))
        run = self.latest("linked")["id"]
        self.assertEqual(self.b.js("document.querySelectorAll('.skill-run-detail .skill-run-changes li').length"), 4)
        self.tap(DETAIL + " .skill-run-changes button")
        self.wait("#detail[open] #detail-title", "Search finding")
        self.b.key("Escape")
        self.assert_focus(DETAIL + " .skill-run-changes button")
        self.tap(DETAIL + " a[href*='#entry=']")
        self.b.wait("location.pathname === '/kb' && location.hash === '#entry=run-notes'")
        self.back()
        self.wait(DETAIL + " a[href*='#item=']")
        self.tap(DETAIL + " a[href*='#item=']")
        self.wait("#triage-pane", "Search finding")
        self.wait(".triage-filters [data-filter=accepted][aria-pressed=true]")
        self.back()
        self.wait(DETAIL + " a[href*='#update=']")
        self.tap(DETAIL + " a[href*='#update=']")
        self.wait(".su-item", "Published progress from the fake.")
        self.back()
        self.wait(DETAIL + " a[href*='#entry=']")
        self.b.open(PAGE + "#run=" + str(run), rendered=False)
        self.wait(DETAIL + " .skill-run-detail-body", "Updated project records.")
        with closing(db.connect(self.b.db_path)) as conn:
            job = skills.show(conn, "demo", "estimate")["job"]
            with patch.dict(os.environ, FAKE_PM=json.dumps(["pm", "skill", "done", "--summary", "Estimated work."])):
                newer = skill_runtime.start(conn, "demo", "estimate", job["revision"])
        self.b.wait("location.hash === '#run=%s'" % run)
        self.wait(DETAIL + " .skill-run-detail-body", "Updated project records.")
        self.wait(".skills-card[data-slug=estimate] [data-run-state=succeeded]")
        with closing(db.connect(self.b.db_path)) as conn:
            kb.remove_entry(conn, "demo", "run-notes", writer=text_mask.USER)
        self.wait(DETAIL + " .skill-run-changes", "Knowledge run-notes (created) Unavailable")
        self.assertFalse(self.b.js("!!document.querySelector('.skill-run-detail a[href*=entry]')"))
        with closing(db.connect(self.b.db_path)) as conn:
            job = skills.show(conn, "demo", "linked")["job"]
            skills.delete(conn, "demo", "linked", job["revision"])
        self.b.open(PAGE, rendered=False)
        self.wait("#skills-history-button")
        self.b.wait("document.querySelector('#skills-history-button').getAttribute('aria-disabled') === 'false'")
        self.tap("#skills-history-button")
        self.wait(".skill-history-row:first-child", "Estimate only")
        self.wait(".skill-history-row:first-child", "Estimated $0.0011")
        self.assertIn("#run=" + str(newer["id"]), self.b.js("document.querySelector('.skill-history-row a').href"))
        self.b.wait("[...document.querySelectorAll('.skill-history-row')].some(n => n.textContent.includes('Link project records'))")
        self.assertFalse(self.b.js("!!document.querySelector('.skills-history select option[value=linked]')"))
        self.tap(".skills-history-filters input")
        self.wait(".skills-history select option[value=linked]", "(deleted)")
        history_result = ".skill-history-row a[href$='#run=%s']" % run
        self.tap(history_result)
        self.wait(DETAIL + " .skill-run-detail-body", "Updated project records.")
        self.back()
        self.b.wait("!location.hash")
        self.assert_focus(history_result)
        self.assertEqual(self.b.js("document.querySelectorAll('.skill-history-row').length"), 20)
        self.enter_on(".skill-history-rows + button")
        self.b.wait("document.querySelectorAll('.skill-history-row').length > 20")
        self.assertTrue(self.b.js("document.activeElement.matches('.skill-history-row:last-child a')"))

    def test_network_view_can_read_but_cannot_run_stop_or_answer(self):
        self.mode(commands=[["skill", "ask", "--text", "Which source?"]])
        with closing(db.connect(self.b.db_path)) as conn:
            job = skills.show(conn, "demo", "other")["job"]
            run = skill_runtime.start(conn, "demo", "other", job["revision"])
        self.enter(390, "light")
        other = ".skills-card[data-slug=other]"
        self.wait(other + " [data-run-state=waiting]")

        passcode = "temporary-skill-board-test"
        lan_passcode.store(passcode, db.now())
        localhost = server.BoardServer("127.0.0.1", 0, db_path=self.b.db_path)
        localhost.quiet = True
        self.addCleanup(localhost.server_close)
        lan = lan_serve.Lan("127.0.0.1", 0, ["board.test"])
        lan_serve.attach(localhost, lan, signals=False)
        self.addCleanup(lan_serve.stop, localhost)
        self.b.cdp.navigate("http://127.0.0.1:%s/login" % lan.port)
        self.focus("#passcode")
        self.b.cdp.call("Input.insertText", text=passcode)
        self.b.key("Enter")
        self.b.wait("location.pathname === '/'", 20)
        self.b.cdp.navigate("http://127.0.0.1:%s%s" % (lan.port, PAGE))
        self.wait(other + " [data-run-state=waiting]")
        self.wait(other + " .skill-result-link:not([hidden])")
        self.assertFalse(self.b.js("!!document.querySelector('.skill-run-actions button:not([hidden])')"))
        waiting = self.latest("other")
        answer = {"key": "skill:%s" % run["id"],
                  "seen": {"ask_id": json.loads(waiting["question_json"])["ask_id"]},
                  "answers": [{"selected": [], "other": "Remote answer"}]}
        for path, body in [
            ("/api/skills/demo/jobs/estimate/run", {"revision": 1}),
            ("/api/skills/demo/runs/%s/stop" % run["id"], {}),
            ("/api/needs/demo/answer", answer),
        ]:
            self.assertEqual(self.browser_post(path, body), {
                "status": 403, "error": "Use the board on this computer to change or run saved jobs.",
            })
        self.b.cdp.navigate("http://127.0.0.1:%s/?project=demo" % lan.port)
        needs = "#needs-strip .needs-row[data-id='skill:%s']" % run["id"]
        self.wait(needs)
        if self.b.js("document.querySelector(%r).closest('li').hidden" % needs):
            self.tap("#needs-strip .needs-more")
        self.tap(needs)
        self.wait(".skill-answer", "Use the board on this computer")
        self.assertFalse(self.b.js("!!document.querySelector('.skill-answer textarea, .skill-answer button')"))
        self.assertEqual(self.latest("other")["state"], "waiting")
        with closing(db.connect(self.b.db_path)) as conn:
            skill_runtime.stop(conn, "demo", run["id"])
