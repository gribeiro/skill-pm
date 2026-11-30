"""Archiving squads on the board (squad-archive-board; squad-archive.js,
squad-archive-confirm.js, squad-archive-page.js, squad-archive-data.js,
css/860-squad-archive.css; README_AGENTS.md "Archiving a squad").

- Static: the modules' shape, the picker's "(archived)", the detail's mark,
  the per-browser toggle through prefs.js, `pm worker launch` refusing a
  task of an archived squad.
- Chrome (PM_BROWSER_TESTS=1, one class per run): the Squads page's
  Archive with nothing open and Undo, each open kind in plain words, the
  QA squad's refusal, a busy refusal re-asking the guard, the keyboard
  flow and a poll while the confirm is open (ArchiveInChromeTest); the
  Show archived toggle across a reload, restore with its overlap note,
  a scope conflict, every squad archived, an archived squad's own page
  and thread, the squad filter and the task sheet (ArchivedInChromeTest).
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, qa, squad_archive as sa, squad_messages as sm, squads
from tests import repo_template
from tests.board_files import css, served
from tests.test_cli import CLITestCase

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
MODULES = ("squad-archive.js", "squad-archive-confirm.js",
           "squad-archive-data.js", "squad-archive-page.js")


class ModulesTest(unittest.TestCase):
    def test_shape(self):
        for name in MODULES:
            js = served(name)
            self.assertTrue(js.startswith("// PM local board: "), name)
            self.assertIn("feature({ name: \"%s\"" % name[:-3], js)
            self.assertLessEqual(len(js.splitlines()), 400, name)
            self.assertNotIn("localStorage", js, name)

    def test_toggle_is_per_browser(self):
        js = served("squad-archive-data.js")
        self.assertIn('import { readLocal, writeLocal } from "/prefs.js";',
                      js)
        self.assertNotIn("setPref", js)

    def test_picker_and_detail_marks(self):
        self.assertIn('" (archived)" : " (unknown)"', served("squads.js"))
        self.assertIn('" (archived)"', served("detail.js"))

    def test_stylesheet(self):
        text = css()
        self.assertIn(".sq-arch-confirm", text)
        self.assertIn('.squad-status[data-status="archived"]', text)

    def test_confirm_words(self):
        js = served("squad-archive-data.js")
        self.assertIn('"Stop the lead and archive"', js)
        self.assertIn('"pm could not check " + (i.branch', js)
        self.assertIn("It leaves the Squads list and filters. Its tasks, "
                      "runs and thread stay readable. You can restore it.",
                      js)


class WorkerLaunchTest(CLITestCase):
    """`pm worker launch` refuses a task of an archived squad, as `pm
    squad launch` refuses the squad."""

    def test_refused_with_restore(self):
        repo = self.make_repo()
        P = ("-p", "demo", "--repo", repo)
        self.ok(*P, "project", "set", "--goal", "x")
        self.ok(*P, "squad", "add", "api", "--scope", "api/**")
        self.ok(*P, "task", "add", "a1", "One", "--squad", "api")
        self.ok(*P, "squad", "archive", "api", "--yes")
        err = self.pm_fail(*P, "worker", "launch", "a1", "--dry-run")[1]
        self.assertIn("task a1 belongs to squad api, and ", err)
        self.assertIn("squad api is archived: restore it first with "
                      "`pm squad restore api`", err)
        self.ok(*P, "squad", "restore", "api")
        brief = os.path.join(repo, "..", "brief.md")
        with open(brief, "w") as f:
            f.write("Do it.\n")
        self.ok(*P, "worker", "launch", "a1", "--runner", "claude",
                "--brief", brief, "--dry-run")


# ---------------------------------------------------------------- Chrome

def clean_repo(tmp):
    return repo_template.init_repo_committed(
        os.path.join(tmp, "repo"), "README", "hi\n", "init")


class ChromeCase(unittest.TestCase):
    prepare = None

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        # The guard reads a checkout with no squad branches (nothing
        # unmerged) instead of reporting it couldn't check.
        p = mock.patch("pmtool.routes.squad_archive._repo",
                       return_value=clean_repo(tmp))
        p.start()
        cls.addClassCleanup(p.stop)
        cls.b = Browser(cls, n_tasks=15, prepare=cls.prepare)
        cls.b.cdp.call("Runtime.enable")

    def setUp(self):
        self.b.size(1440, 900)
        self.media("light")

    def media(self, scheme):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def js(self, expr):
        return self.b.js(expr)

    def wait(self, expr, timeout=8):
        return self.b.wait(expr, timeout)

    def click(self, selector):
        x, y = self.b.center(selector)
        self.b.click(x, y)

    def card(self, name):
        return '#squads-grid .squad-card[data-squad="%s"]' % name

    def no_overflow(self):
        return self.js("document.documentElement.scrollWidth <= "
                       "window.innerWidth")

    def squads_page(self, project="demo"):
        self.b.open("/squads?project=" + project)
        self.wait("document.getElementById('squads-view') && "
                  "!document.getElementById('squads-view').hidden && "
                  "(document.querySelectorAll('#squads-grid > *').length "
                  "> 0 || !document.getElementById('sq-arch-all')?.hidden)")

    def panel(self, name):
        return self.card(name) + " .sq-arch-confirm"

    def open_confirm(self, name):
        self.js("document.querySelector('%s .sq-arch-btn').scrollIntoView"
                "({block: 'center'})" % self.card(name))
        self.click(self.card(name) + " .sq-arch-btn")
        self.wait("['clear','open','refused','unknown'].includes(document."
                  "querySelector('%s').dataset.state)" % self.panel(name))

    def texts(self, selector):
        return self.js("[...document.querySelectorAll(%s)].filter(n => "
                       "n.offsetParent).map(n => n.textContent.trim())"
                       % json.dumps(selector))


def prepare_archive(conn):
    squads.add_squad(conn, "demo", "docs", goal="Docs", scope=["docs/**"])
    squads.add_squad(conn, "demo", "qa", goal="QA", scope=["tests/qa/**"])
    from pmtool import prefs
    prefs.set_pref(conn, "project", qa.KEY_ENABLED, True, "demo")
    web = [t for t in db.list_tasks(conn, "demo") if t.get("squad") == "web"]
    db.update_task(conn, "demo", web[0]["slug"], status="in_progress")


ALL_KINDS = [
    {"kind": "lead_running", "pid": 4242, "text": "x"},
    {"kind": "tasks", "tasks": [{"slug": "zz-a", "status": "in_progress"},
                                {"slug": "zz-b", "status": "review"}],
     "text": "x"},
    {"kind": "unmerged", "branch": "squad/web", "base": "main", "commits": 3,
     "text": "x"},
    {"kind": "branch_unchecked", "branch": "squad/web", "text": "x"},
    {"kind": "unread", "messages": 1, "first": 1, "last": 1, "text": "x"},
    {"kind": "question", "round": 1, "message": 2, "text": "x"},
]


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class ArchiveInChromeTest(ChromeCase):
    prepare = staticmethod(prepare_archive)

    def test_nothing_open_archive_then_undo(self):
        self.squads_page()
        self.wait("!!document.querySelector('%s .sq-arch-btn')"
                  % self.card("docs"))
        # Quiet, at the end of the row's action group (squads-list-rows:
        # the name is the link to the board; no "Open board").
        self.assertEqual(self.texts(self.card("docs") + " .sq-acts > *")[-1], "Archive")
        self.assertEqual(self.texts(self.card("docs") + " .sq-acts > *")[0].split()[0], "Start")
        self.open_confirm("docs")
        p = self.panel("docs")
        self.assertEqual(self.js("document.querySelector('%s').dataset.state"
                                 % p), "clear")
        self.assertEqual(self.texts(p + " .sq-arch-msg"),
                         ["Archive squad docs?"])
        self.assertEqual(self.texts(p + " .sq-arch-after"), [
            "It leaves the Squads list and filters. Its tasks, runs and "
            "thread stay readable. You can restore it."])
        self.assertEqual(self.texts(p + " .sq-arch-acts button"),
                         ["Cancel", "Archive"])
        self.click(p + " .sq-arch-go")
        self.wait("!document.querySelector('%s')" % self.card("docs"))
        self.wait("!document.getElementById('undo-toast').hidden")
        # Focus lands on the next card's Archive, not on the page.
        self.wait("document.activeElement.matches('.sq-arch-btn, "
                  "#sq-arch-toggle')")
        self.assertIn("Archived squad docs. Its tasks, runs and thread stay "
                      "readable.", self.js("document.getElementById("
                                           "'undo-text').textContent"))
        self.assertTrue(squads.is_archived(self.conn(), "demo", "docs"))
        self.assertIn("1 archived squad not shown",
                      self.js("document.getElementById('sq-arch-count')"
                              ".textContent"))
        self.click("#undo-btn")
        self.wait("!!document.querySelector('%s')" % self.card("docs"))
        self.assertFalse(squads.is_archived(self.conn(), "demo", "docs"))
        self.wait("document.querySelector('.sq-arch-line').hidden")

    def test_open_tasks_from_the_guard(self):
        self.squads_page()
        self.open_confirm("web")
        p = self.panel("web")
        self.assertEqual(self.js("document.querySelector('%s').dataset.state"
                                 % p), "open")
        self.assertEqual(self.texts(p + " .sq-arch-msg"),
                         ["Archive squad web? It still has open work:"])
        items = self.texts(p + " .sq-arch-items li")
        self.assertEqual(len(items), 1, items)
        # Task titles, not slugs, each with its status.
        self.assertRegex(items[0], r"^\d+ tasks? (is|are) still in progress "
                                   r"or in review: [A-Z].* \(in progress\)"
                                   r".*\. They stay as they are\.$")
        self.assertEqual(self.texts(p + " .sq-arch-acts button"),
                         ["Cancel", "Archive anyway"])
        self.b.shot("squad-archive-confirm-open")
        self.click(p + " .sq-arch-acts button")
        self.wait("document.querySelector('%s').hidden" % p)
        self.assertFalse(squads.is_archived(self.conn(), "demo", "web"))

    def test_each_open_kind_in_plain_words(self):
        real = sa.preview

        def preview(conn, project, name, reader="you", repo=None):
            out = real(conn, project, name, reader, repo)
            out["open"] = [dict(i) for i in ALL_KINDS]
            return out
        with mock.patch("pmtool.squad_archive.preview", preview):
            self.squads_page()
            self.open_confirm("web")
            p = self.panel("web")
            self.assertEqual(self.texts(p + " .sq-arch-items li"), [
                "Its lead is running. It will be stopped first.",
                "2 tasks are still in progress or in review: zz-a (in "
                "progress), zz-b (review). They stay as they are.",
                "3 commits on squad/web are not in main yet.",
                "pm could not check squad/web for unmerged commits.",
                "1 message from its lead you haven't read.",
                "Its lead asked you a question that is still open."])
            self.assertEqual(self.texts(p + " .sq-arch-acts button"),
                             ["Cancel", "Stop the lead and archive"])
            # The warning is read first: it has focus, the buttons after.
            self.assertTrue(self.js("document.activeElement.matches('%s "
                                    ".sq-arch-msg')" % p))
            self.b.size(390, 844)
            self.media("dark")
            self.js("document.querySelector('%s').scrollIntoView()" % p)
            self.assertTrue(self.no_overflow())
            self.b.shot("squad-archive-confirm-kinds-390-dark")
            self.b.key("Escape")
            self.b.size(1440, 900)
            self.media("light")
        unknown = [{"kind": "lead_unknown", "pid": 7, "text": "x"}]

        def preview2(conn, project, name, reader="you", repo=None):
            out = real(conn, project, name, reader, repo)
            out["open"] = unknown
            return out
        with mock.patch("pmtool.squad_archive.preview", preview2):
            self.open_confirm("web")
            p = self.panel("web")
            self.assertEqual(self.js("document.querySelector('%s').dataset"
                                     ".state" % p), "unknown")
            self.assertEqual(self.texts(p + " .sq-arch-acts button"),
                             ["Cancel", "Check again"])
            self.b.key("Escape")

    def test_qa_squad_is_refused(self):
        self.squads_page()
        self.open_confirm("qa")
        p = self.panel("qa")
        self.assertEqual(self.js("document.querySelector('%s').dataset.state"
                                 % p), "refused")
        msg = self.texts(p + " .sq-arch-msg")[0]
        self.assertIn("QA squad and QA is on, so it can't be archived", msg)
        self.assertEqual(self.texts(p + " .sq-arch-acts button"), ["Close"])
        self.click(p + " .sq-arch-acts button")
        self.wait("document.querySelector('%s').hidden" % p)
        self.assertTrue(self.js("document.activeElement.matches('%s "
                                ".sq-arch-btn')" % self.card("qa")))

    def test_busy_shows_in_place_and_asks_again(self):
        def busy(*a, **k):
            raise db.Conflict("busy")
        self.squads_page()
        self.open_confirm("docs")
        with mock.patch("pmtool.squad_archive.archive", busy):
            self.click(self.panel("docs") + " .sq-arch-go")
            self.wait("!document.querySelector('%s .sq-arch-err').hidden"
                      % self.panel("docs"))
            self.assertIn("Squad docs is busy", self.texts(
                self.panel("docs") + " .sq-arch-err")[0])
            self.wait("document.querySelector('%s').dataset.state === "
                      "'clear'" % self.panel("docs"))
        self.assertFalse(squads.is_archived(self.conn(), "demo", "docs"))
        self.b.key("Escape")

    def test_keyboard_and_polls(self):
        self.squads_page()
        btn = self.card("web") + " .sq-arch-btn"
        self.wait("!!document.querySelector('%s')" % btn)
        self.js("document.querySelector('%s').focus()" % btn)
        self.b.key("Enter")
        p = self.panel("web")
        self.wait("document.querySelector('%s').dataset.state === 'open'" % p)
        self.assertTrue(self.js("document.activeElement.matches('%s "
                                ".sq-arch-msg')" % p))
        self.assertEqual(self.js("document.querySelector('%s')"
                                 ".getAttribute('aria-expanded')" % btn),
                         "true")
        self.b.key("Tab")
        self.assertEqual(self.js("document.activeElement.textContent"),
                         "Cancel")
        # A render (as a poll does) keeps the confirm and the focus.
        self.js("import('/core.js').then(m => m.ui.render())")
        time.sleep(0.2)
        self.assertFalse(self.js("document.querySelector('%s').hidden" % p))
        self.assertEqual(self.js("document.activeElement.textContent"),
                         "Cancel")
        self.b.key("Tab")
        self.assertEqual(self.js("document.activeElement.textContent"),
                         "Archive anyway")
        self.b.key("Escape")
        self.wait("document.querySelector('%s').hidden" % p)
        self.assertTrue(self.js("document.activeElement.matches('%s')"
                                % btn))
        self.assertEqual(self.js("document.querySelector('%s')"
                                 ".getAttribute('aria-expanded')" % btn),
                         "false")


def prepare_archived(conn):
    caller = sm.board_caller()
    sa.archive(conn, "demo", "core", yes=True, caller=caller)
    # old's docs/** went to fresh while old was archived: a conflict.
    squads.add_squad(conn, "demo", "old", goal="Old docs", scope=["docs/**"])
    sa.archive(conn, "demo", "old", yes=True, caller=caller)
    squads.add_squad(conn, "demo", "fresh", scope=["docs/**"])
    # wide's pmtool/** shares paths with web's: a note after restoring.
    squads.add_squad(conn, "demo", "wide", scope=["pmtool/**"])
    sa.archive(conn, "demo", "wide", yes=True, caller=caller)
    db.upsert_project(conn, "solo", goal="One squad")
    squads.add_squad(conn, "solo", "only", goal="Alone", scope=["a/**"])
    db.add_task(conn, "solo", "s1", "Solo task", squad="only")
    sa.archive(conn, "solo", "only", yes=True, caller=caller)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class ArchivedInChromeTest(ChromeCase):
    prepare = staticmethod(prepare_archived)

    def toggle(self, on):
        if self.js("document.getElementById('sq-arch-toggle').checked") != on:
            # In view first: the rows are taller than the old cards, so a
            # page scrolled down at 390 px stays scrolled at 1440.
            self.js("document.getElementById('sq-arch-toggle').scrollIntoView({block: 'center'}), 1")
            self.click("#sq-arch-toggle")
        self.wait("document.getElementById('sq-arch-toggle').checked === %s"
                  % ("true" if on else "false"))

    def archived_names(self):
        return self.js("[...document.querySelectorAll('#squads-grid "
                       ".sq-arch-card')].map(n => n.dataset.archivedSquad)")

    def test_toggle_survives_a_reload(self):
        self.squads_page()
        self.wait("!document.querySelector('.sq-arch-line').hidden")
        self.toggle(False)
        self.assertEqual(self.js("document.getElementById('sq-arch-count')"
                                 ".textContent"),
                         "3 archived squads not shown")
        self.assertEqual(self.archived_names(), [])
        self.toggle(True)
        self.wait("document.querySelectorAll('.sq-arch-card').length === 3")
        self.assertEqual(self.archived_names(), ["core", "old", "wide"])
        # After every live card, under "Archived".
        order = self.js("[...document.getElementById('squads-grid')"
                        ".children].map(n => n.classList.contains("
                        "'sq-arch-card') ? 'A' : n.classList.contains("
                        "'sq-arch-head') ? 'H' : 'L').join('')")
        self.assertRegex(order, r"^L+HAAA$")
        stamp = self.texts(".sq-arch-card[data-archived-squad=core] "
                           ".sq-arch-status")[0]
        self.assertRegex(stamp, r"^Archived (just now|\d+m ago)$")
        self.b.open("/squads?project=demo")
        self.wait("document.querySelectorAll('.sq-arch-card').length === 3")
        self.assertTrue(self.js("document.getElementById('sq-arch-toggle')"
                                ".checked"))
        for w in (1440, 1024, 390):
            self.b.size(w, 900)
            time.sleep(0.15)
            self.assertTrue(self.no_overflow(), w)
        self.b.size(1440, 900)
        self.b.shot("squad-archive-toggle-1440-light")
        self.b.size(390, 844)
        self.media("dark")
        time.sleep(0.2)
        self.js("document.getElementById('sq-arch-head').scrollIntoView()")
        self.b.shot("squad-archive-toggle-390-dark")
        self.b.size(1440, 900)
        self.media("light")
        self.toggle(False)

    def test_restore_blocked_by_scope(self):
        self.squads_page()
        self.toggle(True)
        sel = ".sq-arch-card[data-archived-squad=old]"
        self.wait("!!document.querySelector('%s')" % sel)
        self.click(sel + " .sq-arch-restore")
        self.wait("!document.querySelector('%s .sq-arch-problem').hidden"
                  % sel)
        text = self.texts(sel + " .sq-arch-problem")[0]
        self.assertIn("Squad old can't be restored: squad fresh now owns "
                      "docs/**", text)
        self.assertIn("pm squad update fresh --scope GLOB", text)
        self.assertTrue(squads.is_archived(self.conn(), "demo", "old"))
        self.toggle(False)

    def test_restore_with_overlap_note(self):
        self.squads_page()
        self.toggle(True)
        sel = ".sq-arch-card[data-archived-squad=wide]"
        self.wait("!!document.querySelector('%s')" % sel)
        self.click(sel + " .sq-arch-restore")
        self.wait("!!document.querySelector('%s')" % self.card("wide"))
        self.assertFalse(squads.is_archived(self.conn(), "demo", "wide"))
        note = self.texts(self.card("wide") + " .sq-arch-note-text")
        self.assertEqual(len(note), 1, note)
        self.assertIn("Shares paths with squad web", note[0])
        self.assertIn("Restored squad wide.", self.js(
            "document.getElementById('undo-text').textContent"))
        sa.archive(self.conn(), "demo", "wide", yes=True,
                   caller=sm.board_caller())
        self.toggle(False)

    def test_every_squad_archived(self):
        self.squads_page("solo")
        box = "document.getElementById('sq-arch-all')"
        self.wait("%s && !%s.hidden" % (box, box))
        self.assertEqual(self.js(box + ".querySelector('h2').textContent"),
                         "The one squad in this project is archived")
        self.assertTrue(self.js("document.getElementById('squads-empty')"
                                ".hidden"))
        self.assertFalse(self.js("document.querySelector('.sq-arch-line')"
                                 ".hidden"))
        self.toggle(True)
        self.wait("document.querySelectorAll('.sq-arch-card').length === 1")
        self.assertIn("listed below", self.js(box + ".textContent"))
        self.toggle(False)

    def test_archived_squad_page(self):
        self.b.open("/squad/core?project=demo")
        self.wait("document.getElementById('sq-arch-banner') && "
                  "!document.getElementById('sq-arch-banner').hidden")
        self.wait("!!document.querySelector('#sq-arch-banner time')"
                  ".textContent")
        title = self.js("document.getElementById('sq-arch-banner-title')"
                        ".textContent")
        self.assertRegex(title, r"^Archived (just now|\d+m ago)$")
        self.assertEqual(self.js("document.getElementById('crumb-status')"
                                 ".textContent"), "Archived")
        opts = self.js("[...document.getElementById('squad').options]"
                       ".map(o => o.textContent)")
        self.assertIn("core (archived)", opts)
        self.assertFalse([o for o in opts if "unknown" in o], opts)
        self.assertEqual(self.js("document.getElementById('goal')"
                                 ".textContent"), "CLI and store")
        self.assertTrue(self.js("document.querySelectorAll('#board .card')"
                                ".length > 0"))
        self.assertTrue(self.no_overflow())
        self.b.shot("squad-archive-own-page")
        # The thread: readable, no box to write in.
        self.click(".sq-crumb-btn")
        self.wait("document.getElementById('sq-thread')?.open && "
                  "document.getElementById('sq-arch-closed')?.hidden === false")
        self.assertTrue(self.js("document.querySelector('#sq-thread "
                                ".sq-compose').hidden"))
        self.assertIn("is archived, so its thread is read only",
                      self.js("document.getElementById('sq-arch-closed')"
                              ".textContent"))
        self.wait("document.querySelector('.sq-lead-detail')?.textContent"
                  ".includes('archived')")
        time.sleep(0.4)  # the sheet's enter motion
        self.b.shot("squad-archive-thread")
        self.b.key("Escape")
        self.wait("!document.getElementById('sq-thread').open")
        # Restore from the banner; the banner goes.
        self.click("#sq-arch-banner .sq-arch-restore")
        self.wait("document.getElementById('sq-arch-banner').hidden")
        self.assertFalse(squads.is_archived(self.conn(), "demo", "core"))
        self.assertNotEqual(self.js("document.getElementById('crumb-status')"
                                    ".textContent"), "Archived")
        sa.archive(self.conn(), "demo", "core", yes=True,
                   caller=sm.board_caller())

    def test_filter_and_task_sheet(self):
        self.b.open("/?project=demo")
        self.wait("!document.getElementById('squad-wrap').hidden")
        opts = self.js("[...document.getElementById('squad').options]"
                       ".map(o => o.value)")
        self.assertIn("web", opts)
        for gone in ("core", "old", "wide"):
            self.assertNotIn(gone, opts)
        tid = [t for t in db.list_tasks(self.conn(), "demo")
               if t.get("squad") == "core"][0]["id"]
        self.js("import('/detail.js').then(m => m.openDetail(%s))"
                % json.dumps(tid))
        self.wait("document.getElementById('detail').open")
        self.wait("[...document.querySelectorAll('#detail-fields dd')]"
                  ".some(n => n.textContent === 'core (archived)')")
        self.b.key("Escape")


if __name__ == "__main__":
    unittest.main()
