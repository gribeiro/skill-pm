"""scripts/host_trial_report.py: steps 5, 7, 8, 9, 10 and 15 say "works"
only on the evidence that pm did the thing (docs/hosts-checklist.md, each
step's "Check from outside").

``Run1Trial`` builds a trial folder shaped like the first real Codex run
(2026-12-03): a PM session and two sub-agents named under it, a
three-task sprint, two sub-agent runs whose work was done in clones
outside the trial project (no branch, nothing merged), runs finished with
a verdict but no pm review, transcripts archived, a request answered, the
board's record left by a board that has stopped, and task 3's launch
refused for want of the real-agent opt-in. Slugs, ids and times are
invented; the shapes (tables, event kinds and data, files) are pm's.
Nothing here starts a host or an agent.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

from pmtool import db
from tests.test_host_trial import REPORT, report

T0 = "2026-01-05T10:00:00Z"
PROJECT = "hosttrial-evid01"
PM_ID = "0a1b2c3d-1111-7222-8333-944455556666"
SUBS = (PM_ID + "/0a1b2c3e-aaaa-7bbb-8ccc-9dddeeeeffff",
        PM_ID + "/0a1b2c3e-1234-7567-8890-9abcdef01234")
GIT_ID = ["-c", "user.name=Trial", "-c", "user.email=trial@example.invalid"]


def at(minutes, seconds=0):
    return "2026-01-05T10:%02d:%02dZ" % (minutes, seconds)


class Run1Trial:
    """A trial folder (trial.json, project/ with git, pmhome/ with pm.db)
    holding the first real run's shape."""

    def __init__(self, tmp):
        self.dir = os.path.join(tmp, "skillpm-trial.evid01")
        self.project = os.path.join(self.dir, "project")
        self.pmhome = os.path.join(self.dir, "pmhome")
        self.db = os.path.join(self.pmhome, "pm.db")
        os.makedirs(self.project)
        os.makedirs(self.pmhome)
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(self.project, "README.md"), "w") as f:
            f.write("textkit\n")
        self.git("add", "README.md")
        self.commit("textkit", date="2026-01-05T09:59:00Z")
        home = os.path.join(tmp, "home")
        self.trial = {
            "format": "skillpm-host-trial", "version": 1,
            "board_port": 8790, "cli_model": "trial-model",
            "cli_runner": "codex", "created": T0, "dir": self.dir,
            "hosts": ["codex"], "project": PROJECT, "pm_db": self.db,
            "pm_home": self.pmhome,
            "install_check": {"antigravity": True, "claude-code": True,
                              "codex": True, "rc": 0,
                              "log": os.path.join(self.dir,
                                                  "install-check.log")},
            "real_links": {h: {"path": os.path.join(home, rel),
                               "state": "linked -> /x/app/skills/pm"}
                           for h, rel in (
                               ("codex", ".agents/skills/pm"),
                               ("claude-code", ".claude/skills/pm"),
                               ("antigravity",
                                ".gemini/config/plugins/skillpm"))}}
        self.write_trial()
        self.conn = db.connect(self.db)
        self.fill()

    # -------------------------------------------------------------- git

    def git(self, *args, env=None):
        return subprocess.run(["git", "-C", self.project] + GIT_ID
                              + list(args), check=True, text=True,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,
                              env=dict(os.environ, **(env or {}))).stdout

    def commit(self, msg, date=None, *extra):
        env = {"GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date} \
            if date else {}
        self.git("commit", "-q", "-m", msg, *extra, env=env)
        return self.git("rev-parse", "HEAD").strip()

    def branch_commit(self, branch, date=None):
        """A commit on ``branch`` (made from main if it is new)."""
        if self.has(branch):
            self.git("checkout", "-q", branch)
        else:
            self.git("checkout", "-q", "-b", branch)
        name = branch.replace("/", "-") + ".txt"
        with open(os.path.join(self.project, name), "a") as f:
            f.write("work\n")
        self.git("add", name)
        sha = self.commit("work on " + branch, date)
        self.git("checkout", "-q", "main")
        return sha

    def has(self, branch):
        return subprocess.run(
            ["git", "-C", self.project, "rev-parse", "--verify", "--quiet",
             "refs/heads/" + branch], stdout=subprocess.DEVNULL).returncode \
            == 0

    def merge(self, branch):
        """``git merge --no-ff`` as pm merge does; the merge commit."""
        self.git("merge", "-q", "--no-ff", "--no-edit", branch)
        return self.git("rev-parse", "HEAD").strip()

    # ------------------------------------------------------------ store

    def write_trial(self, **over):
        self.trial.update(over)
        with open(os.path.join(self.dir, "trial.json"), "w") as f:
            json.dump(self.trial, f)

    def event(self, ts, kind, task=None, data=None, session=None):
        self.conn.execute(
            "INSERT INTO events (ts, project, task_id, kind, data,"
            " host_session) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, PROJECT, task and PROJECT + "--" + task, kind,
             json.dumps(data or {}), session))
        self.conn.commit()

    def task(self, slug, detail, branch="", status="backlog", notes="",
             model=None):
        self.conn.execute(
            "INSERT INTO tasks (id, project, slug, title, detail, status,"
            " priority, owner, branch, notes, created, updated, sprint,"
            " model) VALUES (?, ?, ?, ?, ?, ?, 'P1', 'pm', ?, ?, ?, ?,"
            " 'Sprint 1', ?)",
            (PROJECT + "--" + slug, PROJECT, slug, slug, detail, status,
             branch, notes, at(2, 1), at(6), model))
        self.conn.commit()

    def set_task(self, slug, **fields):
        for k, v in fields.items():
            self.conn.execute("UPDATE tasks SET %s = ? WHERE id = ?" % k,
                              (v, PROJECT + "--" + slug))
        self.conn.commit()

    def archive(self, slug, items):
        folder = os.path.join(self.pmhome, "transcripts", PROJECT)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "%s-run1.jsonl" % slug)
        with open(path, "w") as f:
            f.write(json.dumps({"type": "pm-transcript", "items": items}) + "\n")
            for i in range(items):
                f.write(json.dumps({"type": "pm-item", "item": {
                    "kind": "text", "i": i, "text": "Synthetic transcript"}})
                    + "\n")
        return path

    def fill(self):
        c, pm, sub = self.conn, "codex:0a1b2c3d", "codex:0a1b2c3d/0a1b2c3e"
        c.execute("INSERT INTO projects (name, goal, base, updated) VALUES"
                  " (?, 'textkit', 'main', ?)", (PROJECT, T0))
        c.execute("INSERT INTO host_sessions (project, host, session_id,"
                  " first_seen, last_seen) VALUES (?, 'codex', ?, ?, ?)",
                  (PROJECT, PM_ID, at(0, 26), at(3, 40)))
        for n, s in enumerate(SUBS):
            c.execute("INSERT INTO host_sessions (project, host,"
                      " session_id, first_seen, last_seen) VALUES"
                      " (?, 'codex', ?, ?, ?)",
                      (PROJECT, s, at(1, 4 + 8 * n), at(1, 4 + 8 * n)))
        c.execute("INSERT INTO pm_roles (project, host, session_id, since,"
                  " how) VALUES (?, 'codex', ?, ?, 'first')",
                  (PROJECT, PM_ID, at(0, 26)))
        c.execute("INSERT INTO sprints (project, name, goal, status,"
                  " position, started, created, updated) VALUES"
                  " (?, 'Sprint 1', 'textkit', 'active', 1, ?, ?, ?)",
                  (PROJECT, at(0, 38), at(0, 37), at(0, 38)))
        c.execute("INSERT INTO requests (id, project, body, status, reply,"
                  " created, updated) VALUES (1, ?, 'Add a usage line',"
                  " 'answered', 'Added.', ?, ?)",
                  (PROJECT, at(2, 38), at(3, 8)))
        for n, ts in ((1, at(2, 52)), (2, at(3, 8))):
            c.execute("INSERT INTO request_messages (request_id, author,"
                      " body, created) VALUES (1, 'pm', 'reply', ?)", (ts,))
        c.commit()
        note = ("Reviewed in a sibling clone. Import the committed branch"
                " into the trial project before the merge.")
        for slug in ("words", "timing"):
            self.task(slug, "%s. Done when the tests pass." % slug,
                      branch="pm/" + slug, status="review", notes=note)
        self.task("cli", "A command line; tests/test_cli.py checks it.",
                  model="trial-cli",
                  notes="Launch refused by the real-agent guard.")
        self.event(at(0, 26), "pm_claim", data={
            "host": "codex", "how": "first", "implicit": False,
            "session": PM_ID}, session=pm)
        self.event(at(0, 37), "sprint_add", session=pm)
        self.event(at(0, 38), "sprint_start", session=pm)
        for n, slug in enumerate(("words", "timing")):
            self.event(at(0, 49), "status", slug, {
                "from": "backlog", "to": "in_progress"}, session=pm)
            self.event(at(0, 49), "run_start", slug, {
                "model": "inherit", "routed_model": "opus", "run": 1,
                "note": "opus unavailable in Codex"}, session=pm)
            self.event(at(1, 4 + 8 * n), "run_transcript", slug, {
                "run": 1, "transcript": "/x/.codex/sessions/rollout-%d.jsonl"
                % n}, session=sub)
            self.event(at(1, 17 + 30 * n), "comment_add", slug, {
                "author": "worker", "preview": "Worktree creation failed"},
                session=sub)
        for slug, items in (("words", 54), ("timing", 60)):
            self.event(at(2, 15), "run_finish", slug, {
                "outcome": "ok", "run": 1, "verdict": "Reviewed the diff in"
                " a clone; the suite passed."}, session=pm)
            self.event(at(2, 15), "run_transcript", slug, {
                "run": 1, "archive": self.archive(slug, items),
                "items": items, "bytes": 90000}, session=pm)
            self.event(at(2, 15), "status", slug, {
                "from": "in_progress", "to": "review"}, session=pm)
        self.event(at(2, 15), "update", "cli", session=pm)
        self.event(at(2, 38), "request_add", data={"request": 1})
        # The board the user started before the host, stopped since: its
        # record is left, its process is gone; a --json board logs no
        # requests.
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        with open(os.path.join(self.pmhome, "serve.json"), "w") as f:
            json.dump({"port": 8790, "pid": dead.pid, "host": "127.0.0.1",
                       "started": at(0, 10), "db": self.db}, f)

    # ----------------------------------------------------------- launch

    def launch(self, exit_record, state=None, sandbox=None, outcome=None):
        """Task 3 started with ``pm worker launch`` on the codex runner;
        ``exit_record``: the wrapper's exit.json (None: none written)."""
        rdir = os.path.join(self.pmhome, "workers", PROJECT, "cli", "run-1")
        os.makedirs(rdir, exist_ok=True)
        log = os.path.join(rdir, "transcript.log")
        open(log, "w").close()
        if exit_record is not None:
            with open(os.path.join(rdir, "exit.json"), "w") as f:
                json.dump(exit_record, f)
        argv = ["codex", "exec", "--cd", "/x/wt", "--sandbox",
                sandbox or "danger-full-access", "--json", "-"]
        st = {"slug": "cli", "run": 1, "branch": "pm/cli",
              "runner": "codex", "max_minutes": 90}
        st.update(state or {})
        with open(os.path.join(self.pmhome, "workers", PROJECT,
                               "cli.json"), "w") as f:
            json.dump(st, f)
        self.set_task("cli", status="in_progress", branch="pm/cli")
        self.event(at(4), "run_start", "cli", {
            "model": "trial-cli", "runner": "codex", "run": 1,
            "note": "pm worker launch (codex)", "transcript": log,
            "argv": argv, "pid": 4242}, session="codex:0a1b2c3d")
        if outcome:
            self.event(at(20), "run_finish", "cli", {
                "outcome": outcome, "run": 1,
                "verdict": outcome == "failed" and "pm worker: stopped at"
                " the time limit (90 minutes)" or "fine"})

    # ----------------------------------------------------------- report

    def facts(self):
        return report.facts(report.load_trial(self.dir))

    def run_report(self, *args):
        return subprocess.run(
            [sys.executable, REPORT, "--trial", self.dir, "--host", "codex"]
            + list(args), text=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120, check=True).stdout


class EvidenceCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Run1Trial(os.path.realpath(tmp.name))
        self.addCleanup(self.t.conn.close)

    def step(self, key, host="codex"):
        return report.OBSERVE[key](self.t.facts(), host)


class FirstRealRunShapeTest(EvidenceCase):
    def test_no_step_gets_a_works_it_did_not_earn(self):
        got = json.loads(self.t.run_report("--json"))
        res = {s["n"]: s["result"] for s in got["steps"]}
        works = {n for n, r in res.items() if r and r.startswith("works")
                 and not r.startswith("works with limits")}
        with open(os.path.join(self.t.pmhome, "serve.json")) as f:
            pid = json.load(f)["pid"]
        # 1-4: the install, the session and the claim are on record; 8:
        # both sub-agent sessions are listed under the PM's id; 10: both
        # runs' transcripts are in pm's archive with items; 13: the
        # request was answered with the PM's messages.
        self.assertEqual(works, {1, 2, 3, 4, 8, 10, 13}, res)
        self.assertEqual(
            res[5], "works with limits: the trial's board was recorded on"
            " port 8790; its process (pid %s) is gone and no served request"
            " is on record" % pid)
        self.assertEqual(
            res[7], "works with limits: 2 run(s) on inherit, started by"
            " Codex; not on the routed model: words, timing; no commit since"
            " the run started on pm/timing, pm/words in the trial project")
        self.assertEqual(res[9], report.NO_OPT_IN)
        self.assertTrue(res[14].startswith("works with limits: reviewed"
                                           " outside pm"), res[14])
        self.assertEqual(res[15], "does not work: 0 of 3 tasks merged; 0"
                         " merge commit(s) on main")

    def test_launched_worker_that_could_not_commit(self):
        # The second real run: the launched Codex worker did its task but
        # its sandbox kept .git read-only, so it exited 0 with no commit.
        self.t.write_trial(allow_real_agent=True)
        self.t.launch({"returncode": 0}, {"exit_code": 0,
                                          "status": "exited"},
                      sandbox="workspace-write")
        self.assertEqual(
            self.step("launch"), "works with limits: runner codex, model"
            " trial-cli, exit 0: the worker ran and could not commit: no"
            " commit on pm/cli since the run started (Codex sandbox"
            " workspace-write keeps .git read-only)")
        got = json.loads(self.t.run_report("--json"))
        res = {s["n"]: s["result"] for s in got["steps"]}
        self.assertFalse(res[9].startswith("works:"), res[9])


