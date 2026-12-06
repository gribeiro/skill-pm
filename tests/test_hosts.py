"""Connected host sessions and the PM role (pmtool/hosts.py, pmtool/pm_gate.py,
docs/hosts.md): who a process is, the heartbeat, the claim rules, the
who-may-run-what table (every cell), the upgrade of a running system, the
board's route and files. The racing and contention tests are in
tests/test_hosts_race.py."""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import (cli, db, hosts, kb, plugin_trust, pm_gate,
                    project_rename, secret_columns)
from tests.board_files import served

MARKERS = tuple(plugin_trust.AGENT_ENVS) + tuple(hosts.SESSION_ENVS.values()) \
    + tuple(hosts.PID_ENVS.values()) + ("PM_WORKER_TASK", "PM_REQUEST",
                                        hosts.SQUAD_ENV, hosts.ENABLE_ENV)

ACTORS = {
    "user": {},
    "pm": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-pm-0001"},
    "other": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-other-0002"},
    "codex": {"CODEX_THREAD_ID": "cx-thread-0003"},
    "agy": {"ANTIGRAVITY_AGENT": "1",
            "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-0004"},
    "lead": {"PM_AGENT": "1", "CLAUDECODE": "1",
             "CLAUDE_CODE_SESSION_ID": "lead-0005", hosts.SQUAD_ENV: "api"},
    "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
    "assistant": {"PM_AGENT": "1", "PM_REQUEST": "demo:1"},
}


