"""A ``ps`` with no answer never makes a running process look gone
(worker-wrapper-alive-reads-unknown-as-dead).

On a loaded macOS machine ``ps -o command= -p PID`` can time out, or
print only ``(Python)`` for a live process whose arguments it could not
read (kb ``ps-args-unread-reads-as-dead``). ``worker_runtime``'s wrapper
check read either as "the wrapper is gone", so ``pm worker ps``,
``pm recover`` or any reader could fail a running worker's run as lost
("killed"), and ``pm worker launch`` would then start a second worker on
the same task. The board server's ``ps`` check had the same shape:
``pm serve --stop`` forgot a live board's record, and ``pm lan off``
said no board was reachable while one still listened on the network.
"No answer" now means "check again" everywhere; signals and refusals
that need a confirmed command line say so and do nothing.
"""

import os
import signal
import subprocess
import sys
from unittest import mock

from pmtool import (assistant, cli, lan_cli, server, squad_runtime,
                    worker_runtime)
from tests.test_worker_runtime import WorkerCase

REAL_RUN = subprocess.run


def ps_prints(out):
    """``subprocess.run`` answering every ``ps`` with ``out``."""
    def run(argv, *a, **kw):
        if argv and argv[0] == "ps":
            return subprocess.CompletedProcess(argv, 0, stdout=out)
        return REAL_RUN(argv, *a, **kw)
    return run


def ps_times_out(argv, *a, **kw):
    if argv and argv[0] == "ps":
        raise subprocess.TimeoutExpired(argv, kw.get("timeout") or 10)
    return REAL_RUN(argv, *a, **kw)


NO_ANSWER = {"(Python)": ps_prints("(Python)\n"),
             "timeout": ps_times_out}


def sleeper(case):
    """A live process that is not a worker wrapper nor a pm serve; ends
    by itself, and with the test."""
    p = subprocess.Popen([sys.executable, "-c",
                          "import time; time.sleep(60)"])
    case.addCleanup(lambda: (p.kill(), p.wait()))
    return p


class RunningWorkerUnderNoAnswer(WorkerCase):
    def setUp(self):
        super().setUp()
        os.environ["FAKE_MODE"] = "wait"
        self.d = self.launch()
        self.wait_for(self.records)

    def test_the_run_stays_running(self):
        for name, fake in NO_ANSWER.items():
            with self.subTest(ps=name):
                with mock.patch("subprocess.run", fake):
                    r = self.row()
                    text = self.pm("worker", "ps")
                    rec = self.pj("recover", "--apply")["tasks"][0]
                self.assertEqual(
                    (r["status"], r["alive"], r["liveness"], r["pid"]),
                    ("running", True, "unknown", self.d["pid"]))
                self.assertIn("pid %s unknown (ps failed; kept as running, "
                              "checked again next time)" % self.d["pid"],
                              text)
                self.assertEqual((rec["action"], rec["applied"]),
                                 ("running", False))
                self.assertEqual(self.events("run_finish"), [])
                self.assertEqual(self.pj("task", "show", "t1")["status"],
                                 "in_progress")
        # A later read that gets an answer: still running, now checked.
        r = self.row()
        self.assertEqual((r["status"], r["alive"], r["liveness"]),
                         ("running", True, "checked"))

    def test_launch_again_is_refused(self):
        with mock.patch("subprocess.run", NO_ANSWER["(Python)"]):
            _, err = self.pfail("worker", "launch", "t1", "--brief",
                                self.brief, "--force")
        self.assertIn("already running", err)

    def test_stop_signals_nothing_it_could_not_check(self):
        with mock.patch("subprocess.run", NO_ANSWER["timeout"]):
            _, err = self.pfail("worker", "stop", "t1")
        self.assertIn("couldn't check whether worker t1 (pid %s) is still "
                      "running" % self.d["pid"], err)
        self.assertIn("nothing was signalled, try again", err)
        self.assertTrue(squad_runtime.pid_exists(self.d["pid"]))
        self.assertEqual(self.row()["status"], "running")
        s = self.pj("worker", "stop", "t1")
        self.assertTrue(s["was_running"])

    def test_refusals_say_it_may_be_running(self):
        pid = self.d["pid"]
        with mock.patch("subprocess.run", NO_ANSWER["(Python)"]):
            self.assertIsNone(worker_runtime.wrapper_check(pid))
            self.assertTrue(worker_runtime.wrapper_alive(pid))
            self.assertFalse(worker_runtime.wrapper_alive(pid, unknown=False))
            self.assertEqual(
                worker_runtime.running_text("t1", pid),
                "pm worker t1 may be running (pid %s; ps gave no answer, try "
                "again)" % pid)
        self.assertEqual(worker_runtime.running_text("t1", pid),
                         "pm worker t1 is running (pid %s)" % pid)