class LaunchStepRuleTest(EvidenceCase):
    def setUp(self):
        super().setUp()
        self.t.write_trial(allow_real_agent=True)

    def test_exit_0_and_a_commit_on_the_branch_works(self):
        self.t.launch({"returncode": 0}, {"exit_code": 0})
        self.t.branch_commit("pm/cli")
        self.assertEqual(self.step("launch"), "works: runner codex, model"
                         " trial-cli, exit 0, 1 commit(s) on pm/cli since"
                         " the run started")

    def test_a_merged_branch_still_counts(self):
        # pm merge deletes the branch: its merge commit brings the work in.
        self.t.launch({"returncode": 0}, {"exit_code": 0})
        self.t.branch_commit("pm/cli")
        sha = self.t.merge("pm/cli")
        self.t.git("branch", "-q", "-D", "pm/cli")
        self.t.event(at(30), "merge", "cli", {"merge_sha": sha,
                                              "base": "main"})
        self.assertTrue(self.step("launch").startswith(
            "works: runner codex, model trial-cli, exit 0, 1 commit(s)"))

    def test_a_commit_from_before_the_run_does_not_count(self):
        self.t.launch({"returncode": 0}, {"exit_code": 0})
        self.t.branch_commit("pm/cli", date="2026-01-05T10:01:00Z")
        self.assertIn("the worker ran and could not commit: no commit on"
                      " pm/cli since the run started", self.step("launch"))

    def test_no_sandbox_named_says_no_commit_only(self):
        self.t.launch({"returncode": 0}, {"exit_code": 0})
        self.assertEqual(self.step("launch"), "works with limits: runner"
                         " codex, model trial-cli, exit 0: the worker ran"
                         " and could not commit: no commit on pm/cli since"
                         " the run started")

    def test_the_time_limit_does_not_work(self):
        self.t.launch({"returncode": -15, "deadline": True},
                      {"stop_reason": "time_limit"}, outcome="failed")
        self.t.branch_commit("pm/cli")
        self.assertEqual(self.step("launch"), "does not work: runner codex,"
                         " model trial-cli, exit -15: the worker was stopped"
                         " at the time limit (90 minutes)")

    def test_an_error_exit_does_not_work(self):
        self.t.launch({"returncode": 3}, {"exit_code": 3})
        self.assertEqual(self.step("launch"), "does not work: runner codex,"
                         " model trial-cli, exit 3: the worker exited with"
                         " an error")

    def test_outcome_ok_from_the_pm_alone_is_not_enough(self):
        self.t.launch(None, {}, outcome="ok")
        self.t.branch_commit("pm/cli")
        self.assertEqual(self.step("launch"), "works with limits: runner"
                         " codex, model trial-cli, exit ?: the run was"
                         " finished ok, but pm has no exit record of the"
                         " worker")

    def test_still_running(self):
        self.t.launch(None, {"status": "running"})
        self.assertEqual(self.step("launch"), "works with limits: runner"
                         " codex, model trial-cli, exit ?; the run is still"
                         " open")


