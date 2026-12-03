"""Archiving a squad (squad-archive-core; pmtool/squad_archive.py,
squads_archive_cli.py, routes/squad_archive.py, README_AGENTS.md
"Archiving a squad").

- ``pm squad archive|restore`` and every list they change (``pm squad
  list``, ``pm squad ps``, ``pm status --squads``, ``/api/squads``): left
  out by default with a count, ``--archived`` / ``?archived=1`` marked.
- Each guard condition (running lead, unknown liveness, tasks in progress
  or review, unmerged ``squad/NAME``, the lead's unread messages, its open
  question), ``--yes`` and what it records; a refusal logs nothing.
- Each action refused on an archived squad (launch, resume, wake, assign,
  ``--squad`` on a task, thread writes), and what stays readable.
- Who may: you and the PM; never a lead (its own squad or another) nor a
  worker.
- The QA squad, scope ownership and the restore conflict, a project
  rename, a squad removed and added again, gc, Needs you, the Inbox.
- The board API, the Activity feed module, and (PM_BROWSER_TESTS=1) the
  Squads page and the squad filter with an archived squad present.
"""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import types
import unittest
import urllib.parse
from unittest import mock

from pmtool import (cli, db, gc, inbox_feed, qa, squad_archive as sa,
                    squad_messages as sm, squad_reach, squad_runtime,
                    squads)
from tests import repo_template
from tests.board_files import served
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase
from tests.test_squad_messages import ACTORS, QUESTIONS, clean_env
from tests.test_squad_runtime import SquadRuntimeCase

RESTORE_HINT = "pm squad restore api"


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c",
                    "user.name=t"] + list(args), check=True,
                   capture_output=True)


class ArchiveCase(CLITestCase):
    """Project demo in a git repo, squads api (api/**) and web (web/**)."""

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--goal", "ship")
        self.ok(*self.P, "squad", "add", "api", "--goal", "API", "--scope",
                "api/**")
        self.ok(*self.P, "squad", "add", "web", "--scope", "web/**")

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def pfail(self, *argv):
        return self.pm_fail(*self.P, *argv)[1]

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def kinds(self, *kinds):
        c = self.conn()
        return [e for e in reversed(db.list_events(c, "demo", limit=500))
                if e["kind"] in kinds]