class EndedWrapperUnderNoAnswer(WorkerCase):
    def test_a_gone_pid_needs_no_ps(self):
        # The pid is gone: dead without asking ps, so an ended run is
        # still noticed on a busy machine.
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        with mock.patch("subprocess.run", NO_ANSWER["timeout"]):
            self.assertIs(worker_runtime.wrapper_check(p.pid), False)
            self.assertIsNone(worker_runtime.running_text("t1", p.pid))

    def test_a_wrong_command_line_is_still_dead(self):
        p = sleeper(self)
        with mock.patch("subprocess.run", ps_prints("python3 -c sleep\n")):
            self.assertIs(worker_runtime.wrapper_check(p.pid), False)
            self.assertFalse(assistant._wrapper_alive(p.pid))


class AssistantSettleUnderNoAnswer(WorkerCase):
    def test_an_unchecked_wrapper_is_not_signalled(self):
        p = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(60)"],
                             start_new_session=True)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        run = {"pid": p.pid, "exit_file": os.path.join(self.tmp, "x.json")}
        with mock.patch("subprocess.run", NO_ANSWER["(Python)"]):
            assistant._settle(run, seconds=0.1)
        self.assertIsNone(p.poll())


class BoardServerUnderNoAnswer(WorkerCase):
    def setUp(self):
        super().setUp()
        self.p = sleeper(self)
        self.state = {"pid": self.p.pid, "host": "127.0.0.1", "port": 1,
                      "url": "http://127.0.0.1:1/",
                      "db": self.dbfile}
        server._write_state(self.state)

    def test_serve_check(self):
        for name, fake in NO_ANSWER.items():
            with self.subTest(ps=name), mock.patch("subprocess.run", fake):
                self.assertIsNone(server._serve_check(self.p.pid))
                self.assertFalse(server._is_serve_process(self.p.pid))
                self.assertTrue(server._is_serve_process(self.p.pid,
                                                         unknown=True))
        self.assertIs(server._serve_check(self.p.pid), False)

    def test_stop_keeps_the_record(self):
        with mock.patch("subprocess.run", NO_ANSWER["(Python)"]):
            with self.assertRaises(cli.PMError) as cm:
                server.stop_server()
        self.assertIn("couldn't check that pid %s is a pm serve process"
                      % self.p.pid, str(cm.exception))
        self.assertIsNotNone(server.read_state())
        self.assertIsNone(self.p.poll())
        # Answered: not a pm serve, so the record is stale.
        self.assertIn("not a pm serve process", server.stop_server()["note"])
        self.assertIsNone(server.read_state())

    def test_status_keeps_the_record(self):
        with mock.patch("subprocess.run", NO_ANSWER["timeout"]):
            state, answering = server.recorded_server()
        self.assertEqual((state["pid"], answering), (self.p.pid, False))
        self.assertIsNotNone(server.read_state())

    def test_restart_needs_a_confirmation(self):
        with mock.patch("subprocess.run", NO_ANSWER["(Python)"]):
            self.assertFalse(server._identified(self.state, None,
                                                self.dbfile))
            info = {"pid": self.p.pid, "db": self.dbfile}
            self.assertTrue(server._identified(self.state, info,
                                               self.dbfile))

    def test_lan_off_never_says_closed_about_an_unchecked_board(self):
        boards = [(self.p.pid, 1, "127.0.0.1", {"url": "http://x:1/"})]
        with mock.patch.object(lan_cli, "_boards", lambda: boards), \
                mock.patch("subprocess.run", NO_ANSWER["(Python)"]), \
                mock.patch.object(os, "kill") as kill:
            with self.assertRaises(cli.PMError) as cm:
                lan_cli.cmd_off(None, None)
        self.assertIn("may still be reachable from your network",
                      str(cm.exception))
        self.assertNotIn(signal.SIGUSR2, [c.args[1] for c in
                                          kill.call_args_list])
        self.assertIsNone(self.p.poll())