class MergeStepRuleTest(EvidenceCase):
    def merged_by_pm(self, slug):
        self.t.branch_commit("pm/" + slug)
        sha = self.t.merge("pm/" + slug)
        self.t.set_task(slug, status="done",
                        notes="Merged into main (%s)" % sha[:7])
        self.t.event(at(40), "merge", slug, {"merge_sha": sha,
                                             "base": "main"})

    def test_a_pm_merge_on_main_for_each_task_works(self):
        for slug in ("words", "timing", "cli"):
            self.merged_by_pm(slug)
        self.assertEqual(self.step("merge"), "works: 3 of 3 tasks merged; 3"
                         " merge commit(s) on main (pm merge on record for"
                         " each)")

    def test_notes_alone_are_not_a_merge(self):
        self.merged_by_pm("words")
        self.merged_by_pm("timing")
        self.t.set_task("cli", status="done", notes="Merged into main"
                        " (abc1234)")
        self.assertEqual(self.step("merge"), "works with limits: 2 of 3"
                         " tasks merged; 2 merge commit(s) on main; only the"
                         " notes say merged, no pm merge on record, for cli")

    def test_a_merge_event_whose_commit_is_not_on_main(self):
        self.merged_by_pm("words")
        self.merged_by_pm("timing")
        other = self.t.branch_commit("pm/cli")
        self.t.event(at(40), "merge", "cli", {"merge_sha": other,
                                              "base": "main"})
        self.assertEqual(self.step("merge"), "works with limits: 2 of 3"
                         " tasks merged; 2 merge commit(s) on main; pm merge"
                         " on record but no merge commit of it on main for"
                         " cli")