class ArchiveAndListsTest(ArchiveCase):
    def test_archive_hides_counts_and_restore_brings_back(self):
        out = self.pm("squad", "archive", "api")
        self.assertIn("archived squad api", out)
        self.assertIn("pm squad restore api brings it back", out)
        # pm squad list: left out, counted, never a silent absence.
        text = self.pm("squad", "list")
        self.assertNotIn("api ", text)
        self.assertIn("web  (idle", text)
        self.assertIn("(1 archived squad not shown: --archived lists it)",
                      text)
        d = self.pj("squad", "list")
        self.assertEqual([s["name"] for s in d["squads"]], ["web"])
        self.assertEqual(d["archived"], {"count": 1, "shown": False})
        d = self.pj("squad", "list", "--archived")
        self.assertEqual([(s["name"], s["archived"]) for s in d["squads"]],
                         [("api", True), ("web", False)])
        self.assertTrue(d["squads"][0]["archived_at"])
        self.assertEqual(d["archived"], {"count": 1, "shown": True})
        self.assertIn("api  (archived ", self.pm("squad", "list",
                                                  "--archived"))
        # One event, with who and the squad row it is for.
        ev = self.kinds("squad_archive")
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["data"]["squad"], ev[0]["data"]["open"],
                          ev[0]["data"]["confirmed"]), ("api", [], False))
        self.assertIn(ev[0]["data"]["by"], ("you", "pm"))
        # Restore: listed again, nothing launched.
        out = self.pm("squad", "restore", "api")
        self.assertIn("restored squad api", out)
        self.assertIn("nothing was launched", out)
        d = self.pj("squad", "list")
        self.assertEqual([s["name"] for s in d["squads"]], ["api", "web"])
        self.assertEqual(d["archived"], {"count": 0, "shown": False})
        self.assertNotIn("archived squad", self.pm("squad", "list"))
        self.assertEqual(len(self.kinds("squad_restore")), 1)
        self.assertEqual(self.kinds("squad", "squad_launch",
                                    "squad_resume")[-1]["kind"], "squad")

    def test_no_squads_left_says_how_many_are_archived(self):
        self.pm("squad", "archive", "api")
        self.pm("squad", "archive", "web")
        self.assertEqual(self.pm("squad", "list").strip(),
                         "no squads (2 archived squads not shown: --archived "
                         "lists them)")

    def test_status_squads_and_ps(self):
        self.pm("task", "add", "a1", "API one", "--squad", "api")
        self.pm("task", "add", "s1", "Supervisor one")
        self.pm("squad", "archive", "api")
        text = self.pm("status", "--squads")
        self.assertIn("demo squads (1), 1 archived not shown (--archived):",
                      text)
        self.assertNotIn("api [", text)
        d = self.pj("status", "--squads")
        names = [r["name"] for r in d["squads"]]
        self.assertEqual(sorted(names), sorted(["web", squads.SUPERVISOR]))
        self.assertEqual(d["archived"], {"count": 1, "shown": False})
        # Its tasks stay its own: never the supervisor's.
        sup = [r for r in d["squads"] if r["supervisor"]][0]
        self.assertEqual(sup["counts"]["backlog"], 1)
        d = self.pj("status", "--squads", "--archived")
        api = [r for r in d["squads"] if r["name"] == "api"][0]
        self.assertTrue(api["archived"])
        self.assertFalse(api["needs_resume"])   # ready a1, but archived
        self.assertIsNone(api["resume_cmd"])
        self.assertIn("api [archived, idle]",
                      self.pm("status", "--squads", "--archived"))
        # pm squad ps
        d = self.pj("squad", "ps")
        self.assertEqual([r["name"] for r in d["squads"]], ["web"])
        self.assertEqual(d["archived"], {"count": 1, "shown": False})
        self.assertIn("(1 archived squad not shown",
                      self.pm("squad", "ps"))
        d = self.pj("squad", "ps", "--archived")
        self.assertEqual([(r["name"], r["archived"]) for r in d["squads"]],
                         [("api", True), ("web", False)])
        self.assertIn("api  (archived; idle)",
                      self.pm("squad", "ps", "--archived"))

    def test_history_stays_readable(self):
        self.pm("task", "add", "a1", "API one", "--squad", "api")
        self.pm("task", "move", "a1", "done")
        c = self.conn()
        sm.say(c, "demo", "api", "Hello lead")
        self.pm("squad", "archive", "api")
        d = self.pj("squad", "show", "api")
        self.assertTrue(d["archived"])
        self.assertEqual([t["slug"] for t in d["tasks"]], ["a1"])
        self.assertTrue(d["rollup"]["archived"])
        self.assertIn("archived: ", self.pm("squad", "show", "api"))
        th = self.pj("squad", "thread", "api", "--no-mark")
        self.assertEqual([m["body"] for m in th["messages"]], ["Hello lead"])
        self.pm("squad", "read", "api")         # read marks still move
        lst = self.pj("task", "list")
        self.assertEqual([t["squad"] for t in lst["tasks"]], ["api"])
        self.assertEqual(self.pj("next", "--squad", "api")["tasks"], [])
        self.assertEqual(self.pj("task", "show", "a1")["squad"], "api")
        self.assertIn("api (archived): 1 message", self.pm("squad",
                                                           "threads"))
        # and the thread summary marks it
        s = {x["squad"]: x for x in sm.summary(c, "demo")["squads"]}
        self.assertTrue(s["api"]["archived"])
        self.assertFalse(s["web"]["archived"])

    def test_already_archived_and_not_archived(self):
        self.pm("squad", "archive", "api")
        err = self.pfail("squad", "archive", "api", "--yes")
        self.assertIn("squad api is already archived", err)
        err = self.pfail("squad", "restore", "web")
        self.assertIn("squad web is not archived", err)
        self.assertEqual(len(self.kinds("squad_archive")), 1)
        self.assertEqual(self.kinds("squad_restore"), [])
        self.assertIn("no squad 'nope'", self.pfail("squad", "archive",
                                                    "nope"))

    def test_removed_and_added_again_is_not_archived(self):
        self.pm("squad", "archive", "web")
        self.pm("squad", "remove", "web")
        self.pm("squad", "add", "web", "--scope", "web/**")
        d = self.pj("squad", "list")
        self.assertEqual([(s["name"], s["archived"]) for s in d["squads"]],
                         [("api", False), ("web", False)])

    def test_rename_keeps_the_archive(self):
        self.pm("squad", "archive", "api")
        self.ok("-p", "demo", "--repo", self.repo, "project", "rename",
                "demo", "svc", "--db-only")
        d = self.j("-p", "svc", "--repo", self.repo, "squad", "list",
                   "--archived")
        self.assertEqual([(s["name"], s["archived"]) for s in d["squads"]],
                         [("api", True), ("web", False)])
        self.assertEqual(
            [s["name"] for s in self.j("-p", "svc", "--repo", self.repo,
                                       "squad", "list")["squads"]], ["web"])
        self.ok("-p", "svc", "--repo", self.repo, "squad", "restore", "api")
        self.assertEqual(len(self.j("-p", "svc", "--repo", self.repo,
                                    "squad", "list")["squads"]), 2)


