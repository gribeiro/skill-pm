"""Sprint 21 Squads acceptance checks using the real board and CDP input."""

import contextlib
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest import mock

from pmtool import db, kb, launch_claim, prefs, squad_grants, squad_reach, squad_types, squads, text_mask
from scripts.qa.board_qa import Board, chrome_path
from tests import squads_rows_seed
from tests.test_squad_new import user_type
from tests.test_squads_page_data import FakeProcs


def row(name):
    return '.sq-row[data-squad=' + json.dumps(name) + ']'


def seed(conn):
    procs = FakeProcs()
    squads_rows_seed.seed(conn, os.environ["PM_HOME"], procs)
    # Keep the transient fixtures on their respective paths for the full sweep.
    prefs.set_pref(conn, "project", launch_claim.key("board", "start"),
                {"token": squads_rows_seed.STOP_TOKEN, "action": "start",
                 "started": squads_rows_seed.iso(0)}, project="every")
    db.log_event(conn, "every", "squad_stop", None, {"squad": "halted"})
    root = Path(os.environ["PM_HOME"]) / "plugins" / "hello"
    example = Path(__file__).resolve().parents[2] / "examples" / "plugins" / "hello"
    shutil.copytree(example, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    from pmtool.plugins import manifest, state
    state.enable(conn, manifest.load(str(root), "user"))
    db.add_task(conn, "demo", "qa20-older", "Task from the previous sprint", sprint="Sprint 20")
    kb.add_entry(conn, "demo", "qa21-observation", "Retrying a saved observation")
    kb.add_attempt(conn, "demo", "qa21-observation", "Save observation",
                   outcome="worked", observed="The first run passed.", writer=text_mask.AGENT)
    squad_grants.accept(conn, "types", user_type("grant"))
    return procs


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1" and chrome_path(),
                     "requires PM_BROWSER_TESTS=1 and headless Chrome")