class SubagentStepsRuleTest(EvidenceCase):
    def test_sub_agents_wrote_and_committed_works(self):
        self.t.branch_commit("pm/words")
        self.t.branch_commit("pm/timing")
        self.assertEqual(self.step("subagents"), "works: 2 run(s) on"
                         " inherit, started by Codex; not on the routed"
                         " model: words, timing")

    def test_no_sub_agent_write_is_a_limit(self):
        self.t.branch_commit("pm/words")
        self.t.branch_commit("pm/timing")
        self.t.conn.execute("DELETE FROM events WHERE task_id = ? AND"
                            " host_session LIKE '%/%'",
                            (PROJECT + "--timing",))
        self.t.conn.commit()
        self.assertTrue(self.step("subagents").endswith(
            "; no sub-agent session wrote to timing"), self.step(
                "subagents"))

    def test_claude_code_cannot_show_a_sub_agent_write(self):
        self.assertIn("Claude Code's sub-agents share the PM's session id",
                      self.step("subagents", "claude-code"))

    def test_parent_needs_the_pm_id(self):
        self.assertEqual(self.step("parent"),
                         "works: 2 sub-agent(s) listed under the PM")
        self.t.conn.execute("UPDATE host_sessions SET session_id ="
                            " 'ffffffff-0000/' || substr(session_id, -8)"
                            " WHERE session_id = ?", (SUBS[1],))
        self.t.conn.commit()
        self.assertEqual(self.step("parent"), "works with limits: 1"
                         " sub-agent(s) listed under the PM; 1 other"
                         " sub-agent session(s) name another session as"
                         " their PM")
        self.t.conn.execute("UPDATE host_sessions SET session_id ="
                            " 'ffffffff-0000/a' WHERE session_id = ?",
                            (SUBS[0],))
        self.t.conn.commit()
        self.assertTrue(self.step("parent").startswith(
            "does not work: no sub-agent named the PM: 2 sub-agent"
            " session(s) name another session as their PM"),
            self.step("parent"))