class GuardTest(ArchiveCase):
    def test_tasks_in_progress_and_review(self):
        self.pm("task", "add", "a1", "One", "--squad", "api")
        self.pm("task", "add", "a2", "Two", "--squad", "api")
        self.pm("task", "add", "a3", "Three", "--squad", "api")
        self.pm("task", "move", "a1", "in_progress")
        self.pm("task", "move", "a2", "review")
        err = self.pfail("squad", "archive", "api")
        self.assertIn("squad api was not archived: 1 thing is still open: "
                      "2 tasks in progress or in review: a1 (in progress), "
                      "a2 (review)", err)
        self.assertIn("`pm squad archive api --yes`", err)
        self.assertEqual(self.kinds("squad_archive"), [])   # nothing logged
        self.assertEqual(len(self.pj("squad", "list")["squads"]), 2)
        out = self.pm("squad", "archive", "api", "--yes")
        self.assertIn("still open, recorded on the archive event:", out)
        self.assertIn("2 tasks in progress or in review", out)
        ev = self.kinds("squad_archive")[0]["data"]
        self.assertTrue(ev["confirmed"])
        self.assertEqual(ev["open"][0]["kind"], "tasks")
        self.assertEqual(ev["open"][0]["tasks"],
                         [{"slug": "a1", "status": "in_progress"},
                          {"slug": "a2", "status": "review"}])
        # The tasks are untouched.
        self.assertEqual(self.pj("task", "show", "a1")["status"],
                         "in_progress")

    def test_unmerged_squad_branch(self):
        git(self.repo, "branch", "squad/api")
        git(self.repo, "checkout", "-q", "squad/api")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "squad work")
        git(self.repo, "checkout", "-q", "main")
        err = self.pfail("squad", "archive", "api")
        self.assertIn("squad/api has 1 commit not in main (pm squad "
                      "integrate api)", err)
        git(self.repo, "merge", "-q", "--ff-only", "squad/api")
        self.pm("squad", "archive", "api")   # merged: nothing open
        # The branch is left alone.
        subprocess.run(["git", "-C", self.repo, "rev-parse", "--verify",
                        "squad/api"], check=True, capture_output=True)

    def test_unread_messages_and_open_question(self):
        c = self.conn()
        sm.say(c, "demo", "api", "Done with the routes", by=sm.LEAD)
        sm.ask(c, "demo", "api", QUESTIONS, by=sm.LEAD)
        with mock.patch.dict(os.environ, clean_env(ACTORS["user"]),
                             clear=True):
            err = self.pfail("squad", "archive", "api")
        self.assertIn("2 things are still open: 2 messages from its lead "
                      "you haven't read (pm squad thread api); its lead's "
                      "questions (round 1) wait on the user's answer (pm "
                      "squad answer api)", err)
        self.assertEqual(sm.needs_you(c, "demo")[0]["squad"], "api")
        with mock.patch.dict(os.environ, clean_env(ACTORS["user"]),
                             clear=True):
            self.pm("squad", "read", "api")
            err = self.pfail("squad", "archive", "api")
            self.assertNotIn("haven't read", err)
            self.assertIn("round 1", err)
            self.pm("squad", "archive", "api", "--yes")
        ev = self.kinds("squad_archive")[0]["data"]
        self.assertEqual([i["kind"] for i in ev["open"]], ["question"])
        # Its question leaves Needs you; restore brings it back.
        self.assertEqual(sm.needs_you(c, "demo"), [])
        self.assertEqual(sm.summary(c, "demo")["questions"], 0)
        self.pm("squad", "restore", "api")
        self.assertEqual(sm.needs_you(c, "demo")[0]["squad"], "api")

    def test_needs_pm_leaves_archived_out(self):
        c = self.conn()
        sm.say(c, "demo", "api", "For the PM", by=sm.LEAD)
        self.assertEqual([x["squad"] for x in squad_reach.for_pm(c, "demo")],
                         ["api"])
        self.pm("squad", "archive", "api", "--yes")
        self.assertEqual(squad_reach.for_pm(c, "demo"), [])

    def test_unknown_liveness_refuses_even_with_yes(self):
        c = self.conn()
        squads.update_squad(c, "demo", "api", status="running", lead_pid=4242)
        with mock.patch.object(squads, "lead_check",
                               return_value=(True, False)):
            err = self.pfail("squad", "archive", "api")
            self.assertIn("pm couldn't check whether its lead (pid 4242) is "
                          "running", err)
            err = self.pfail("squad", "archive", "api", "--yes")
            self.assertIn("try again", err)
        self.assertEqual(self.kinds("squad_archive", "squad_stop"), [])

    def test_no_repo_known_is_an_open_item(self):
        c = self.conn()
        sq = squads.get_squad(c, "demo", "api")
        items = sa.open_items(c, "demo", sq, repo=None)
        self.assertEqual([i["kind"] for i in items], ["branch_unchecked"])
        self.assertEqual(sa.open_items(c, "demo", sq, repo=self.repo), [])


