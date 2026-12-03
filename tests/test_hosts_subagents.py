"""A Codex or Antigravity PM's sub-agents (docs/hosts.md, "Sub-agents"):
``PM_PARENT_SESSION=<host>:<id>`` names the session that started one. When
it names a session of the same host kind recorded in the project, the
sub-agent refreshes that session's heartbeat, is listed under it (``pm host
list``, ``pm pm status``, the board's Connected list) and may run what a
``pm worker`` run may: never a PM-only command, not even with
``--force-pm``, and it never claims. Anything else in the variable is
ignored with a warning, and the session counts as itself."""

import json

from pmtool import hosts, pm_gate
from tests.test_hosts import ACTORS, COMMANDS, GATE_WORDS, WHO, Base
from tests.test_server import ServerTestCase

PM = {"CODEX_THREAD_ID": "cx-pm-0001"}
SUB = {"CODEX_THREAD_ID": "cx-sub-0002",
       hosts.PARENT_ENV: "codex:cx-pm-0001"}
SUB2 = {"CODEX_THREAD_ID": "cx-sub-0003",
        hosts.PARENT_ENV: "codex:cx-pm-0001"}


class Subagents(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_as(PM, "pm", "claim")[0], 0)

    def last_seen(self, sid, host="codex"):
        r = self.conn.execute("SELECT last_seen FROM host_sessions WHERE"
                              " project = 'demo' AND host = ? AND"
                              " session_id = ?", (host, sid)).fetchone()
        return r and r[0]

    def test_refreshes_the_parent_and_is_listed_under_it(self):
        self.clock.t += 3000  # 50 min without a command of the PM's own
        before = self.last_seen("cx-pm-0001")
        rc, _, err = self.run_as(SUB, "task", "list")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("ignored", err)
        self.assertGreater(self.last_seen("cx-pm-0001"), before)
        self.assertEqual(self.last_seen("cx-pm-0001/cx-sub-0002"),
                         hosts.now())
        self.run_as(SUB2, "status")
        # The role isn't stale an hour after the PM's own last command.
        self.clock.t += 1200
        st = hosts.status(self.conn, "demo", actor=self.actor("user"))
        self.assertFalse(st["stale"])
        rc, out, _ = self.run_as(ACTORS["other"], "pm", "claim")
        self.assertEqual(rc, 1, out)  # nobody takes the role over
        # One row for the PM, its sub-agents under it.
        self.run_as(SUB, "status")
        self.run_as(SUB2, "status")
        rc, out, _ = self.run_as("user", "--json", "host", "list")
        rows = json.loads(out)["sessions"]
        codex = [r for r in rows if r["host"] == "codex"]
        self.assertEqual([r["session"] for r in codex], ["cx-pm-0001"])
        self.assertEqual(sorted(c["session"] for c in codex[0]["subagents"]),
                         ["cx-sub-0002", "cx-sub-0003"])
        rc, out, _ = self.run_as("user", "host", "list", "--all")
        lines = out.splitlines()
        pm_line = [i for i, l in enumerate(lines)
                   if l.startswith("Codex session cx-pm-00  (PM)")][0]
        self.assertTrue(lines[pm_line + 1].startswith("  sub-agent cx-sub-0"))
        rc, out, _ = self.run_as(SUB, "pm", "status")
        self.assertIn("this session: a sub-agent of Codex session cx-pm-00 "
                      "(PM_PARENT_SESSION): it acts for that session", out)

    def test_may_run_what_a_worker_may(self):
        worker = WHO.index("worker")
        for argv, rule in COMMANDS:
            with self.subTest(cmd=" ".join(argv)):
                rc, out, err = self.run_as(SUB, *argv)
                refused = any(w in err for w in GATE_WORDS)
                self.assertEqual(refused, rule[worker] == "R", err)
                # User-only commands are refused without naming the session.
                if refused and not any(text in err for text in (*pm_gate.USER_ONLY_TEXTS, pm_gate.SOURCE_PM_ONLY_TEXT)):
                    self.assertIn("a sub-agent of Codex session cx-pm-00", err)
        # --force-pm gives it nothing; it never claims.
        rc, _, err = self.run_as(SUB, "sprint", "close", "--force-pm")
        self.assertEqual(rc, 2)
        self.assertIn("is for the PM", err)
        rc, out, _ = self.run_as(SUB, "--json", "pm", "claim")
        self.assertEqual(rc, 0)
        res = json.loads(out)
        self.assertEqual((res["won"], res["acts_for_pm"], res["role"]),
                         (None, True, "subagent"))
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cx-pm-0001")
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])
        # Nor releases the PM's role.
        rc, _, err = self.run_as(SUB, "pm", "release")
        self.assertEqual(rc, 2)
        self.assertIsNotNone(hosts.get_role(self.conn, "demo"))

    def test_a_bad_parent_is_ignored_and_the_session_is_itself(self):
        cases = (
            ("codex:cx-nobody-9", "ran no pm command in demo lately"),
            ("claude-code:cc-pm-0001", "names a Claude Code session, and "
                                       "this is a Codex session"),
            ("codex", "must be <host>:<session id>"),
            ("codex:a b", "must be a session id"),
            ("codex:cx-sub-0004", "names this session itself"),
        )
        for raw, words in cases:
            with self.subTest(parent=raw):
                env = {"CODEX_THREAD_ID": "cx-sub-0004",
                       hosts.PARENT_ENV: raw}
                rc, _, err = self.run_as(env, "status")
                self.assertEqual(rc, 0, err)
                self.assertIn("PM_PARENT_SESSION is ignored: ", err)
                self.assertIn(words, err)
                self.assertIn("this session counts as itself", err)
                # As itself: refused as "other", and it could claim.
                rc, _, err = self.run_as(env, "sprint", "close")
                self.assertIn("this session is not the PM", err)
        self.assertEqual(self.last_seen("cx-sub-0004"), hosts.now())

    def test_naming_any_recorded_session_is_not_a_promotion(self):
        # A Claude Code session that claims to be the Claude Code PM's
        # child gets less, not more: it can't run what the PM may.
        self.run_as("user", "pm", "release")
        self.assertEqual(self.run_as("pm", "pm", "claim")[0], 0)
        child = dict(ACTORS["other"])
        child[hosts.PARENT_ENV] = "claude-code:cc-pm-0001"
        rc, _, err = self.run_as(child, "sprint", "start", "S9")
        self.assertEqual(rc, 2)
        self.assertIn("a sub-agent of Claude Code session cc-pm-00", err)
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cc-pm-0001")

    def test_does_not_clear_the_parents_demotion_notice(self):
        self.run_as(ACTORS["other"], "pm", "claim", "--force")
        self.run_as(SUB, "task", "list")
        rc, _, err = self.run_as(PM, "status")
        self.assertIn("this session is no longer the PM of demo", err)


class BoardConnected(ServerTestCase):
    def test_sub_agents_on_their_parents_row(self):
        from pmtool import db
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        t = hosts.now()
        for sid in ("cx-pm-0001", "cx-pm-0001/cx-sub-0002",
                    "cx-pm-0001/cx-sub-0003"):
            conn.execute("INSERT INTO host_sessions (project, host,"
                         " session_id, first_seen, last_seen) VALUES"
                         " ('alpha', 'codex', ?, ?, ?)", (sid, t, t))
        conn.commit()
        data = self.get("/api/projects/alpha/hosts")
        self.assertEqual([s["session"] for s in data["connected"]],
                         ["cx-pm-0001"])
        self.assertEqual(len(data["connected"][0]["subagents"]), 2)
        from tests import board_files
        self.assertIn('"with " + n + (n === 1 ? " sub-agent" : " sub-agents")',
                      board_files.read("hosts-pm.js"))


if __name__ == "__main__":
    import unittest
    unittest.main()
