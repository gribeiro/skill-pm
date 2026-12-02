"""The Squads page's data (task squads-page-data; docs/design/squads.md
sections 4 and 11): the lead's state from ONE function in the note's
order, liveness alive/dead/unknown, the active sprint's counts, the ready
titles, last_active and the lifetime spend, cached so a poll never reads
a whole log.

Nothing real is started: the leads are rows, state files, logs and exit
records written here; ``ps`` and the pid check are faked
(:class:`FakeProcs`), so a lead is alive because the test says so.
"""

import errno
import json
import os
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest import mock

import pmtool
from pmtool import (db, launch_claim, server, squad_messages, squad_reach,
                    squad_runtime, squad_spend, squad_state, squads)
from tests.test_cli import CLITestCase

P = "demo"
T0 = "2026-11-20T10:00:00Z"
WRAP_CMD = "/usr/bin/python3 -I /x/pmtool/worker_wrap.py --then [] e - -- claude"
_REAL_RUN = subprocess.run


class FakeProcs:
    """``pid_exists`` and ``ps`` for leads that don't exist: ``live`` pids
    run the lead's wrapper; ``fail`` makes every ``ps`` time out (a
    loaded machine). ``calls`` counts the ``ps`` runs."""

    def __init__(self):
        self.live, self.fail, self.calls = set(), False, 0

    def run(self, argv, *a, **kw):
        if not argv or argv[0] != "ps":
            return _REAL_RUN(argv, *a, **kw)
        self.calls += 1
        if self.fail:
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        fmt, pids = argv[argv.index("-o") + 1], argv[argv.index("-p") + 1]
        lines = []
        for p in pids.split(","):
            if int(p) in self.live:
                lines.append(("%s %s" % (p, WRAP_CMD)) if fmt.startswith("pid")
                             else WRAP_CMD)
        return subprocess.CompletedProcess(argv, 0 if lines else 1,
                                           "\n".join(lines) + "\n", "")

    def start(self, case):
        for p in (mock.patch.object(subprocess, "run", self.run),
                  mock.patch.object(squad_runtime, "pid_exists",
                                    lambda pid: bool(pid) and
                                    pid in self.live)):
            p.start()
            case.addCleanup(p.stop)


def result(subtype="success", reason="completed", cost=1.0, turns=3,
           denials=()):
    return {"type": "result", "subtype": subtype,
            "is_error": subtype != "success", "num_turns": turns,
            "total_cost_usd": cost, "terminal_reason": reason,
            "result": "done", "permission_denials": list(denials)}


def line(ev):
    return json.dumps(ev) + "\n"