def clean_env(extra=None, active=True):
    env = {k: v for k, v in os.environ.items() if k not in MARKERS}
    if active:
        env[hosts.ENABLE_ENV] = "1"
    env.update(extra or {})
    return env


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        # HOME too: `pm update` in WhoMayRun must never find a real
        # install (~/.skillpm/app) to move.
        p = mock.patch.dict(os.environ, {"PM_DB": self.dbfile,
                                         "PM_HOME": os.path.join(self.tmp,
                                                                 "home"),
                                         "HOME": self.tmp,
                                         "GIT_CONFIG_GLOBAL": os.devnull,
                                         "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)
        self.plain = os.path.join(self.tmp, "plain")
        os.makedirs(self.plain)
        cwd = os.getcwd()
        os.chdir(self.plain)
        self.addCleanup(os.chdir, cwd)
        self.clock = Clock()
        c = mock.patch.object(hosts, "_clock", self.clock)
        c.start()
        self.addCleanup(c.stop)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo", goal="g")

    def env(self, who, **extra):
        e = dict(ACTORS[who] if isinstance(who, str) else who)
        e.update(extra)
        return mock.patch.dict(os.environ, clean_env(e), clear=True)

    def run_as(self, who, *argv):
        out, err = io.StringIO(), io.StringIO()
        with self.env(who), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "demo"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def actor(self, who):
        return hosts.detect(clean_env(ACTORS[who]))

    def events(self, prefix="pm_"):
        return [(r[0], json.loads(r[1])) for r in self.conn.execute(
            "SELECT kind, data FROM events WHERE kind LIKE ? ORDER BY id",
            (prefix + "%",))]

    def sessions(self):
        return [tuple(r) for r in self.conn.execute(
            "SELECT host, session_id FROM host_sessions ORDER BY host,"
            " session_id")]


# ---------------------------------------------------------------- identity

class Identity(unittest.TestCase):
    def test_each_host_kind_and_its_session_id(self):
        d = hosts.detect(clean_env(ACTORS["pm"], active=False))
        self.assertEqual((d["role"], d["host"], d["session"]),
                         ("host", "claude-code", "cc-pm-0001"))
        d = hosts.detect(clean_env(ACTORS["codex"]))
        self.assertEqual((d["host"], d["session"]),
                         ("codex", "cx-thread-0003"))
        d = hosts.detect(clean_env(ACTORS["agy"]))
        self.assertEqual((d["host"], d["session"]),
                         ("antigravity", "ag-conv-0004"))

    def test_user_and_scripts_are_the_user(self):
        self.assertEqual(hosts.detect(clean_env())["role"], "user")

    def test_no_or_bad_id_is_anonymous(self):
        d = hosts.detect(clean_env({"CLAUDECODE": "1"}))
        self.assertEqual((d["role"], d["session"]), ("host", None))
        d = hosts.detect(clean_env({"CLAUDECODE": "1",
                                    "CLAUDE_CODE_SESSION_ID": "a b/../c"}))
        self.assertIsNone(d["session"])
        # A secret-looking id is refused like any identifier.
        d = hosts.detect(clean_env({"CLAUDECODE": "1",
                                    "CLAUDE_CODE_SESSION_ID":
                                    "AKIA" + "IOSFODNN7EXAMPLE"}))
        self.assertIsNone(d["session"])

    def test_pid_hint(self):
        d = hosts.detect(clean_env(dict(ACTORS["pm"], CLAUDE_PID="4242")))
        self.assertEqual(d["pid"], 4242)
        d = hosts.detect(clean_env(dict(ACTORS["pm"], CLAUDE_PID="x")))
        self.assertIsNone(d["pid"])

    def test_processes_pm_started(self):
        self.assertEqual(hosts.detect(clean_env(ACTORS["lead"]))["role"],
                         "lead")
        self.assertEqual(hosts.detect(clean_env(ACTORS["lead"]))["squad"],
                         "api")
        self.assertEqual(hosts.detect(clean_env(ACTORS["worker"]))["role"],
                         "worker")
        self.assertEqual(
            hosts.detect(clean_env(ACTORS["assistant"]))["role"],
            "assistant")

    def test_one_marker_mapping(self):
        self.assertEqual({m for m, _ in plugin_trust.HOST_KINDS},
                         set(plugin_trust.HOST_AGENT_ENVS))
        self.assertEqual({k for _, k in plugin_trust.HOST_KINDS},
                         set(hosts.KINDS))
        self.assertEqual(set(hosts.SESSION_ENVS), set(hosts.KINDS))
        for env, kind in (({"CODEX_THREAD_ID": "x", "CLAUDECODE": "1"},
                           "codex"), ({"ANTIGRAVITY_AGENT": "1"},
                                      "antigravity"),
                          ({"CLAUDECODE": "1"}, "claude-code")):
            self.assertEqual(kb.detect_host("agent", env), kind)
            self.assertEqual(plugin_trust.host_kind(env), kind)

    def test_active_only_on_the_real_database_unless_asked(self):
        with tempfile.TemporaryDirectory() as t:
            env = {"PM_DB": os.path.join(t, "pm.db"),
                   "PM_HOME": os.path.join(t, "home")}
            with mock.patch.dict(os.environ, env):
                os.environ.pop(hosts.ENABLE_ENV, None)
                self.assertFalse(hosts.active())
                self.assertTrue(hosts.active({hosts.ENABLE_ENV: "1"}))
            self.assertFalse(hosts.active({hosts.ENABLE_ENV: "0"}))


# ---------------------------------------------------------------- schema

class Schema(Base):
    def test_v14_is_additive_and_idempotent(self):
        self.assertEqual(self.conn.execute("PRAGMA user_version")
                         .fetchone()[0], len(db.MIGRATIONS))
        sql = db.MIGRATIONS[13]
        self.assertIn("host_sessions", sql)
        self.conn.executescript(sql)  # again: nothing changes
        self.assertEqual(db.migrate(self.conn), len(db.MIGRATIONS))
        for word in ("DROP ", "ALTER ", "DELETE FROM", "UPDATE "):
            self.assertNotIn(word, sql.upper())

    def test_columns_are_classified_and_rename_knows_the_tables(self):
        for t in ("host_sessions", "pm_roles"):
            cols = {r[1] for r in self.conn.execute(
                "PRAGMA table_info(%s)" % t)}
            self.assertEqual(cols, set(secret_columns.COLUMNS[t]))
            self.assertIn(t, project_rename.TABLES)
        project_rename.schema_plan(self.conn)  # no unknown table

    def test_project_delete_cascades(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        self.conn.execute("DELETE FROM projects WHERE name = 'demo'")
        self.conn.commit()
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM pm_roles").fetchone()[0], 0)
        self.assertEqual(self.sessions(), [])


# ---------------------------------------------------------------- heartbeat

class Heartbeat(Base):
    def test_written_at_most_once_a_minute(self):
        a = self.actor("pm")
        hosts.touch(self.conn, "demo", a)
        first = self.conn.total_changes
        self.clock.t += 30
        hosts.touch(self.conn, "demo", a)
        self.assertEqual(self.conn.total_changes, first)  # compared, no write
        self.clock.t += 31
        hosts.touch(self.conn, "demo", a)
        self.assertGreater(self.conn.total_changes, first)
        row = self.conn.execute("SELECT first_seen, last_seen FROM"
                                " host_sessions").fetchone()
        self.assertEqual(row[1], hosts._iso(self.clock.t))
        self.assertLess(row[0], row[1])
        self.assertEqual(self.events(), [])  # heartbeats are not events

    def test_nothing_for_the_user_or_pm_agents_or_anonymous(self):
        for who in ("user", "lead", "worker", "assistant"):
            self.assertEqual(self.run_as(who, "status")[0], 0)
        self.run_as({"CLAUDECODE": "1"}, "status")
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.events(), [])

    def test_every_command_of_a_host_session_records_it(self):
        self.assertEqual(self.run_as("codex", "task", "list")[0], 0)
        self.assertEqual(self.sessions(), [("codex", "cx-thread-0003")])
        rc, out, _ = self.run_as("user", "--json", "host", "list")
        self.assertEqual([s["session"] for s in json.loads(out)["sessions"]],
                         ["cx-thread-0003"])
        self.clock.t += 11 * 60  # past the connected window
        rc, out, _ = self.run_as("user", "--json", "host", "list")
        self.assertEqual(json.loads(out)["sessions"], [])
        rc, out, _ = self.run_as("user", "--json", "host", "list", "--all")
        self.assertFalse(json.loads(out)["sessions"][0]["connected"])

    def test_old_rows_expire_but_the_pm_stays(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        hosts.touch(self.conn, "demo", self.actor("codex"))
        self.clock.t += 25 * 3600
        hosts.touch(self.conn, "demo", self.actor("agy"))
        self.assertEqual(self.sessions(), [("antigravity", "ag-conv-0004"),
                                           ("claude-code", "cc-pm-0001")])

    def test_never_fails_or_waits_long(self):
        other = db.connect(self.dbfile)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")  # another writer holds the lock
        import time
        t = time.monotonic()
        self.assertIsNone(hosts.touch(self.conn, "demo", self.actor("pm")))
        self.assertLess(time.monotonic() - t, 3.0)
        other.rollback()
        self.assertEqual(self.conn.execute("PRAGMA busy_timeout")
                         .fetchone()[0], int(db.BUSY_TIMEOUT_S * 1000))
        # A broken connection: still no exception.
        broken = db.connect(":memory:")
        broken.close()
        self.assertIsNone(hosts.touch(broken, "demo", self.actor("pm")))
        # An unknown project: nothing recorded.
        self.assertIsNone(hosts.touch(self.conn, "nope", self.actor("pm")))
        self.assertEqual(self.sessions(), [])

    def test_hosts_off_records_nothing(self):
        out, err = io.StringIO(), io.StringIO()
        env = clean_env(ACTORS["pm"], active=False)
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["-p", "demo", "status"]), 0)
            self.assertEqual(cli.main(["-p", "demo", "sprint", "add", "S"]),
                             0)
        self.assertEqual(self.sessions(), [])
        self.assertNotIn("PM:", out.getvalue())


# ---------------------------------------------------------------- the role

class Claims(Base):
    def prefer(self, kind):
        hosts.set_settings(self.conn, "demo", preferred=kind)

    def test_preferred_connects_first(self):
        self.prefer("codex")
        r = hosts.claim(self.conn, "demo", self.actor("codex"))
        self.assertEqual((r["won"], r["how"]), (True, "preferred"))
        r = hosts.claim(self.conn, "demo", self.actor("pm"))
        self.assertFalse(r["won"])
        self.assertIn("Codex session cx-threa holds it since", r["reason"])
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])

    def test_fallback_then_preferred_arrives_and_demotion_is_told(self):
        self.prefer("codex")
        rc, _, err = self.run_as("pm", "sprint", "add", "S1")
        rc, _, err = self.run_as("pm", "sprint", "start", "S1")
        self.assertEqual(rc, 0, err)
        self.assertIn("now the PM of demo", err)  # implicit claim
        self.assertEqual(hosts.get_role(self.conn, "demo")["host"],
                         "claude-code")
        self.clock.t += 5
        rc, out, err = self.run_as("codex", "pm", "claim")
        self.assertEqual(rc, 0, err)
        self.assertIn("is no longer the PM", out)
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cx-thread-0003")
        kinds = [k for k, _ in self.events()]
        self.assertEqual(kinds, ["pm_claim", "pm_demote", "pm_claim"])
        # The fallback's next command, any command, says so (once).
        rc, _, err = self.run_as("pm", "task", "list")
        self.assertEqual(rc, 0)
        self.assertIn("no longer the PM of demo: Codex session cx-threa took"
                      " the role", err)
        rc, _, err = self.run_as("pm", "task", "list")
        self.assertNotIn("no longer the PM", err)
        # ... and its PM-only commands are refused.
        rc, _, err = self.run_as("pm", "sprint", "close")
        self.assertEqual(rc, 2)
        self.assertIn("is for the PM of demo", err)

    def test_preferred_connected_blocks_a_fallback(self):
        self.prefer("antigravity")
        hosts.touch(self.conn, "demo", self.actor("agy"))
        r = hosts.claim(self.conn, "demo", self.actor("pm"))
        self.assertFalse(r["won"])
        self.assertIn("preferred PM host (Antigravity) is connected",
                      r["reason"])
        self.clock.t += 11 * 60  # it went away
        r = hosts.claim(self.conn, "demo", self.actor("pm"))
        self.assertEqual((r["won"], r["how"]), (True, "first"))

    def test_second_claimant_is_told_who_and_since(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, out, err = self.run_as("other", "pm", "claim")
        self.assertEqual(rc, 1)
        self.assertIn("Claude Code session cc-pm-00 holds it since "
                      + hosts._iso(self.clock.t), out)
        self.assertIn("worker or observer", out)

    def test_stale_pm_is_replaced_only_when_someone_claims(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        self.clock.t += 59 * 60  # thinking for most of an hour: still PM
        self.assertFalse(hosts.claim(self.conn, "demo",
                                     self.actor("other"))["won"])
        self.clock.t += 2 * 60
        st = hosts.status(self.conn, "demo", self.actor("user"))
        self.assertTrue(st["stale"])
        self.assertEqual(st["pm"]["session"], "cc-pm-0001")  # not stripped
        r = hosts.claim(self.conn, "demo", self.actor("other"))
        self.assertEqual((r["won"], r["how"]), (True, "stale"))
        self.assertEqual(r["replaced"]["session"], "cc-pm-0001")

    def test_stale_window_is_per_project(self):
        hosts.set_settings(self.conn, "demo", pm_stale_minutes=5)
        hosts.claim(self.conn, "demo", self.actor("pm"))
        self.clock.t += 6 * 60
        self.assertTrue(hosts.claim(self.conn, "demo",
                                    self.actor("codex"))["won"])
        with self.assertRaises(ValueError):
            hosts.set_settings(self.conn, "demo", pm_stale_minutes=0)

    def test_a_new_session_of_the_same_process_takes_over(self):
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(dict(
            ACTORS["pm"], CLAUDE_PID=str(os.getpid())))))
        r = hosts.claim(self.conn, "demo", hosts.detect(clean_env(dict(
            ACTORS["other"], CLAUDE_PID=str(os.getpid())))))
        self.assertEqual((r["won"], r["how"]), (True, "successor"))

    def test_a_pm_whose_process_ended_is_replaced(self):
        import subprocess
        import sys
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(dict(
            ACTORS["pm"], CLAUDE_PID=str(p.pid)))))
        r = hosts.claim(self.conn, "demo", self.actor("codex"))
        self.assertEqual((r["won"], r["how"]), (True, "ended"))

    def test_forced_claim_and_release(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, out, _ = self.run_as("other", "pm", "claim", "--force")
        self.assertEqual(rc, 0)
        self.assertEqual(self.events()[-1][1]["how"], "forced")
        rc, _, err = self.run_as("codex", "pm", "release")
        self.assertEqual(rc, 2)
        self.assertIn("only that session or the user", err)
        rc, out, _ = self.run_as("other", "pm", "release")
        self.assertEqual(rc, 0)
        self.assertIsNone(hosts.get_role(self.conn, "demo"))
        self.assertEqual(self.events()[-1], ("pm_release", {
            "host": "claude-code", "session": "cc-other-0002",
            "by": "self"}))

    def test_the_user_releases_and_chooses(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, out, _ = self.run_as("user", "pm", "release")
        self.assertEqual(rc, 0)
        self.assertEqual(self.events()[-1][1]["by"], "you")
        rc, _, err = self.run_as("pm", "pm", "set", "--preferred", "pm")
        self.assertEqual(rc, 2)  # argparse: not a choice
        rc, _, err = self.run_as("pm", "pm", "set", "--preferred", "codex")
        self.assertEqual(rc, 2)
        self.assertIn("only the user chooses the PM", err)
        rc, out, _ = self.run_as("user", "--json", "pm", "set",
                                 "--preferred", "codex", "--stale-minutes",
                                 "30")
        self.assertEqual(json.loads(out)["preferred"], "codex")
        self.assertEqual(hosts.settings(self.conn, "demo")
                         ["pm_stale_minutes"], 30)
        rc, _, err = self.run_as("user", "pm", "claim")
        self.assertEqual(rc, 2)
        self.assertIn("belongs to an agent session", err)
        rc, out, _ = self.run_as("lead", "--json", "pm", "claim")
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["acts_for_pm"])
        self.assertIsNone(hosts.get_role(self.conn, "demo"))

    def test_status_and_orient_show_the_pm(self):
        rc, out, _ = self.run_as("user", "status")
        self.assertIn("PM: nobody yet", out)
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, out, _ = self.run_as("pm", "--json", "status")
        d = json.loads(out)["pm_role"]
        self.assertTrue(d["you"]["is_pm"])
        self.assertEqual(d["pm"]["host"], "claude-code")
        rc, out, _ = self.run_as("other", "pm", "status")
        self.assertIn("not the PM", out)
        import subprocess
        subprocess.run(["git", "init", "-q", self.plain], check=True)
        rc, out, err = self.run_as("user", "--json", "orient")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["project"]["pm_role"]["pm"]
                         ["session"], "cc-pm-0001")
        rc, out, err = self.run_as("user", "orient")
        self.assertIn("PM: Claude Code session cc-pm-00 since", out)

    def test_decide_is_pure(self):
        me = {"host": "codex", "session": "s", "pid": None}
        t = 1_800_000_000.0
        role = {"host": "claude-code", "session": "x", "pid": None,
                "since": hosts._iso(t), "last_seen": hosts._iso(t)}
        self.assertEqual(hosts.decide(None, me, "any", False, 3600, t),
                         ("first", None))
        self.assertEqual(hosts.decide(role, me, "codex", False, 3600, t)[0],
                         "preferred")
        self.assertIsNone(hosts.decide(role, me, "any", False, 3600, t)[0])
        self.assertEqual(hosts.decide(role, me, "any", False, 3600, t,
                                      force=True)[0], "forced")
        self.assertEqual(hosts.decide(role, me, "any", False, 3600,
                                      t + 3601)[0], "stale")