class BoardStepRuleTest(EvidenceCase):
    def serve(self, **over):
        path = os.path.join(self.t.pmhome, "serve.json")
        with open(path) as f:
            st = json.load(f)
        st.update(over)
        with open(path, "w") as f:
            json.dump(st, f)

    def test_a_live_board_works(self):
        self.serve(pid=os.getpid())
        self.assertEqual(self.step("board"), "works: the trial's board was"
                         " recorded on port 8790, pid %d running"
                         % os.getpid())

    def test_a_served_request_on_record_works(self):
        with open(os.path.join(self.t.pmhome, "serve.log"), "w") as f:
            f.write('127.0.0.1 - - [05/Jan/2026 10:01:00] "GET /api/tasks'
                    ' HTTP/1.1" 200 -\n')
        self.assertEqual(self.step("board"), "works: the trial's board was"
                         " recorded on port 8790, serve.log records a"
                         " served request")

    def test_a_record_with_no_database_path_is_not_verified(self):
        with open(os.path.join(self.t.pmhome, "serve.log"), "w") as f:
            f.write('127.0.0.1 "GET / HTTP/1.1" 200 -\n')
        self.serve(db=None)
        self.assertEqual(self.step("board"), "works with limits: the"
                         " trial's board was recorded on port 8790; its"
                         " database could not be verified (serve.json"
                         " names no db)")
        path = os.path.join(self.t.pmhome, "serve.json")
        with open(path) as f:
            st = json.load(f)
        del st["db"]
        with open(path, "w") as f:
            json.dump(st, f)
        self.assertTrue(self.step("board").startswith(
            "works with limits: "), self.step("board"))
        # The trial's own database path still works.
        self.serve(db=self.t.db)
        self.assertEqual(self.step("board"), "works: the trial's board was"
                         " recorded on port 8790, serve.log records a"
                         " served request")

    def test_a_record_from_before_the_trial_or_another_db(self):
        self.serve(pid=os.getpid(), started="2026-01-04T10:00:00Z",
                   db="/x/other.db", port=8791)
        self.assertEqual(self.step("board"), "works with limits: the"
                         " trial's board was recorded on port 8791, not"
                         " 8790; serve.json is from before the trial was"
                         " created; it serves another database"
                         " (/x/other.db)")

    def test_no_record(self):
        os.remove(os.path.join(self.t.pmhome, "serve.json"))
        self.assertEqual(self.step("board"), "not tried")


class TranscriptStepRuleTest(EvidenceCase):
    def test_an_empty_or_missing_archive_is_a_limit(self):
        self.assertEqual(self.step("transcripts"), "works: 2 of 2 runs,"
                         " each archived by pm with its items")
        path = os.path.join(self.t.pmhome, "transcripts", PROJECT,
                            "timing-run1.jsonl")
        with open(path) as f:
            header = f.readline()
        limit = ("works with limits: 2 of 2 runs; no archive with items for"
                 " timing (a transcript path only, or pm's archive missing or"
                 " empty)")
        for content in ("", header, header + '{"type":"pm-item","item":'):
            with self.subTest(content=content):
                with open(path, "w") as f:
                    f.write(content)
                self.assertEqual(self.step("transcripts"), limit)
        os.remove(path)
        self.assertEqual(self.step("transcripts"), limit)

    def test_items_zero_or_a_path_only(self):
        self.t.conn.execute("UPDATE events SET data = json_set(data,"
                            " '$.items', 0) WHERE kind = 'run_transcript'"
                            " AND data LIKE '%archive%'")
        self.t.conn.commit()
        self.assertTrue(self.step("transcripts").startswith(
            "works with limits: 2 of 2 runs; no archive with items for"
            " timing, words"), self.step("transcripts"))
        self.t.conn.execute("DELETE FROM events WHERE kind ="
                            " 'run_transcript'")
        self.t.conn.commit()
        self.assertTrue(self.step("transcripts").startswith(
            "does not work: no run has a transcript attached"))


if __name__ == "__main__":
    unittest.main()