class PageDataCase(CLITestCase):
    """Project demo with an active sprint S1; leads made of files."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        env = mock.patch.dict(os.environ, {
            "PM_HOME": self.home, "PM_NO_PLUGINS": "1",
            "PM_CLAUDE_BIN": os.path.join(self.tmp, "no-claude")})
        env.start()
        self.addCleanup(env.stop)
        squads.clear_liveness_cache()
        self.addCleanup(squads.clear_liveness_cache)
        squad_spend.clear()
        self.addCleanup(squad_spend.clear)
        squad_state._UNKNOWN_SINCE.clear()
        self.procs = FakeProcs()
        self.procs.start(self)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, P)
        db.add_sprint(self.conn, P, "S1")
        db.start_sprint(self.conn, P, "S1")
        db.add_sprint(self.conn, P, "S2")
        self.next_pid = 900100

    # ------------------------------------------------------------ seeding

    def squad(self, name, *tasks):
        """Squad ``name`` with tasks ``(slug, status[, sprint])``."""
        squads.add_squad(self.conn, P, name, goal="Goal of " + name)
        for t in tasks:
            slug, status = t[0], t[1]
            sprint = t[2] if len(t) > 2 else "S1"
            db.add_task(self.conn, P, slug, "Title " + slug, sprint=sprint,
                        squad=name)
            if status != "backlog":
                db.update_task(self.conn, P, slug, status=status)
        return name

    def lead(self, name, results=(result(),), exit=None, alive=False,
             sid=None, budget=20.0, log_text=None, kind="squad_launch"):
        """A lead run of squad ``name``: its session's log (``results``),
        state file, exit record (``exit``: returncode etc., or None) and
        launch event. ``alive``: its pid runs."""
        sid = sid or "%08d-0000-4000-8000-000000000000" % self.next_pid
        pid = self.next_pid
        self.next_pid += 1
        log, err = squad_runtime.log_paths(P, name, sid)
        os.makedirs(os.path.dirname(log), exist_ok=True)
        offset = os.path.getsize(log) if os.path.exists(log) else 0
        with open(log, "a") as f:
            f.write(log_text if log_text is not None else
                    "".join(line(r) for r in results))
        st = squad_runtime.read_state(P, name)
        runs = (st.get("runs") or []) + [{"kind": kind[6:], "pid": pid,
                                          "started": T0, "offset": offset}]
        exit_file = squad_runtime._exit_path(P, name, sid, len(runs))
        runs[-1]["exit_file"] = exit_file
        st.update({"session": sid, "pid": pid, "log": log, "err": err,
                   "exit_file": exit_file, "started": T0, "runs": runs,
                   "budget": budget, "cwd": self.tmp})
        squad_runtime.write_state(P, name, st)
        if exit is not None:
            squad_runtime.write_json(exit_file, dict(
                {"returncode": 0, "signal": None, "signals_received": [],
                 "ended": "2026-11-20T11:00:00Z", "error": None}, **exit))
        squads.update_squad(self.conn, P, name, lead_session=sid,
                            lead_pid=pid,
                            status="running" if alive else "stopped")
        db.log_event(self.conn, P, kind, None,
                     {"squad": name, "session": sid, "pid": pid, "log": log})
        if alive:
            self.procs.live.add(pid)
        return {"sid": sid, "pid": pid, "log": log, "exit_file": exit_file}

    def ask(self, name):
        squad_messages.ask(self.conn, P, name, {"questions": [{
            "header": "Layout", "question": "Rows or cards?",
            "options": [{"label": "Rows", "description": "one per squad"},
                        {"label": "Cards", "description": "a grid"}]}]})

    # ------------------------------------------------------------ reading

    def api(self, path="/api/squads?project=" + P):
        if not hasattr(self, "srv"):
            self.srv = server.BoardServer("127.0.0.1", 0)
            self.srv.quiet = True
            th = threading.Thread(target=self.srv.serve_forever,
                                  args=(0.05,), daemon=True)
            th.start()
            self.addCleanup(lambda: (self.srv.shutdown(),
                                     self.srv.server_close(), th.join(5)))
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        try:
            c.request("GET", path,
                      headers={"Host": "127.0.0.1:%d" % self.srv.port})
            r = c.getresponse()
            body = json.loads(r.read())
        finally:
            c.close()
        self.assertEqual(r.status, 200, body)
        return body

    def api_rows(self, archived=True):
        squads.clear_liveness_cache()
        d = self.api("/api/squads?project=%s%s" % (
            P, "&archived=1" if archived else ""))
        return {r["name"]: r for r in d["squads"]}

    def cli_states(self, name):
        """The lead's state as ``pm squad ps``, ``pm status --squads`` and
        ``pm squad show`` give it in JSON, and the word each prints."""
        ps = {r["name"]: r for r in self.j(
            "-p", P, "squad", "ps", "--archived")["squads"]}[name]
        st = {r["name"]: r for r in self.j(
            "-p", P, "status", "--squads", "--archived")["squads"]}[name]
        show = self.j("-p", P, "squad", "show", name)["rollup"]
        return ps, st, show


# ---------------------------------------------------------------- order

class DecideOrderTest(unittest.TestCase):
    """decide() alone: each state of the note's order from its facts, and
    each one beats every state below it."""

    # From the bottom of the order up: the facts that make each state,
    # added to everything below, so each step must win.
    LADDER = (
        ("stopped", {"session": True, "stopped": "t-stop"}, "t-stop"),
        ("running", {"liveness": "alive", "started": "t-run"}, "t-run"),
        ("waking", {"transition": ("waking", "t-wake")}, "t-wake"),
        ("has_work", {"liveness": "dead", "needs_resume": True}, "t-stop"),
        ("error", {"stop_reason": "error"}, "t-stop"),
        ("unreachable", {"unreachable": "t-unr"}, "t-unr"),
        ("unknown", {"liveness": "unknown", "last_alive": False,
                     "unknown_since": "t-unk"}, "t-unk"),
        ("waiting", {"question": {"created": "t-q"}}, "t-q"),
        ("archived", {"archived": True, "archived_at": "t-arch"}, "t-arch"),
    )

    def test_each_state_beats_the_ones_below(self):
        f = {"liveness": "dead"}
        self.assertEqual(squad_state.decide(f),
                         {"state": "not_started", "since": None,
                          "was": None})
        for state, add, since in self.LADDER:
            f = dict(f, **add)
            got = squad_state.decide(f)
            self.assertEqual((got["state"], got["since"]), (state, since),
                             (state, f))

    def test_the_problem_states_and_the_transitions(self):
        base = {"liveness": "dead", "session": True, "needs_resume": True,
                "stopped": "t"}
        for reason in squad_state.PROBLEMS:
            self.assertEqual(squad_state.decide(dict(
                base, stop_reason=reason))["state"], reason)
        # A stop the user asked for (interrupted) is not a problem.
        self.assertEqual(squad_state.decide(dict(
            base, stop_reason="interrupted"))["state"], "has_work")
        # A problem needs tasks left.
        self.assertEqual(squad_state.decide(dict(
            base, needs_resume=False, stop_reason="error"))["state"],
            "stopped")
        for tr in squad_state.TRANSITIONS:
            self.assertEqual(squad_state.decide(
                {"liveness": "alive", "transition": (tr, "t")})["state"], tr)
        # Never ran: not started even with work ready (Start, not Resume).
        self.assertEqual(squad_state.decide(
            {"liveness": "dead", "needs_resume": True})["state"],
            "not_started")

    def test_unknown_says_what_it_was(self):
        f = {"liveness": "unknown", "last_alive": True, "started": "t"}
        self.assertEqual(squad_state.decide(f)["was"], "running")
        f = {"liveness": "unknown", "last_alive": False, "session": True,
             "needs_resume": True, "stop_reason": "max_turns"}
        self.assertEqual(squad_state.decide(f)["was"], "max_turns")
        self.assertIsNone(squad_state.decide(
            {"liveness": "alive"})["was"])

    def test_order_and_words_cover_every_state(self):
        self.assertEqual(set(squad_state.ORDER), set(squad_state.WORDS))
        self.assertEqual(squad_state.word("has_work"), "Has work again")
        self.assertEqual(squad_state.word({"state": "unknown"}),
                         "Can't check now")


# ---------------------------------------------------------------- seeded

class EveryStateTest(PageDataCase):
    """One squad in each state, from stored facts; the API and the three
    CLI commands say the same state for each."""

    def setUp(self):
        super().setUp()
        c = self.conn
        self.want = {}

        def seed(state, name, *tasks):
            self.want[self.squad(name, *tasks)] = state
            return name

        seed("archived", "arch")
        self.ok("-p", P, "squad", "archive", "arch", "--yes")
        seed("has_work", "asker", ("ask-1", "backlog"))
        self.lead("asker", exit={})
        self.ask("asker")      # waiting for you: the page's and the text's
        seed("unreachable", "far", ("far-1", "backlog"))
        self.lead("far", exit={})
        sq = squads.get_squad(c, P, "far")
        db.log_event(c, P, "squad_wake", None, {
            "squad": "far", "squad_id": sq["id"], "ok": False,
            "why": "the folder is gone", "first": 1, "upto": 1})
        seed("ended_early", "early", ("early-1", "in_progress"))
        self.lead("early", exit={"returncode": 0})
        seed("max_turns", "turns", ("turns-1", "backlog"))
        self.lead("turns", results=[result("error_max_turns", "max_turns")],
                  exit={"returncode": 1})
        seed("budget", "money", ("money-1", "backlog"))
        self.lead("money", results=[result("error_max_budget_usd",
                                           "budget_exhausted")],
                  exit={"returncode": 1})
        seed("error", "broke", ("broke-1", "backlog"))
        self.lead("broke", results=[result("error_during_execution",
                                           "model_error")],
                  exit={"returncode": 1})
        seed("has_work", "again", ("again-1", "backlog"))
        self.lead("again", exit={})
        # Stopped by pm squad stop / the board's Stop (SIGINT: the last
        # result is aborted_tools) with a task in progress: its reason is
        # "interrupted", not a problem: has work again, not ended early.
        seed("has_work", "halted", ("halted-1", "in_progress"))
        self.lead("halted", results=[result("error_during_execution",
                                            "aborted_tools")],
                  exit={"returncode": 0, "signals_received": ["SIGINT"]})
        seed("starting", "start")
        # Past launch_claim.TTL_S of wall clock (a machine sleep while the
        # test runs: kb machine-sleep-jumps-the-wall-clock) only ps can
        # say the claim's holder is this same live process, and FakeProcs
        # stands in for ps: the claim would read as stale. The TTL is not
        # what this test checks.
        ttl = mock.patch.object(launch_claim, "TTL_S", float("inf"))
        ttl.start()
        self.addCleanup(ttl.stop)
        self.claim = launch_claim.claim(c, P, "squad", "start")
        seed("waking", "wake")
        self.lead("wake", exit={})
        squad_reach._add_pending(c, P, squads.get_squad(c, P, "wake"), 1, 1)
        seed("running", "run", ("run-1", "in_progress"))
        self.lead("run", alive=True)
        seed("not_started", "fresh", ("fresh-1", "backlog"))
        seed("stopped", "idle", ("idle-1", "done"), ("idle-2", "backlog",
                                                      "S2"))
        self.lead("idle", exit={})

    def test_api_and_cli_agree_on_every_state(self):
        rows = self.api_rows()
        got = {n: rows[n]["lead"]["state"] for n in self.want}
        self.assertEqual(got, self.want)
        for name, state in sorted(self.want.items()):
            ps, st, show = self.cli_states(name)
            for where, r in (("ps", ps), ("status", st), ("show", show)):
                self.assertEqual(r["lead"]["state"], state, (name, where))
            if name != "arch":   # pm squad show of the archived one too
                self.assertEqual(show["lead"], rows[name]["lead"], name)
        # The text prints the note's word; the question wins there.
        text = self.ok("-p", P, "status", "--squads", "--archived")
        self.assertIn("lead: Ended early", text)
        self.assertIn("lead: Waiting for you", text)
        self.assertIn("state: Hit its turn limit",
                      self.ok("-p", P, "squad", "ps"))
        self.assertIn("lead: Running", self.ok("-p", P, "squad", "show",
                                                 "run"))
        # ...and the server's lead.state never holds the question.
        self.assertEqual(rows["asker"]["lead"]["state"], "has_work")

    def test_liveness_and_since(self):
        rows = self.api_rows()
        self.assertEqual(rows["run"]["liveness"], "alive")
        self.assertEqual(rows["again"]["liveness"], "dead")
        self.assertEqual(rows["fresh"]["liveness"], "dead")
        self.assertEqual(rows["run"]["lead"]["since"], T0)
        self.assertEqual(rows["early"]["lead"]["since"],
                         "2026-11-20T11:00:00Z")      # the exit record
        self.assertEqual(rows["start"]["lead"]["since"],
                         self.claim["started"])
        self.assertTrue(rows["arch"]["lead"]["since"])  # archived_at
        self.assertIsNone(rows["fresh"]["lead"]["since"])
        self.assertIsNone(rows["fresh"]["last_active"])
        self.assertIsNone(rows["fresh"]["spend"])
        self.assertTrue(rows["run"]["last_active"])
        sup = rows[squads.SUPERVISOR]
        self.assertEqual((sup["lead"], sup["liveness"], sup["spend"]),
                         (None, None, None))

    def test_the_thread_says_the_same(self):
        # "Can't be woken" and "Waking up" are what the squad's thread
        # (squad-thread-data.js reads its ``lead``) says.
        rows = self.api_rows()
        for name, thread in (("far", "unreachable"), ("wake", "waking"),
                             ("again", "stopped"), ("run", "running")):
            sq = squads.get_squad(self.conn, P, name)
            self.assertEqual(squad_reach.lead_state(self.conn, P, sq),
                             thread, name)
            self.assertEqual(rows[name]["lead"]["state"] in (
                "unreachable", "waking"), thread in ("unreachable",
                                                     "waking"), name)

    def test_one_ps_for_every_lead(self):
        self.lead("again", alive=True, kind="squad_resume")
        self.procs.calls = 0
        rows = self.api_rows()
        self.assertEqual(self.procs.calls, 1)
        self.assertEqual(rows["again"]["lead"]["state"], "running")
        # Within the liveness TTL a poll runs no ps at all.
        self.api("/api/squads?project=" + P)
        self.assertEqual(self.procs.calls, 1)

    def test_claim_released_is_no_longer_starting(self):
        launch_claim.release(self.conn, self.claim)
        self.assertEqual(self.api_rows()["start"]["lead"]["state"],
                         "not_started")

    def test_a_board_action_under_way(self):
        # squads-page-actions' record (prefs launch.board.NAME): read
        # through its module's live() and DOING.
        fake = types.SimpleNamespace(
            live=lambda rec: rec.get("token") == "tok",
            DOING={"start": "starting", "resume": "starting",
                   "stop": "stopping"})
        with mock.patch.dict(sys.modules, {"pmtool.squad_actions": fake}), \
                mock.patch.object(pmtool, "squad_actions", fake,
                                  create=True):
            for action, state in (("stop", "stopping"),
                                  ("resume", "starting")):
                with self.conn:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO prefs (scope, project, key,"
                        " value, updated) VALUES ('project', ?, ?, ?, ?)",
                        (P, launch_claim.key("board", "run"), json.dumps(
                            {"token": "tok", "action": action,
                             "started": "t-b"}), T0))
                lead = self.api_rows()["run"]["lead"]
                self.assertEqual((lead["state"], lead["since"]),
                                 (state, "t-b"))


class UnknownLivenessTest(PageDataCase):
    def setUp(self):
        super().setUp()
        self.squad("run", ("run-1", "in_progress"))
        self.lead("run", alive=True)
        self.squad("was", ("was-1", "backlog"))
        self.lead("was", exit={})            # dead by its exit record
        self.squad("gone", ("gone-1", "backlog"))
        self.gone = self.lead("gone", alive=True)
        self.now = [1000.0]
        p = mock.patch.object(squads, "clock", lambda: self.now[0])
        p.start()
        self.addCleanup(p.stop)

    def test_ps_fails_unknown_never_dead(self):
        self.assertEqual(self.api_rows()["run"]["liveness"], "alive")
        self.procs.fail = True
        self.now[0] += squads.LIVENESS_TTL + 1
        rows = {r["name"]: r for r in self.api(
            "/api/squads?project=" + P)["squads"]}
        run = rows["run"]
        self.assertEqual(run["liveness"], "unknown")
        self.assertEqual(run["lead"]["state"], "unknown")
        self.assertEqual(run["lead"]["was"], "running")
        self.assertTrue(run["lead"]["since"])
        self.assertTrue(run["alive"])            # the last known answer
        self.assertFalse(run["needs_resume"])
        # An exit record needs no ps: dead, and its state is known.
        self.assertEqual(rows["was"]["liveness"], "dead")
        self.assertEqual(rows["was"]["lead"]["state"], "has_work")
        # The CLI says the same, and changes nothing.
        squads.clear_liveness_cache()
        ps, st, show = self.cli_states("run")
        for r in (ps, st, show):
            self.assertEqual(r["lead"]["state"], "unknown")
        self.assertEqual(ps["liveness"], "unknown")
        self.assertEqual(st["liveness"], "unknown")
        self.assertIn("state: Can't check now", self.ok("-p", P, "squad",
                                                        "ps"))
        self.assertEqual(squads.get_squad(self.conn, P, "run")["status"],
                         "running")
        # ps works again: known again, "since" forgotten.
        self.procs.fail = False
        self.assertEqual(self.api_rows()["run"]["lead"]["state"], "running")
        self.assertNotIn((P, "run"), squad_state._UNKNOWN_SINCE)

    def test_lead_controls_share_the_rows_liveness(self):
        # One ps per poll, and lead_controls (squad_actions) can never
        # disagree with the row's liveness: it reads the row's.
        self.api_rows()
        self.procs.fail = True
        self.now[0] += squads.LIVENESS_TTL + 1
        self.procs.calls = 0
        rows = {r["name"]: r for r in self.api(
            "/api/squads?project=" + P)["squads"]}
        self.assertEqual(self.procs.calls, 1)
        for name in ("run", "gone", "was"):
            self.assertEqual(rows[name]["lead_controls"]["liveness"],
                             rows[name]["liveness"], name)
        self.assertEqual(rows["run"]["lead_controls"]["liveness"], "unknown")
        self.assertFalse(rows["run"]["lead_controls"]["can_start"])
        one = self.api("/api/squads/%s/run" % P)["squad"]
        self.assertEqual((one["liveness"], one["lead_controls"]["liveness"]),
                         ("unknown", "unknown"))

    def test_a_ps_that_dies_without_output_is_unknown(self):
        def run(argv, *a, **kw):
            if argv and argv[0] == "ps":
                return subprocess.CompletedProcess(argv, -9, "", "")
            return _REAL_RUN(argv, *a, **kw)
        with mock.patch.object(subprocess, "run", run):
            got = squad_runtime.ps_commands([4242, 4343])
        self.assertEqual(got, {4242: ("unknown", None),
                               4343: ("unknown", None)})
        with mock.patch.object(subprocess, "run", side_effect=OSError(
                errno.EAGAIN, "busy")):
            self.assertEqual(squad_runtime.ps_commands([7])[7][0],
                             "unknown")


# ---------------------------------------------------------------- sprint

class SprintFiguresTest(PageDataCase):
    def test_active_sprint_counts_and_ready_titles(self):
        self.squad("web", ("w1", "done"), ("w2", "review"), ("w3", "backlog"),
                   ("w4", "backlog"), ("w5", "backlog", "S2"),
                   *[("r%d" % i, "backlog") for i in range(6)])
        self.squad("empty", ("e1", "backlog", "S2"))
        # The page asks for every sprint today: the sprint figures stay the
        # active sprint's.
        rows = self.api_rows()
        web = rows["web"]
        self.assertEqual(web["sprint"]["name"], "S1")
        self.assertEqual((web["sprint"]["total"], web["sprint"]["done"]),
                         (10, 1))
        self.assertEqual(web["sprint"]["counts"]["review"], 1)
        self.assertEqual(web["total"], 11)           # the lanes: all tasks
        self.assertEqual(web["sprint"]["ready"], 8)
        self.assertEqual(len(web["ready_titles"]), squad_state.READY_CAP)
        self.assertEqual(web["ready_titles"][0]["title"],
                         "Title " + web["ready_titles"][0]["slug"])
        self.assertNotIn("w5", [t["slug"] for t in web["ready_titles"]])
        empty = rows["empty"]
        self.assertTrue(empty["sprint"]["empty"])
        self.assertEqual(empty["sprint"]["total"], 0)
        self.assertEqual(empty["ready_titles"], [])
        # The same with ?sprint=S1, and the lead state agrees either way.
        s1 = {r["name"]: r for r in self.api(
            "/api/squads?project=%s&sprint=S1" % P)["squads"]}
        self.assertEqual(s1["web"]["sprint"], web["sprint"])
        self.assertEqual(s1["web"]["lead"], web["lead"])

    def test_no_active_sprint(self):
        self.squad("web", ("w1", "done"), ("w2", "backlog", "S2"))
        self.conn.execute("UPDATE sprints SET status = 'planned' WHERE"
                          " project = ?", (P,))
        self.conn.commit()
        web = self.api_rows()["web"]
        self.assertIsNone(web["sprint"]["name"])
        self.assertEqual((web["sprint"]["total"], web["sprint"]["done"]),
                         (2, 1))
        self.assertEqual([t["slug"] for t in web["ready_titles"]], ["w2"])


# ---------------------------------------------------------------- spend

class SpendTest(PageDataCase):
    def test_lifetime_over_runs_and_sessions(self):
        self.squad("qa", ("q1", "backlog"))
        denied = {"tool_name": "Bash", "tool_use_id": "u1",
                  "tool_input": {"command": "rm -rf build"}}
        a = self.lead("qa", results=[result(cost=2.0, turns=10),
                                     result(cost=5.0, turns=4,
                                            denials=[denied])], exit={})
        # A resume of the same session appends to its log: cumulative cost.
        self.lead("qa", sid=a["sid"], results=[result(cost=7.5, turns=2)],
                  exit={}, kind="squad_resume")
        # A new launch: a new session and log.
        b = self.lead("qa", results=[result(cost=1.25, turns=6)],
                      alive=True)
        spend = self.api_rows()["qa"]["spend"]
        self.assertEqual(spend["cost_usd"], 8.75)        # 7.5 + 1.25
        self.assertEqual((spend["runs"], spend["sessions"]), (3, 2))
        self.assertEqual(spend["turns"], 22)
        self.assertEqual((spend["denials"], spend["denied"]),
                         (1, ["Bash(rm -rf build)"]))
        self.assertEqual(spend["budget"], 20.0)
        # The run still going: its log's results so far.
        self.assertEqual(spend["run_cost_usd"], 1.25)
        with open(b["log"], "a") as f:
            f.write(line(result(cost=3.0, turns=1)))
        spend = self.api_rows()["qa"]["spend"]
        self.assertEqual((spend["cost_usd"], spend["run_cost_usd"]),
                         (10.5, 3.0))
        # pm squad ps has the same lifetime figure.
        ps = {r["name"]: r for r in self.j("-p", P, "squad", "ps")[
            "squads"]}["qa"]
        self.assertEqual(ps["spend"]["cost_usd"], 10.5)

    def test_a_gone_log_counts_from_its_exit_event(self):
        self.squad("qa")
        a = self.lead("qa", results=[result(cost=4.0)], exit={})
        db.log_event(self.conn, P, "squad_exit", None, {
            "squad": "qa", "session": a["sid"], "cost_usd": 4.0,
            "turns": 3, "denials": 0})
        self.lead("qa", results=[result(cost=1.0)], exit={})
        os.remove(a["log"])
        self.assertEqual(self.api_rows()["qa"]["spend"]["cost_usd"], 5.0)


class SpendCacheTest(PageDataCase):
    def test_unchanged_log_is_not_read_again(self):
        self.squad("qa")
        a = self.lead("qa", results=[result(cost=1.0)] * 3, exit={})
        self.api_rows()
        reads = dict(squad_spend.stats)
        for _ in range(3):
            self.api_rows()
        self.assertEqual(squad_spend.stats, reads)       # not one byte
        # Grown: only the new bytes are read.
        extra = line(result(cost=2.0))
        with open(a["log"], "a") as f:
            f.write(extra + '{"type": "assistant"')     # a line being written
        self.assertEqual(self.api_rows()["qa"]["spend"]["cost_usd"], 2.0)
        self.assertEqual(squad_spend.stats["bytes"] - reads["bytes"],
                         len(extra) + len('{"type": "assistant"'))
        self.assertEqual(squad_spend.stats["reads"], reads["reads"] + 1)
        # Rewritten shorter: read again from the start.
        with open(a["log"], "w") as f:
            f.write(line(result(cost=0.5)))
        self.assertEqual(self.api_rows()["qa"]["spend"]["cost_usd"], 0.5)
        self.assertEqual(squad_spend.stats["reads"], reads["reads"] + 2)

    def test_same_figures_as_a_whole_read(self):
        path = os.path.join(self.tmp, "x.jsonl")
        evs = [result(cost=c, turns=2) for c in (1.0, 3.0, 0.5, 2.0)]
        with open(path, "w") as f:
            f.write("".join(line(e) for e in evs[:2]))
        squad_spend.totals(path)
        with open(path, "a") as f:
            f.write("".join(line(e) for e in evs[2:]))
        self.assertEqual(squad_spend.totals(path),
                         squad_runtime.session_totals(path))


class LargeLogPollTest(PageDataCase):
    """A poll with a 50 MB lead log among 8 squads: the first poll reads
    the log once; the next ones read nothing and stay fast."""

    def test_poll_with_a_50mb_log(self):
        filler = line({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "x" * 950}]}})
        for i in range(8):
            name = self.squad("sq%d" % i, ("t%d" % i, "backlog"))
            if i == 0:
                n = (50 << 20) // len(filler) + 1
                text = "".join(filler for _ in range(n // 2)) + \
                    line(result(cost=10.0)) + \
                    "".join(filler for _ in range(n - n // 2)) + \
                    line(result(cost=12.0))
                self.lead(name, log_text=text, alive=True)
            else:
                self.lead(name, results=[result(cost=float(i))], exit={})
        self.assertGreaterEqual(os.path.getsize(self.lead_log("sq0")),
                                50 << 20)
        t = time.monotonic()
        first = self.api_rows()
        cold = time.monotonic() - t
        before = dict(squad_spend.stats)
        warm = []
        for _ in range(3):
            t = time.monotonic()
            rows = self.api_rows()
            warm.append(time.monotonic() - t)
        self.assertEqual(squad_spend.stats, before)      # no log read
        self.assertEqual(rows["sq0"]["spend"]["cost_usd"], 12.0)
        self.assertEqual(rows, first)
        # Generous for a loaded machine: a whole read of the log takes
        # longer than this on its own.
        self.assertLess(min(warm), 1.0, (cold, warm))

    def lead_log(self, name):
        return squad_runtime.read_state(P, name)["log"]


if __name__ == "__main__":
    unittest.main()