# ---------------------------------------------------------------- who may run what

# (argv, rule): A = allowed, R = refused, per actor:
# user, PM session, another host session, lead of squad api, pm worker run,
# request assistant.
COMMANDS = [
    (["merge", "nope"], "AARRRR"),
    (["merge", "nope", "--into", "squad/api"], "AARARR"),
    (["merge", "nope", "--into", "squad/web"], "AARRRR"),
    (["merge", "--prepare", "nope"], "AARRRR"),
    (["squad", "integrate", "api"], "AARRRR"),
    (["sprint", "start", "S9"], "AARRRR"),
    (["sprint", "close"], "AARRRR"),
    (["squad", "launch", "api"], "AARRRR"),
    (["squad", "resume", "api"], "AARRRR"),
    (["squad", "stop", "api"], "AARRRR"),
    (["request", "reply", "1", "hi"], "AARRRR"),
    (["request", "ack", "1"], "AARRRR"),
    (["request", "close", "1", "--status", "answered"], "AARRRR"),
    (["run", "start", "t1"], "AARARR"),
    (["run", "finish", "t1", "--outcome", "ok"], "AARARR"),
    (["run", "finish", "t1", "--outcome", "ok", "--report", "report.txt"],
     "AARARR"),
    (["run", "alive", "t1"], "AARARR"),  # t1 has no open run: no event
    (["worker", "launch", "t1"], "AARARR"),
    (["worker", "stop", "t1"], "AARARR"),
    (["recover", "--apply"], "AARARR"),
    # The user is refused by pm task ask's own check (they answer, not ask).
    (["task", "ask", "nope", "--data", "{}"], "AARARR"),
    (["route", "rule", "remove", "9"], "AARRRR"),  # no rule 9: no event
    (["roadmap", "planned", "9", "--sprint", "S9"], "AARRRR"),  # no item 9
    # The user is refused by the roadmap's own check (only the PM acks).
    (["roadmap", "ack", "9"], "RARRRR"),  # no item 9
    (["pm", "hold", "--reason", "a rename first"], "AARRRR"),
    # HOME is a temp folder: the agent guard refuses a real codex (exit 2,
    # no event) where the gate lets it through.
    (["model", "discover", "codex", "--register"], "AARRRR"),
    (["project", "slots", "opus", "2"], "AARRRR"),
    # Not installed in this temp home: refused by pm update itself (exit 1).
    (["update"], "AARRRR"),
    (["update", "--check"], "AAAAAA"),
    (["tui"], "ARRRRR"),
    (["skill", "add", "--file", "missing.json"], "ARRRRR"),
    (["skill", "edit", "missing", "--revision", "1", "--file", "missing.json"],
     "ARRRRR"),
    (["skill", "copy", "missing", "--slug", "new"], "ARRRRR"),
    (["skill", "delete", "missing", "--revision", "1"], "ARRRRR"),
    (["skill", "list"], "AAAAAA"),
    (["skill", "show", "missing"], "AAAAAA"),
    (["skill", "run", "missing", "--revision", "1"], "ARRRRR"),
    (["skill", "stop", "1"], "ARRRRR"),
    (["skill", "answer", "1", "--file", "missing.json"], "ARRRRR"),
    (["skill", "history"], "AAAAAA"),
    (["skill", "result", "1"], "AAAAAA"),
    (["skill", "undo", "1"], "ARRRRR"),
    (["skill", "schedule", "show", "missing"], "AAAAAA"),
    (["skill", "schedule", "history", "missing"], "AAAAAA"),
    (["skill", "schedule", "status"], "AAAAAA"),
    (["skill", "schedule", "set", "missing",
      "--revision", "1", "--job-revision", "1", "--file", "missing.json"], "ARRRRR"),
    (["skill", "schedule", "pause", "missing", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "resume", "missing",
      "--revision", "1", "--job-revision", "1"], "ARRRRR"),
    (["skill", "schedule", "skip-next", "missing", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "run-now", "missing",
      "--revision", "1", "--job-revision", "1"], "ARRRRR"),
    (["skill", "schedule", "remove", "missing", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "pause-all", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "resume-all", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "limit", "501", "--revision", "1"], "ARRRRR"),
    (["skill", "schedule", "tick"], "ARRRRR"),
    (["skill", "schedule", "install"], "ARRRRR"),
    (["skill", "schedule", "stop"], "ARRRRR"),
    (["skill", "schedule", "start"], "ARRRRR"),
    (["skill", "schedule", "uninstall"], "ARRRRR"),
    (["skill", "draft", "start", "x"], "ARRRRR"),
    (["skill", "draft", "answer", "1", "--data", "[]"], "ARRRRR"),
    (["skill", "draft", "save", "1"], "ARRRRR"),
    (["skill", "draft", "cancel", "1"], "ARRRRR"),
    (["skill", "draft", "retry", "1"], "ARRRRR"),
    (["skill", "draft", "discard", "1"], "ARRRRR"),
    (["source", "list"], "AAAAAA"),
    (["source", "status", "missing"], "AAAAAA"),
    (["source", "show", "missing"], "AAAAAA"),
    (["source", "add-folder", "missing", "/missing", "--content", "notes"], "AARRRR"),
    (["source", "pause", "missing"], "AARRRR"),
    (["source", "resume", "missing"], "AARRRR"),
    (["source", "remove", "missing"], "AARRRR"),
    (["source", "check-output", "--from", "missing", "--mode", "fetch",
      "--file", "missing.json"], "AAAAAA"),
    (["source", "secret", "fixture", "password"], "ARRRRR"),
    (["source", "propose", "fixture", "--from", "missing"], "AAAAAR"),
    (["source", "approve", "missing", "0123456789ab"], "AARRRR"),
    (["source", "try", "missing"], "ARRRRR"),
    # not PM-only: everyone
    (["route", "rule", "list"], "AAAAAA"),
    (["project", "slots"], "AAAAAA"),
    (["recover"], "AAAAAA"),
    (["squad", "launch", "api", "--dry-run"], "AAAAAA"),
    (["status"], "AAAAAA"),
    (["request", "result", "1", "--data", "{}"], "AAAAAA"),
    (["task", "list"], "AAAAAA"),
    (["qa", "delivered"], "AAAAAA"),
]
WHO = ("user", "pm", "other", "lead", "worker", "assistant")
GATE_WORDS = ("is for the PM", "merges only into", "into the base branch is "
              "for the PM", *pm_gate.FIXED_REFUSALS)