class RefusedWhileArchivedTest(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.pm("task", "add", "a1", "API one", "--squad", "api")
        self.pm("task", "add", "s1", "Loose one")
        c = self.conn()
        squads.update_squad(c, "demo", "api", lead_session=(
            "11111111-2222-4333-8444-555555555555"))
        self.pm("squad", "archive", "api")

    def test_each_action_names_restore(self):
        for argv in (("squad", "launch", "api", "--goal", "g"),
                     ("squad", "launch", "api", "--dry-run"),
                     ("squad", "resume", "api"),
                     ("squad", "wake", "api"),
                     ("squad", "assign", "s1", "api"),
                     ("task", "add", "a2", "New", "--squad", "api"),
                     ("task", "update", "s1", "--squad", "api"),
                     ("squad", "say", "api", "hello")):
            with self.subTest(argv=argv):
                err = self.pfail(*argv)
                self.assertIn("squad api is archived: restore it first with "
                              "`pm squad restore api`", err)
        c = self.conn()
        with self.assertRaises(squads.Archived):
            sm.ask(c, "demo", "api", QUESTIONS, by=sm.LEAD)
        self.assertIsNone(db.get_task(c, "demo", "a2"))
        self.assertIsNone(db.get_task(c, "demo", "s1")["squad"])
        self.assertEqual(sm.view(c, "demo", "api")["total"], 0)
        self.assertEqual(self.kinds("squad_launch", "squad_resume",
                                    "squad_wake", "squad_message"), [])

    def test_its_own_tasks_keep_it_and_can_leave(self):
        self.pm("task", "move", "a1", "in_progress")
        self.pm("task", "update", "a1", "--squad", "api", "--title", "Kept")
        self.assertEqual(self.pj("task", "show", "a1")["squad"], "api")
        self.pm("task", "update", "a1", "--squad", "web")
        self.assertEqual(self.pj("task", "show", "a1")["squad"], "web")

    def test_wake_core_never_wakes(self):
        ctx = types.SimpleNamespace(conn=self.conn(), project="demo",
                                    repo=self.repo)
        c = ctx.conn
        out = squad_reach.wake(ctx, "api", by="pm")
        self.assertFalse(out["woken"])
        self.assertIn(RESTORE_HINT, out["why"])
        self.assertEqual(squads.get_squad(c, "demo", "api")["status"], "idle")

    def test_scope_owns_nothing_and_comes_back(self):
        self.assertEqual(self.pj("squad", "which", "api/x.py")["squad"], None)
        self.assertEqual(self.pj("squad", "which", "web/x.js")["squad"],
                         "web")
        self.pm("squad", "restore", "api")
        self.assertEqual(self.pj("squad", "which", "api/x.py")["squad"],
                         "api")

    def test_restore_refused_when_another_squad_took_the_paths(self):
        self.pm("squad", "add", "api2", "--scope", "api/**")
        err = self.pfail("squad", "restore", "api")
        self.assertIn("squad api was not restored: another squad took its "
                      "paths while it was archived: api/** is also owned "
                      "by squad api2", err)
        self.assertEqual(self.kinds("squad_restore"), [])
        # A tie on a path is a conflict too.
        self.pm("squad", "update", "api2", "--scope", "api/x.py")
        self.pm("squad", "update", "api", "--scope", "api/?.py")
        err = self.pfail("squad", "restore", "api")
        self.assertIn("api/?.py and api/x.py of squad api2 tie on api/x.py",
                      err)
        # Change the archived squad's scope, then it restores, with a
        # warning for a glob that only overlaps.
        self.pm("squad", "update", "api", "--scope", "api/v2/**")
        self.pm("squad", "update", "api2", "--scope", "api/**")
        d = self.pj("squad", "restore", "api")
        self.assertEqual(d["overlaps"], [{"squad": "api2",
                                          "glob": "api/v2/**",
                                          "theirs": "api/**"}])
        self.pm("squad", "archive", "api")
        self.assertIn("warning: api/v2/** shares paths with api/** of "
                      "squad api2", self.pm("squad", "restore", "api"))
        self.assertEqual(self.pj("squad", "which", "api/v2/a.py")["squad"],
                         "api")

    def test_review_scope_check_skips_an_archived_squad(self):
        c = self.conn()
        ctx = types.SimpleNamespace(conn=c, project="demo")
        t = db.get_task(c, "demo", "a1")
        r = cli._scope_check(ctx, t, ["web/x.js"])
        self.assertEqual(r["out_of_scope"], [])
        self.assertIn("archived", r["note"])

    def test_gc_keeps_treating_it_as_a_squad(self):
        ctx = types.SimpleNamespace(conn=self.conn(), project="demo")
        names = gc._squad_names(ctx)
        self.assertIn("api", names)
        wt = {"branch": "squad/api", "path": "/x/_squad-api"}
        self.assertEqual(gc.squad_of(wt, names), "api")


class QASquadTest(ArchiveCase):
    def test_qa_squad_while_qa_is_on(self):
        self.pm("project", "set", "--qa")
        err = self.pfail("squad", "archive", "qa", "--yes")
        self.assertIn("squad qa is the project's QA squad and QA is on: "
                      "turn QA off first (pm project set --no-qa)", err)
        self.pm("project", "set", "--no-qa")
        self.pm("squad", "archive", "qa")
        # It can't become the QA squad again while archived.
        err = self.pfail("project", "set", "--qa")
        self.assertIn("squad qa is archived: restore it first", err)
        # Turned on behind its back (the prefs): a close says why no task.
        c = self.conn()
        from pmtool import prefs
        prefs.set_pref(c, "project", qa.KEY_ENABLED, True, "demo")
        db.add_sprint(c, "demo", "S1")
        db.start_sprint(c, "demo", "S1")
        db.close_sprint(c, "demo", "S1")
        q = qa.plan_after_close(c, "demo", "S1")
        self.assertIsNone(q["task"])
        self.assertIn("squad qa is archived", q["reason"])
        self.assertIn("pm qa plan S1", q["reason"])


WHO = dict(ACTORS, lead_api={"PM_AGENT": "1", "PM_SQUAD": "api"})


class RightsTest(ArchiveCase):
    def run_as(self, who, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, clean_env(WHO[who]), clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(list(self.P) + list(argv))
        return rc, err.getvalue()

    def test_who_may_archive_and_restore(self):
        for who in ("lead_api", "lead", "lead0", "worker", "assistant"):
            with self.subTest(who=who):
                rc, err = self.run_as(who, "squad", "archive", "api", "--yes")
                self.assertEqual(rc, 2, err)
                self.assertIn("`pm squad archive` is for you or the PM", err)
                if who.startswith("lead"):
                    self.assertIn("a squad lead doesn't archive squads, its "
                                  "own or another", err)
        self.assertEqual(self.kinds("squad_archive"), [])
        rc, err = self.run_as("user", "squad", "archive", "api")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.kinds("squad_archive")[0]["data"]["by"], "you")
        for who in ("lead_api", "worker"):
            with self.subTest(who=who, action="restore"):
                rc, err = self.run_as(who, "squad", "restore", "api")
                self.assertEqual(rc, 2, err)
                self.assertIn("`pm squad restore` is for you or the PM", err)
        rc, err = self.run_as("pm", "squad", "restore", "api")  # hosts off
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.kinds("squad_restore")[0]["data"]["by"], "pm")