class Sprint21SquadsAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = contextlib.ExitStack()
        cls.addClassCleanup(stack.close)
        cls.board = stack.enter_context(Board(offline=True, seed_fn=seed,
                                              shots=os.environ.get("QA_SHOTS_DIR")))
        for patch in squads_rows_seed.patches(cls.board.facts):
            stack.enter_context(patch)
        stack.enter_context(mock.patch.object(squad_reach, "WAKE_GRACE_S", 3600))
        stack.callback(squads.clear_liveness_cache)
        squads.clear_liveness_cache()

    def test_all_seeded_states_have_matching_list_and_page_layout(self):
        b = self.board
        sizes = [(width, theme) for width in (360, 390, 640, 1024, 1440)
                 for theme in ("light", "dark")]
        for width, theme in sizes:
            for project in ("demo", "every"):
                with self.subTest(width=width, theme=theme, project=project):
                    b.open("/squads", width, theme, touch=width <= 640, project=project)
                    b.wait("document.querySelectorAll('.sq-row[data-state]').length >= 7")
                    states = b.js("""[...document.querySelectorAll('.sq-row[data-state]')].map(r => [
                      r.dataset.squad, r.dataset.state, r.querySelector('.sq-word').innerText,
                      [...r.querySelectorAll('.sq-act, .sq-stop, .sq-arch-btn')].map(a => a.innerText)
                    ])""")
                    self.assertEqual(len(states), 7 if project == "demo" else 8)
                    self.assert_layout(".sq-row")
                    b.shot(f"list-{project}-{width}-{theme}")
                    if project == "every":
                        self.assertIn("400", b.text(row("turns") + " .sq-say"))
                        self.assertIn("haven't granted", b.text(row("far") + " .sq-say"))
                    self.assertEqual({name: state for name, state, _, _ in states},
                                     {name: spec[0] for name, spec in
                                      squads_rows_seed.EXPECT[project].items()})
                    for name, state, badge, actions in states:
                        with self.subTest(squad=name, state=state):
                            link = row(name) + " .sq-name a"
                            if b.js("location.pathname !== '/squads'"):
                                b.open("/squads", project=project)
                            b.wait("!!document.querySelector(" + json.dumps(link) + ")")
                            b.click(link)
                            b.wait("location.pathname === " + json.dumps("/squad/" + name))
                            b.wait("document.querySelector('#sq-head-word:not([hidden])')?.dataset.state === "
                                   + json.dumps(state))
                            self.assertEqual(b.text("#sq-head-word"), badge)
                            self.assertEqual(b.js("""[...document.querySelectorAll(
                                '.sq-head-acts .sq-act, .sq-head-acts .sq-stop, .sq-head-acts .sq-arch-btn'
                            )].map(a => a.innerText)"""), actions)
                            self.assert_layout("#crumb, #sq-head-panel")
                            if width == 1440 or name in ("design", "turns"):
                                b.shot(f"head-{name}-{width}-{theme}")
                            b.click("#crumb > a")
                            b.wait("location.pathname === '/squads'")
                            b.wait("!!document.querySelector(" + json.dumps(link) + ")")

    def assert_layout(self, selector):
        b = self.board
        self.assertEqual(b.js("""[document.documentElement.scrollWidth, innerWidth]"""),
                         [b.width, b.width])
        clipped = b.js("""[...document.querySelectorAll(%s)].filter(n => {
          const r = n.getBoundingClientRect();
          return r.width && (r.left < -0.5 || r.right > innerWidth + 0.5);
        }).map(n => n.id || n.dataset.squad)""" % json.dumps(selector))
        self.assertEqual(clipped, [])

    def test_archive_from_squad_head_and_restore_from_list(self):
        b = self.board
        b.open("/squad/theory", 1440, "dark", project="demo")
        b.wait("!!document.querySelector('.sq-head-acts .sq-arch-btn')")
        b.click(".sq-head-acts .sq-arch-btn")
        b.wait("!!document.querySelector('#sq-head-panel .sq-arch-go')")
        b.click("#sq-head-panel .sq-arch-go")
        b.wait("!!document.querySelector('#sq-arch-banner:not([hidden])')")
        b.open("/squads", 1440, "dark", project="demo")
        b.wait("!!document.querySelector('#sq-arch-toggle')")
        self.assertFalse(b.js("!!document.querySelector('.sq-row[data-squad=theory]')"))
        b.click("#sq-arch-toggle")
        b.wait("!!document.querySelector('#sq-arch-name-theory')")
        b.click(".sq-arch-card:has(#sq-arch-name-theory) .sq-arch-restore")
        b.wait("!!document.querySelector('.sq-row[data-squad=theory] .sq-word')")

    def test_retried_confirmation_keeps_one_observation(self):
        b = self.board
        path = "/api/x/kb/demo/qa21-observation/attempts/1/outcome"
        body = {"status": "worked", "observed": "Checked from the QA board.",
                "correct": True}
        first_status, first = b.api("POST", path, body)
        retry_status, retry = b.api("POST", path, body)
        self.assertEqual((first_status, retry_status), (200, 200), (first, retry))
        self.assertFalse(first["already_recorded"])
        self.assertTrue(retry["already_recorded"])
        self.assertEqual(retry["outcomes"], first["outcomes"])
        self.assertEqual([outcome["basis"] for outcome in retry["outcomes"]],
                         ["claimed", "observed"])

    def test_needs_link_preserves_filter_after_navigation(self):
        b = self.board
        b.open("/squads", 1440, "light", project="demo")
        b.wait("!!document.querySelector('.sq-row[data-squad=design] .sq-needs')")
        b.click(row("design") + " .sq-needs")
        b.wait("location.pathname === '/squad/design'")
        b.wait("!!document.querySelector('#sq-head-word:not([hidden])')")
        b.wait("document.getElementById('needs').getAttribute('aria-pressed') === 'true'")
        b.wait("!!document.querySelector('.card[data-slug=de-rev]')")
        self.assertEqual(b.js("[...document.querySelectorAll('.card')].map(n => n.dataset.slug)"),
                         ["de-rev"])

    def test_stopped_thread_keeps_receipt_across_reload(self):
        b = self.board
        b.open("/squad/halted", 390, "dark", project="every")
        b.wait("!!document.querySelector('.sq-head-acts .sq-crumb-btn')")
        b.click(".sq-head-acts .sq-crumb-btn")
        b.wait("document.querySelector('#sq-lead .sq-lead-detail')?.textContent.includes('stays stopped')")
        b.click("#sq-say")
        b.type("QA note for when you resume")
        b.click("#sq-send")
        self.wait_for_held_receipt()
        b.shot("held-thread-390-dark")
        b.key("Escape")
        b.open("/squad/halted", 390, "dark", project="every")
        b.click(".sq-crumb-btn")
        self.wait_for_held_receipt()

    def wait_for_held_receipt(self):
        b = self.board
        b.wait("""[...document.querySelectorAll('#sq-msgs li')].some(li =>
          li.querySelector('.sq-msg-body')?.textContent === 'QA note for when you resume' &&
          li.querySelector('.sq-held')?.textContent.includes('The lead was stopped by you'))""")
        self.assertIn("stays stopped", b.text("#sq-lead .sq-lead-detail"))

    def test_create_every_offered_squad_type(self):
        b = self.board
        b.open("/squads", 1440, "light", project="types")
        b.wait("!!document.querySelector('#sq-new-open')")
        for kind in (*squad_types.BUILTINS, "grant"):
            with self.subTest(kind=kind):
                name = "qa-new-" + kind
                b.click("#sq-new-open")
                b.wait("!!document.querySelector('#sq-new input[type=radio]')")
                b.type(name)
                b.key("Tab")
                b.type("Check the " + kind + " workflow")
                b.click('#sq-new label:has(input[value=' + json.dumps(kind) + '])')
                b.click("#sq-new-create")
                b.wait("!document.getElementById('sq-new').open")
                b.wait("!!document.querySelector(" + json.dumps(row(name)) + ")")
                self.assertEqual(b.text(row(name) + " .sq-word"), "Not started")
                self.assertEqual(b.active()["id"], "sq-name-" + name)
                b.click(row(name) + " .sq-name a")
                b.wait("!!document.querySelector('#sq-type-btn:not([hidden])')")
                self.assertIn(kind, b.text("#sq-type-btn").lower())
                b.click("#crumb > a")
                b.wait("location.pathname === '/squads'")

    def test_phone_fab_yields_while_the_needs_strip_crosses_it(self):
        b = self.board
        rule = """(() => {
          const strip = document.getElementById('needs-strip').getBoundingClientRect();
          const fab = document.getElementById('new-task-fab');
          return strip.bottom > innerHeight - 72 && strip.top < innerHeight &&
            getComputedStyle(fab).visibility === 'hidden';
        })()"""
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                b.open("/", 390, theme, project="demo")
                b.wait("!!document.querySelector('.needs-row')")
                b.click("#filters-toggle")
                b.wait("document.querySelector('header.top').classList.contains('filters-open')")
                b.js("""window.scrollBy(0,
                  document.getElementById('needs-strip').getBoundingClientRect().top
                  - innerHeight + 50)""")
                b.wait(rule)
                b.shot("fab-aside-390-" + theme)
                b.js("window.scrollTo(0, document.documentElement.scrollHeight)")
                b.wait("getComputedStyle(document.getElementById('new-task-fab')).visibility === 'visible'")

    def test_phone_filter_links_and_pickers(self):
        b = self.board
        pickers = ["label[for=project] .combo-input", "label[for=squad] .combo-input",
                   "#sprint-wrap .combo-input"]
        for width in (360, 390):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    b.open("/", width, theme, touch=True, project="demo")
                    b.click("#filters-toggle")
                    b.wait("document.querySelector('header.top').classList.contains('filters-open')")
                    b.wait("!!document.querySelector('.plugin-nav-row')")
                    links = b.js("""[...document.querySelectorAll(
                        'header.top .bar > :is(h1,#inbox-open,.triage-open,.settings-open,'
                        + '.cmdk-open,#roadmap-open,#insights-open,.plugin-nav-row)')]
                        .filter(n => n.getClientRects().length).map(n => {
                          const r = n.getBoundingClientRect();
                          return [n.innerText.trim(), Math.round(r.top), r.width, r.height];
                        })""")
                    b.shot(f"filters-{width}-{theme}")
                    for name in ("Hello", "Knowledge"):
                        self.assertTrue(any(name in label for label, *_ in links), links)
                    self.assertLessEqual(len({top for _, top, _, _ in links}), 3, links)
                    self.assertTrue(all(w >= 44 and h >= 44 for _, _, w, h in links), links)
                    heights = b.js("""%s.map(s => document.querySelector(s)?.getBoundingClientRect().height)"""
                                   % json.dumps(pickers))
                    self.assertTrue(all(h is not None and h >= 44 for h in heights), heights)
                    self.assert_layout("header.top .bar")

    def test_settings_save_project_timeout_and_qa_budget(self):
        b = self.board
        b.open("/settings/project", 1024, "dark", project="demo")
        for field, value in (("set-test-timeout", "78"), ("set-qa-budget", "42")):
            with self.subTest(field=field):
                selector = "#" + field
                b.wait("!!document.querySelector(" + json.dumps(selector + ":enabled") + ")")
                b.click(selector)
                b.cdp.call("Input.dispatchKeyEvent", type="rawKeyDown", key="a",
                           code="KeyA", commands=["selectAll"])
                b.type(value)
                self.assertEqual(b.js("document.activeElement.value"), value)
                b.key("Enter")
                b.wait("""document.getElementById(%s).closest('.settings-field')
                          .querySelector('.settings-state').textContent === 'Saved'""" % json.dumps(field))
        b.open("/settings/project", 1024, "dark", project="demo")
        b.wait("document.getElementById('set-test-timeout')?.value === '78'")
        b.wait("document.getElementById('set-qa-budget')?.value === '42'")
        b.shot("settings-project-1024-dark")

    def test_sprint_switch_does_not_resend_the_task_list(self):
        b = self.board
        b.open("/", 1440, "light", project="demo")
        b.wait("!!document.querySelector('.card[data-slug=de-rows]')")
        self.assertFalse(b.js("!!document.querySelector('.card[data-slug=qa20-older]')"))
        b.js("performance.clearResourceTimings()")
        b.click("#sprint-combo")
        b.type("Sprint 20")
        option = """[...document.querySelectorAll('#sprint-combo-list [role=option]')]
                    .find(n => n.innerText.includes('Sprint 20'))?.id"""
        b.wait(option)
        b.click("#" + b.js(option))
        b.wait("!!document.querySelector('.card[data-slug=qa20-older]')")
        self.assertFalse(b.js("!!document.querySelector('.card[data-slug=de-rows]')"))
        counts = self.resource_counts()
        print(f"Sprint switch {counts}", flush=True)
        self.assertNotIn("/api/tasks", counts["paths"])

    def test_static_resources_revalidate_without_transferring_bodies(self):
        b = self.board
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                   source="performance.setResourceTimingBufferSize(2000)")
        b.cdp.call("Network.clearBrowserCache")
        b.open("/", 1440, "light", project="demo")
        b.wait("!!document.querySelector('.card')")
        before = self.resource_counts()
        b.cdp.call("Page.reload")
        b.wait("performance.getEntriesByType('navigation')[0].type === 'reload' && "
               "!!document.querySelector('.card')")
        again = self.resource_counts()
        print(f"Cold board {before}, reload {again}", flush=True)
        self.assertGreater(before["static"][0], 100)
        self.assertGreater(before["static"][2], 0)
        self.assertGreater(again["static"][0], 100)
        self.assertEqual(again["static"][2], 0)

    def resource_counts(self):
        return self.board.js(r"""(() => {
          const totals = {static: [0, 0, 0], api: [0, 0, 0], paths: {}};
          for (const e of performance.getEntriesByType('resource')) {
            const path = new URL(e.name).pathname;
            const api = path.startsWith('/api/');
            if (!api && !/\.(js|css|woff2?|svg|png)$/.test(path)) continue;
            const group = totals[api ? 'api' : 'static'];
            group[0]++;
            group[1] += e.transferSize;
            group[2] += e.transferSize > 300 ? e.encodedBodySize : 0;
            if (api) totals.paths[path] = (totals.paths[path] || 0) + 1;
          }
          return totals;
        })()""")