class WhoMayRun(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", self.actor("pm"))

    def refused(self, err):
        return any(w in err for w in GATE_WORDS)

    def test_every_cell(self):
        for argv, rule in COMMANDS:
            for who, want in zip(WHO, rule):
                with self.subTest(cmd=" ".join(argv), who=who):
                    rc, out, err = self.run_as(who, *argv)
                    self.assertNotIn("Traceback", err)
                    self.assertNotIn("couldn't check the PM role", err)
                    if want == "R":
                        self.assertEqual(rc, 2, err)
                        self.assertTrue(self.refused(err), err)
                    else:
                        self.assertFalse(self.refused(err), err)
        # Refusals wrote nothing but heartbeats; the PM never changed.
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cc-pm-0001")
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])

    def test_every_table_entry_is_a_real_command(self):
        parser = cli.build_parser([], plugins=False)
        found = set()
        for argv, rule in COMMANDS:
            args = parser.parse_args(argv)
            name = pm_gate.handler_name(args.func)
            pm_or_user_only = pm_gate.rule_for(args) is not None or name in pm_gate.USER_ONLY
            if pm_or_user_only:
                found.add(name)
            assistant_denied = getattr(args, "source_cmd", None) in pm_gate.SOURCE_ASSISTANT_DENIED
            self.assertEqual(pm_or_user_only or assistant_denied, "R" in rule, argv)
            if assistant_denied:
                self.assertEqual(rule[WHO.index("assistant")], "R", argv)
        self.assertEqual(found, set(pm_gate.PM_ONLY) | pm_gate.USER_ONLY)

    def test_force_pm_for_a_host_session_is_logged(self):
        rc, _, err = self.run_as("other", "sprint", "close", "--force-pm")
        self.assertFalse(self.refused(err), err)
        self.assertIn("--force-pm: running it although", err)
        kind, data = self.events()[-1]
        self.assertEqual(kind, "pm_force")
        self.assertEqual((data["command"], data["session"],
                          data["pm_session"]),
                         ("pm sprint close", "cc-other-0002", "cc-pm-0001"))

    def test_force_pm_does_nothing_for_pm_agents(self):
        for who in ("lead", "worker", "assistant"):
            rc, _, err = self.run_as(who, "sprint", "close", "--force-pm")
            self.assertEqual(rc, 2)
            self.assertTrue(self.refused(err), err)
        self.assertNotIn("pm_force", [k for k, _ in self.events()])

    def test_force_pm_only_on_pm_only_commands(self):
        rc, _, err = self.run_as("other", "task", "list", "--force-pm")
        self.assertEqual(rc, 2)
        self.assertIn("only applies to PM-only commands", err)
        # A literal after -- is left alone.
        self.assertEqual(pm_gate.take_force_flag(["a", "--", "--force-pm"]),
                         (["a", "--", "--force-pm"], False))

    def test_a_lead_launched_before_pm_squad_is_known(self):
        old = dict(ACTORS["lead"])
        old.pop(hosts.SQUAD_ENV)
        rc, _, err = self.run_as(old, "merge", "nope", "--into", "squad/web")
        self.assertFalse(self.refused(err), err)

    def test_the_user_is_never_refused_even_with_no_pm(self):
        hosts.release(self.conn, "demo", self.actor("user"))
        rc, _, err = self.run_as("user", "sprint", "close")
        self.assertFalse(self.refused(err), err)
        self.assertIsNone(hosts.get_role(self.conn, "demo"))

    def test_anonymous_host_session(self):
        anon = {"CLAUDECODE": "1"}
        rc, _, err = self.run_as(anon, "sprint", "close")
        self.assertEqual(rc, 2)
        self.assertIn("has no session id", err)
        hosts.release(self.conn, "demo", self.actor("user"))
        rc, _, err = self.run_as(anon, "sprint", "close")
        self.assertFalse(self.refused(err), err)  # nobody is PM: as before
        self.assertIsNone(hosts.get_role(self.conn, "demo"))