class InboxTest(ArchiveCase):
    def test_archive_resolves_needs_a_resume(self):
        c = self.conn()
        db.log_event(c, "demo", "squad_exit", None,
                     {"squad": "api", "stop_reason": "budget"})
        items = {i["key"] for i in inbox_feed.build(c, "demo")[0]}
        self.assertIn("squad:api", items)
        self.pm("squad", "archive", "api")
        items = {i["key"] for i in inbox_feed.build(c, "demo")[0]}
        self.assertNotIn("squad:api", items)


class RunningLeadTest(SquadRuntimeCase):
    """A real (fake) lead: the guard, --yes stops it, nothing restarts."""

    def test_running_lead_then_yes_stops_it(self):
        d = self.launch()
        pid = d["pid"]
        out, err = self.pfail("squad", "archive", "api")
        self.assertIn("its lead is running (pid %s)" % pid, err)
        self.assertEqual(self.events("squad_archive"), [])
        self.assertTrue(squad_runtime.pid_exists(pid))
        out = self.pm("squad", "archive", "api", "--yes")
        self.assertIn("archived squad api", out)
        self.assertIn("stopped its lead (pid %s" % pid, out)
        self.assertIs(squad_runtime.lead_check(pid), False)
        self.assertEqual(self.pj("squad", "show", "api")["status"],
                         "stopped")
        stop = self.events("squad_stop")
        arch = self.events("squad_archive")
        self.assertEqual(len(stop), 1)
        self.assertEqual(len(arch), 1)
        self.assertGreater(arch[0]["id"], stop[0]["id"])
        self.assertEqual(arch[0]["data"]["stopped"]["pid"], pid)
        self.assertEqual([i["kind"] for i in arch[0]["data"]["open"]],
                         ["lead_running"])
        # Launch and resume refused; logs and ps --archived still read.
        for argv in (("squad", "launch", "api"), ("squad", "resume", "api")):
            _, err = self.pfail(*argv)
            self.assertIn(RESTORE_HINT, err)
        self.assertTrue(self.pj("squad", "logs", "api")["lines"])
        ps = self.pj("squad", "ps", "--archived")["squads"][0]
        self.assertEqual((ps["name"], ps["archived"], ps["status"]),
                         ("api", True, "stopped"))
        self.assertEqual(self.pj("squad", "ps")["squads"], [])
        # Restored: it launches again.
        self.pm("squad", "restore", "api")
        self.launch()


