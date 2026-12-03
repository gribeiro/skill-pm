"""Exercise the Skill board's schedule controls with real Chrome and fake runners."""

from contextlib import closing
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from pmtool import db, lan_passcode, lan_serve, models, server, skill_runtime, skills, text_mask, triage
from pmtool import skill_schedule_tick as engine, skill_schedules as schedules
from tests import skill_fakes, test_skills_board as inputs
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot

PAGE = "/skills?project=demo"
ROW = ".skill-schedule-row"
ATTEMPT = ".skill-schedule-attempt-label"
GLOBAL = ".skill-scheduler-controls button"
DIALOG = "dialog.skill-schedule-dialog[open]"
INTERVAL = {"kind": "interval", "hours": 4}
PREFLIGHT = "Could not start. The selected runner is not installed on this computer."


def add(conn, slug, title, project="demo", rule=None):
    job = skills.add(conn, project, {
        "slug": slug, "title": title, "model": "fixture", "budget_cents": 100,
        "instructions": "Review the fixture.", "commands": ["skill done"],
    }, writer=text_mask.USER)["job"]
    if rule:
        schedules.set_rule(conn, project, slug, {"revision": 0, "job_revision": 1, "rule": rule})
    return job


def resume(conn, slug, project="demo"):
    job = skills.show(conn, project, slug)["job"]
    return schedules.resume(conn, project, slug, {
        "revision": job["schedule_revision"], "job_revision": job["revision"],
    })["schedule"]