# ---------------------------------------------------------------- upgrade

class RunningSystem(unittest.TestCase):
    """A database at v13 with a PM session, a squad lead and the request
    assistant at work; the new code arrives: each one's next command just
    works, with no setup."""

    def test_upgrade(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "pm.db")
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:13]):
            c = db.connect(path)
            db.upsert_project(c, "demo", goal="g")
            db.add_task(c, "demo", "a", "A")
            db.add_sprint(c, "demo", "S1")
            db.start_sprint(c, "demo", "S1")
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],
                             13)
            c.close()
        env = {"PM_DB": path, "PM_HOME": os.path.join(tmp.name, "home"),
               "GIT_CONFIG_GLOBAL": os.devnull}
        cwd = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, cwd)

        def run(who, *argv):
            out, err = io.StringIO(), io.StringIO()
            e = clean_env(dict(ACTORS[who], **env))
            with mock.patch.dict(os.environ, e, clear=True), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = cli.main(["-p", "demo"] + list(argv))
            return rc, out.getvalue(), err.getvalue()

        rc, out, err = run("pm", "status")            # 1. migrates, heartbeat
        self.assertEqual(rc, 0, err)
        self.assertIn("PM: nobody yet", out)
        rc, _, err = run("lead", "run", "start", "a")  # 2. lead, as before
        self.assertEqual(rc, 0, err)
        rc, _, err = run("lead", "run", "finish", "a", "--outcome", "ok")
        self.assertEqual(rc, 0, err)
        rc, _, err = run("pm", "sprint", "close")      # 3. implicit claim
        self.assertEqual(rc, 0, err)
        self.assertIn("now the PM of demo (the first host to claim it)", err)
        rc, out, err = run("pm", "pm", "claim")        # 4. the skill's step
        self.assertEqual(rc, 0, err)
        self.assertIn("already the PM", out)
        c = db.connect(path)
        self.addCleanup(c.close)
        self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],
                         len(db.MIGRATIONS))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM tasks")
                         .fetchone()[0], 1)