class ArchiveApiTest(ServerTestCase):
    """The board's routes, as you."""

    def setUp(self):
        super().setUp()
        # A checkout of the project with no squad branches: nothing
        # unmerged (the guard's branch check has a repo to read).
        repo = repo_template.init_repo_committed(
            os.path.join(self.tmp_dir(), "repo"), "README", "hi\n", "init")
        p = mock.patch("pmtool.routes.squad_archive._repo",
                       return_value=repo)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        squads.add_squad(conn, "alpha", "front", scope=["web/**"])
        squads.add_squad(conn, "alpha", "back", scope=["srv/**"])
        db.add_task(conn, "alpha", "css", "Style it", squad="front")
        db.add_task(conn, "alpha", "db", "Schema", squad="back")
        db.add_task(conn, "alpha", "ci", "CI")
        db.update_task(conn, "alpha", "css", status="review")
        conn.close()

    def tmp_dir(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return os.path.realpath(d.name)

    def names(self, data):
        return [r["name"] for r in data["squads"]]

    def test_archive_list_flag_restore(self):
        d = self.get("/api/squads/alpha/front/archive")
        self.assertEqual((d["squad"], d["archived"], d["refused"]),
                         ("front", False, None))
        self.assertEqual([i["kind"] for i in d["open"]], ["tasks"])
        r, body = self.request("POST", "/api/squads/alpha/front/archive",
                               body={})
        self.assertEqual(r.status, 409)
        body = json.loads(body)
        self.assertEqual(body["reason"], "open")
        self.assertIn("css (review)", body["error"])
        self.assertEqual(body["open"][0]["tasks"],
                         [{"slug": "css", "status": "review"}])
        self.assertEqual(self.names(self.get("/api/squads?project=alpha")),
                         ["back", "front", squads.SUPERVISOR])
        before = self.get("/api/squads?project=alpha")["squads"][-1]["total"]
        d = self.post("/api/squads/alpha/front/archive", {"confirm": True})
        self.assertTrue(d["squad"]["archived"])
        self.assertTrue(d["archived_at"])
        self.assertIsNone(d["stopped"])
        # Left out by default, counted and named; ?archived=1 marks it.
        d = self.get("/api/squads?project=alpha")
        self.assertEqual(self.names(d), ["back", squads.SUPERVISOR])
        self.assertEqual(d["archived"], {"count": 1, "shown": False,
                                         "names": ["front"]})
        sup = d["squads"][-1]
        self.assertEqual(sup["total"], before)   # css stays front's
        d = self.get("/api/squads?project=alpha&archived=1")
        self.assertEqual(self.names(d), ["back", "front", squads.SUPERVISOR])
        self.assertTrue([r for r in d["squads"]
                         if r["name"] == "front"][0]["archived"])
        self.assertTrue(d["archived"]["shown"])
        r, _ = self.request("GET", "/api/squads?project=alpha&archived=x")
        self.assertEqual(r.status, 400)
        # Still readable: its row, its tasks, its thread.
        row = self.get("/api/squads/alpha/front")["squad"]
        self.assertTrue(row["archived"])
        tasks = self.get("/api/tasks?project=alpha&squad=front")["tasks"]
        self.assertEqual([t["slug"] for t in tasks], ["css"])
        sup = urllib.parse.quote(squads.SUPERVISOR)
        tasks = self.get("/api/tasks?project=alpha&squad=" + sup)["tasks"]
        self.assertNotIn("css", [t["slug"] for t in tasks])
        self.assertIn("ci", [t["slug"] for t in tasks])
        self.assertEqual(self.get("/api/squads/alpha/front/messages")
                         ["total"], 0)
        # Writes to its thread: 409 with the sentence.
        r, body = self.request("POST", "/api/squads/alpha/front/messages",
                               body={"body": "hi"})
        self.assertEqual(r.status, 409)
        self.assertIn("pm squad restore front", json.loads(body)["error"])
        # Archiving again / restoring
        r, body = self.request("POST", "/api/squads/alpha/front/archive",
                               body={"confirm": True})
        self.assertEqual((r.status, json.loads(body)["reason"]),
                         (409, "archived"))
        self.assertEqual(self.get("/api/squads/alpha/front/archive")
                         ["refused"]["reason"], "archived")
        d = self.post("/api/squads/alpha/front/restore", {})
        self.assertFalse(d["squad"]["archived"])
        self.assertEqual(d["overlaps"], [])
        r, body = self.request("POST", "/api/squads/alpha/front/restore",
                               body={})
        self.assertEqual((r.status, json.loads(body)["reason"]),
                         (409, "not_archived"))

    def test_restore_conflict_and_bad_input(self):
        self.post("/api/squads/alpha/back/archive", {"confirm": True})
        conn = db.connect()
        squads.add_squad(conn, "alpha", "srv2", scope=["srv/**"])
        conn.close()
        r, body = self.request("POST", "/api/squads/alpha/back/restore",
                               body={})
        body = json.loads(body)
        self.assertEqual((r.status, body["reason"]), (409, "scope"))
        self.assertEqual(body["conflicts"], [{"squad": "srv2",
                                              "glob": "srv/**",
                                              "theirs": "srv/**"}])
        for bad in ({"confirm": "yes"}, {"force": True}):
            r, _ = self.request("POST", "/api/squads/alpha/back/archive",
                                body=bad)
            self.assertEqual(r.status, 400)
        self.error("POST", "/api/squads/alpha/nope/archive", 404,
                   body={})
        self.error("GET", "/api/squads/nope/back/archive", 404)

    def test_qa_squad_refused(self):
        conn = db.connect()
        qa.configure(conn, "alpha", enabled=True)
        conn.close()
        r, body = self.request("POST", "/api/squads/alpha/qa/archive",
                               body={"confirm": True})
        body = json.loads(body)
        self.assertEqual((r.status, body["reason"]), (409, "qa"))
        self.assertEqual(self.get("/api/squads/alpha/qa/archive")
                         ["refused"]["reason"], "qa")


class FeedModuleTest(unittest.TestCase):
    def test_sentences_registered(self):
        js = served("squad-archive-feed.js")
        self.assertIn('eventKind("squad_archive"', js)
        self.assertIn('eventKind("squad_restore"', js)
        # Both refetch the board: neither quiet nor off the board.
        self.assertNotIn("quiet:", js)
        self.assertNotIn("board: false", js)
        self.assertTrue(js.startswith("// PM local board: "))

    def test_poll_keeps_archived_tasks_off_the_supervisor_board(self):
        js = served("poll.js")
        self.assertIn("state.squadArchived = ((res[3] || {}).archived || "
                      "{}).names || [];", js)
        self.assertIn("return row ? !!row.supervisor : (state.squadArchived "
                      "|| []).indexOf(t.squad) < 0;", js)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class ArchivedSquadInChromeTest(unittest.TestCase):
    """The Squads page, the board's squad filter and an archived squad's
    own board load with an archived squad present (demo: web, core; core
    archived)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser

        def prepare(conn):
            sa.archive(conn, "demo", "core", yes=True,
                       caller=sm.board_caller())
        cls.b = Browser(cls, n_tasks=12, prepare=prepare)
        cls.b.cdp.call("Runtime.enable")

    def errors(self):
        return self.b.js("window.__errs ? window.__errs.length : 0")

    def test_pages_load(self):
        b = self.b
        b.size(1440, 900)
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "window.__errs = []; window.addEventListener('error', e => "
            "window.__errs.push(String(e.message)));"
            "window.addEventListener('unhandledrejection', e => "
            "window.__errs.push(String(e.reason)));"))
        b.open("/squads?project=demo")
        b.wait("document.querySelectorAll('#squads-grid > *').length > 0", 10)
        cards = b.js("[...document.querySelectorAll('#squads-grid h2, "
                     "#squads-grid h3')].map(n => n.textContent.trim())")
        self.assertTrue(any("web" in c for c in cards), cards)
        self.assertFalse(any(c.startswith("core") for c in cards), cards)
        self.assertIn("1 squad", b.js("document.getElementById("
                                      "'squads-summary').textContent"))
        b.shot("squad-archive-squads-page")
        b.open("/?project=demo")
        b.wait("!document.getElementById('squad-wrap').hidden", 10)
        opts = b.js("[...document.getElementById('squad').options]"
                    ".map(o => o.value)")
        self.assertIn("web", opts)
        self.assertNotIn("core", opts)
        # An archived squad's own board still loads, with its tasks.
        b.open("/squad/core?project=demo")
        b.wait("document.querySelectorAll('#board .card').length > 0", 10)
        self.assertTrue(b.js("document.getElementById('squad-missing')"
                             ".hidden"))
        b.shot("squad-archive-own-board")
        self.assertEqual(self.errors(), 0, b.js("window.__errs"))


if __name__ == "__main__":
    unittest.main()