def prepare(conn):
    db.upsert_project(conn, "other", goal="Another project")
    models.add_model(conn, "fixture", "anthropic", model_id="fixture", runner="claude")
    with patch.object(schedules, "now", return_value=schedules.now() - 720 * 3600):
        add(conn, "failing", "Check failed imports", rule={"kind": "interval", "hours": 1})
        resume(conn, "failing")
    with patch.dict(os.environ, PM_CLAUDE_BIN="/nonexistent/claude"):
        for offset in (3, 2, 1):
            engine.tick(conn, when=schedules.now() - offset * 3600)

    add(conn, "clock", "Summarize the project",
        rule={"kind": "daily", "time": "09:00", "zone": "America/Sao_Paulo"})
    resume(conn, "clock")
    add(conn, "paused", "Check new milestones", rule=INTERVAL)
    add(conn, "changed", "Review project records", rule={"kind": "event", "event": "sprint_close"})
    resume(conn, "changed")
    skills.edit(conn, "demo", "changed", {"revision": 1, "changes": {"description": "Updated scope."}},
                writer=text_mask.USER)
    pending = add(conn, "skipped", "Check incoming triage", rule={"kind": "event", "event": "triage_add"})
    resume(conn, "skipped")
    # Older fixture attempts make the cursor and focus restoration testable.
    old = schedules.now() - 7 * 86400
    with db.write_tx(conn):
        for offset in range(1, 21):
            conn.execute(
                "INSERT INTO skill_schedule_attempts "
                "(job_id,schedule_revision,schedule_generation,source,due_utc,observed,outcome,reason) "
                "VALUES (?,1,1,'clock',?,?,'skipped','user_skip')",
                (pending["id"], old + offset * 3600, old + offset * 3600),
            )
    add(conn, "editable", "Edit schedule on this job")
    add(conn, "secondary", "Other project's schedule", "other", INTERVAL)
    resume(conn, "secondary", "other")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SkillScheduleBoardInChrome(unittest.TestCase):
    key = inputs.SkillBoardDefinitionsInChrome.key
    tap = inputs.SkillBoardDefinitionsInChrome.tap
    focus = inputs.SkillBoardDefinitionsInChrome.focus
    enter_on = inputs.SkillBoardDefinitionsInChrome.enter_on
    assert_focus = inputs.SkillBoardDefinitionsInChrome.assert_focus
    confirm_width = inputs.SkillBoardDefinitionsInChrome.confirm_width

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)
        root = Path(cls.b.tmp)
        fake = root / "fake-claude"
        fake.write_text(skill_fakes.FAKE % {"python": sys.executable})
        fake.chmod(0o700)
        cls.record = root / "runner.jsonl"
        env = patch.dict(os.environ, {
            "PM_DB": str(cls.b.db_path), "PM_HOME": str(root / "pm"),
            "PM_CLAUDE_BIN": str(fake), "PM_CODEX_BIN": "/nonexistent/codex",
            "PM_SECRETS": "file", "PM_LAN_LOOPBACK_TEST": "1",
            "FAKE_RECORD": str(cls.record), "FAKE_MODE": "done",
            "FAKE_PM": '["pm","skill","done","--summary","Fake schedule result"]',
        })
        env.start()
        cls.addClassCleanup(env.stop)
        cls.addClassCleanup(cls.reap)

    @classmethod
    def reap(cls):
        with closing(db.connect(cls.b.db_path)) as conn:
            for project, run in conn.execute("SELECT project, id FROM skill_runs WHERE ended IS NULL"):
                skill_runtime.stop(conn, project, run)

    def card(self, slug):
        return ".skills-card[data-slug='%s']" % slug

    def wait_text(self, selector, label):
        self.b.wait("document.querySelector(%r)?.innerText.includes(%r)" % (selector, label), 25)

    def enter(self, width=1024, scheme="light", url=PAGE):
        self.b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme},
            {"name": "prefers-reduced-motion", "value": "reduce"},
        ])
        self.b.open(url, rendered=False)

    def menu(self, slug, label, keyboard=True):
        trigger = self.card(slug) + " .skills-card-actions"
        items = self.card(slug) + " [role=menuitem]:not([hidden])"
        if keyboard:
            self.focus(trigger)
            self.key("ArrowDown", 40)
        else:
            self.tap(trigger)
        labels = self.b.js("[...document.querySelectorAll(%r)].map(item => item.textContent)" % items)
        index = labels.index(label)
        if keyboard:
            for _ in range(index):
                self.key("ArrowDown", 40)
            self.assertEqual(self.b.js("document.activeElement.textContent"), label)
            self.b.key("Enter")
        else:
            selector = self.b.js("""(() => {
                const item = [...document.querySelectorAll(%r)][%d];
                return 'button:nth-child(' + ([...item.parentElement.children].indexOf(item) + 1) + ')';
            })()""" % (items, index))
            self.tap(self.card(slug) + " [role=menu] > " + selector)
        return trigger

    def screenshot(self, name):
        folder = os.getenv("PM_SCHEDULE_SHOTS")
        if folder:
            shot(self.b, Path(folder) / (name + ".png"))

    def test_layout_history_and_needs_at_six_viewports(self):
        for width in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(width=width, scheme=scheme):
                    self.enter(width, scheme)
                    self.wait_text(".skill-scheduler", "Install the scheduler with pm skill schedule install")
                    self.wait_text(self.card("clock") + " " + ROW, "Every day at 09:00 (America/Sao_Paulo)")
                    self.wait_text(self.card("clock") + " " + ROW, "America/Sao_Paulo -03:00")
                    self.wait_text(self.card("paused") + " " + ROW, "Schedule paused")
                    self.wait_text(self.card("paused") + " " + ROW, "Review the saved job and choose Resume schedule.")
                    self.wait_text(self.card("changed") + " " + ROW,
                                   "Saved job changed. Review it and resume its schedule.")
                    self.wait_text(self.card("failing") + " " + ROW, "Paused after 3 failures")
                    self.wait_text(self.card("failing") + " " + ROW + " .skills-card-attention", PREFLIGHT.removeprefix("Could not start. "))
                    self.wait_text(self.card("failing") + " " + ATTEMPT, "Could not start")
                    self.wait_text(self.card("skipped") + " " + ATTEMPT, "Skipped")
                    self.wait_text(self.card("editable") + " " + ROW, "Not scheduled")
                    self.assertTrue(self.b.js("!!document.querySelector(%r)?.dateTime" %
                                              (self.card("skipped") + " " + ATTEMPT + " time")))
                    for slug, tone in (("failing", "danger"), ("changed", "you"), ("paused", "amber")):
                        self.assertTrue(self.b.js("!!document.querySelector(%r)" %
                                                  (self.card(slug) + " .skill-schedule-state[data-tone=" + tone + "]")))
                    self.confirm_width(width)
                    self.screenshot(f"toolbar-{width}-{scheme}")
                    for suffix, slug in (("next", "clock"), ("review", "changed"), ("paused", "paused"),
                                         ("failed", "failing"), ("skipped-card", "skipped")):
                        self.b.js("document.querySelector(%r).scrollIntoView({block:'center'})" %
                                  (self.card(slug) + " " + ROW))
                        self.screenshot(f"{suffix}-{width}-{scheme}")
                    self.menu("failing", "Schedule history", keyboard=scheme == "dark")
                    self.wait_text(".skill-schedule-history", PREFLIGHT)
                    self.assertEqual(self.b.js("location.hash"), "#schedule=failing")
                    self.assert_focus("#skill-schedule-history-title")
                    self.confirm_width(width)
                    self.screenshot(f"history-{width}-{scheme}")

        self.enter(url="/?project=demo")
        item = '#needs-strip .needs-row[data-id^="skill-schedule:"]'
        self.b.wait("!!document.querySelector(%r)" % item, 25)
        if self.b.js("document.querySelector(%r).closest('li').hidden" % item):
            self.tap("#needs-strip .needs-more")
        self.wait_text(item, "Saved job schedule paused")
        self.enter_on(item)
        self.wait_text(".skill-schedule-history", PREFLIGHT)
        self.assertEqual(self.b.js("location.hash"), "#schedule=failing")
        self.assertFalse(self.b.js("!!document.querySelector('dialog[open]')"))

    def test_skip_run_now_and_global_pause(self):
        self.enter()
        self.wait_text(self.card("skipped") + " " + ROW, "Waiting for an event")
        self.menu("skipped", "Skip next run")
        self.wait_text(self.card("skipped") + " " + ROW, "Next run will be skipped")
        self.menu("skipped", "Pause schedule", keyboard=False)
        self.wait_text(self.card("skipped") + " " + ROW, "Schedule paused")
        self.wait_text(self.card("skipped") + " " + ROW, "Next run will be skipped")
        self.menu("skipped", "Run now")
        self.wait_text(DIALOG, "Allowed commands")
        self.wait_text(DIALOG, "skill done")
        self.wait_text(DIALOG, "This job can start with the board closed.")
        self.wait_text(DIALOG, "A model call can go over.")
        self.assertEqual(self.b.js("document.querySelector('#skill-schedule-access').textContent"), inputs.DISCLOSURE)
        self.assertEqual(self.b.js("document.querySelector(%r).getAttribute('aria-describedby')" %
                                   (DIALOG + " button.primary")), "skill-schedule-access")
        self.confirm_width(1024, dialog=True)
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(self.card("skipped") + " [data-run-state]", "Finished")
        self.wait_text(self.card("skipped") + " " + ROW, "Next run will be skipped")
        self.assertEqual(len(self.record.read_text().splitlines()), 1)
        with closing(db.connect(self.b.db_path)) as conn:
            resume(conn, "skipped")
            triage.add_item(conn, "demo", "New triage fixture", "The due skip uses this event.")
            clock = schedules.show(conn, "demo", "clock")["schedule"]
            when = min(schedules.now(), clock["next_due"] - 1)
            self.assertEqual(engine.tick(conn, when=when)["claimed"], [])

        self.wait_text(self.card("skipped") + " " + ATTEMPT, "Skipped")
        self.assertNotIn("Next run will be skipped", self.b.js("document.querySelector(%r).innerText" %
                                                              (self.card("skipped") + " " + ROW)))
        self.menu("skipped", "Schedule history")
        self.wait_text(".skill-schedule-history", "New triage item #")
        self.wait_text(".skill-schedule-history", "Event ")
        self.wait_text(".skill-schedule-history", "Runner reported $0.0123")
        self.b.wait("!!document.querySelector('.skill-schedule-history a[href*=\"/triage?\"]')", 25)
        self.screenshot("skipped-1024-light")
        self.enter_on(".skill-schedule-history > button")
        self.b.wait("document.querySelectorAll('.skill-schedule-attempt').length === 22", 25)
        self.assert_focus(".skill-schedule-attempt:last-child")
        self.tap(".skill-schedule-history a[href*='#run=']")
        self.wait_text(".skill-run-detail:not([hidden])", "Run now")
        self.tap(".skill-run-detail .skills-history-head button")
        self.wait_text(".skill-schedule-history", "Skipped")
        self.assert_focus(".skill-schedule-history a[href*='#run=']")
        self.assertEqual(self.b.js("document.querySelectorAll('.skill-schedule-attempt').length"), 22)
        self.tap(".skill-schedule-history .skills-history-head button")
        self.wait_text(GLOBAL, "Pause all schedules")
        self.tap(GLOBAL)
        self.wait_text(".skill-scheduler", "New scheduled runs are paused. Open runs can finish.")
        self.assert_focus(GLOBAL)
        self.enter(url="/skills?project=other")
        self.wait_text(self.card("secondary") + " " + ROW, "All schedules paused")
        self.enter_on(GLOBAL)
        self.wait_text(GLOBAL, "Pause all schedules")
        self.b.wait("!document.querySelector('.skill-scheduler-controls').innerText.includes('Open runs can finish')")

    def test_stale_edit_keeps_draft_and_changed_rule_requires_resume(self):
        self.enter(390, "dark")
        slug = "editable"
        self.b.wait("!!document.querySelector(%r)" % self.card(slug), 25)
        trigger = self.menu(slug, "Schedule…")
        self.assert_focus(DIALOG + " select")
        self.assertEqual(self.b.js("document.querySelector(%r).value" % (DIALOG + " [placeholder]")), "")
        for _ in range(6):
            self.b.key("Tab")
            if self.b.js("document.activeElement.matches(%r)" % (DIALOG + " [placeholder]")):
                break
        self.assert_focus(DIALOG + " [placeholder]")
        self.b.cdp.call("Input.insertText", text="America/Sao_Paulo")
        self.confirm_width(390, dialog=True)
        self.screenshot("editor-390-dark")
        with closing(db.connect(self.b.db_path)) as conn:
            schedules.set_rule(conn, "demo", slug, {"revision": 0, "job_revision": 1, "rule": INTERVAL})
        self.wait_text(self.card(slug) + " " + ROW, "Schedule paused")
        self.assert_focus(DIALOG + " [placeholder]")
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(DIALOG + " .field-error", "This schedule changed. Reload it and try again.")
        self.assertEqual(self.b.js("document.querySelector(%r).value" % (DIALOG + " [placeholder]")),
                         "America/Sao_Paulo")
        self.b.key("Escape")
        self.b.wait("!document.querySelector(%r)" % DIALOG, 25)
        self.assert_focus(trigger)
        self.menu(slug, "Resume schedule")
        self.wait_text(DIALOG, inputs.DISCLOSURE)
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(self.card(slug) + " " + ROW, "Next run ")
        self.menu(slug, "Schedule…", keyboard=False)
        self.focus(DIALOG + " input[type=number]")
        self.b.js("document.activeElement.select()")
        self.b.cdp.call("Input.insertText", text="8")
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(self.card(slug) + " " + ROW, "Every 8 hours")
        self.wait_text(self.card(slug) + " " + ROW, "Schedule paused")
        self.menu(slug, "Schedule…")
        self.enter_on(DIALOG + " .skills-editor-actions > button:first-child")
        self.wait_text(DIALOG, "Remove this schedule? Its history will stay.")
        self.assert_focus(DIALOG + " .skills-editor-actions > button:nth-child(2)")
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(self.card(slug) + " " + ROW, "Not scheduled")
        self.menu(slug, "Schedule history")
        self.wait_text(".skill-schedule-history", "No schedule attempts yet.")
        self.tap(".skill-schedule-history .skills-history-head button")
        self.menu(slug, "Schedule…")
        self.b.key("w")
        self.wait_text(DIALOG + " label:not([hidden]):has(select option[value='1'])", "Day of week")
        self.tap(DIALOG + " [placeholder]")
        self.b.cdp.call("Input.insertText", text="UTC")
        self.enter_on(DIALOG + " button.primary")
        self.wait_text(self.card(slug) + " " + ROW, "Every Monday at 09:00 (UTC)")
        self.wait_text(self.card(slug) + " " + ROW, "Schedule paused")

    def test_network_device_has_read_only_controls(self):
        passcode = "temporary-schedule-board-test"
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
        self.wait_text(self.card("clock") + " " + ROW, "Next run ")
        self.assertTrue(self.b.js("document.querySelector(%r).hidden" % GLOBAL))
        self.assertFalse(self.b.js("!!document.querySelector('#skills-board-access').getClientRects().length"))
        trigger = self.card("clock") + " .skills-card-actions"
        self.focus(trigger)
        self.key("ArrowDown", 40)
        self.assertEqual(
            self.b.js("[...document.querySelectorAll(%r)].map(i => i.textContent)" %
                      (self.card("clock") + " [role=menuitem]:not([hidden])")),
            ["History", "Schedule history"],
        )