# ---------------------------------------------------------------- board

class Route(Base):
    def call(self, method, body=None):
        from pmtool.routes import hosts as route
        req = mock.Mock(conn=self.conn, params={"name": "demo"},
                        body=body or {})
        return (route.get_hosts if method == "GET" else route.set_hosts)(req)

    def test_get_and_put(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        d = self.call("GET")
        self.assertEqual(d["preferred"], "any")
        self.assertEqual(d["pm"]["label"], "Claude Code session cc-pm-00")
        self.assertEqual([c["value"] for c in d["choices"]],
                         list(hosts.PREFERRED))
        self.assertTrue(d["connected"][0]["is_pm"])
        self.assertNotIn("you", d)
        d = self.call("PUT", {"preferred": "codex"})
        self.assertEqual(d["preferred"], "codex")
        from pmtool.routes import HTTPError
        for bad in ({"preferred": "gpt"}, {"preferred": "any", "x": 1}, {}):
            with self.assertRaises(HTTPError):
                self.call("PUT", bad)

    def test_board_files(self):
        js = served("hosts-pm.js")
        self.assertIn('feature({ name: "hosts-pm", order: 760', js)
        self.assertLessEqual(len(js.splitlines()), 400)
        for kind in ("pm_claim", "pm_demote", "pm_release", "pm_force"):
            self.assertIn('eventKind("%s"' % kind, js)
        css = served("css/760-hosts-pm.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotIn("px solid", css)


class Docs(unittest.TestCase):
    def test_readme_and_skill(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "README_AGENTS.md")) as f:
            readme = f.read()
        for word in ("pm pm claim", "pm host list", "--force-pm",
                     "docs/hosts.md", "Preferred PM"):
            self.assertIn(word, readme)
        with open(os.path.join(root, "skills", "pm", "SKILL.md")) as f:
            skill = f.read()
        self.assertIn("pm pm claim --json", skill)


if __name__ == "__main__":
    unittest.main()
