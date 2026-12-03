"""Machine snapshots use a suspend-like clock jump and one name-only ps."""

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from scripts import check_machine, run_tests
from tests.clock_jump import ClockJump

PS = """10 1 10 170.0 01:05 /run/check
11 10 11 99.9 01:04 /run/forked test
12 1 11 98.8 01:04 /run/reparented helper
13 11 13 97.7 01:02 /run/watchdog
14 1 10 96.6 02:04 /run/same group
20 1 20 15.0 1-03:01:02 /private/path/Video Encoder
21 1 21 30.5 02:02 /usr/bin/renderer
22 1 22 5.2 02:03 /usr/bin/compiler
23 1 23 4.0 02:03 /usr/bin/fourth
24 1 24 nan 02:04 /usr/bin/invalid
25 1 25 100.0 malformed /usr/bin/invalid
"""


class CheckMachineEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clock = ClockJump(temp.name)
        self.clock.patch(self)

    def test_snapshot_uses_one_ps_and_excludes_every_run_group(self):
        start = check_machine.sample()
        self.clock.jump(900)
        result = subprocess.CompletedProcess([], 0, PS, "")
        with mock.patch.object(check_machine.subprocess, "run",
                               return_value=result) as ps:
            snap = check_machine.snapshot(start, 10)
        ps.assert_called_once()
        self.assertEqual(ps.call_args.args[0],
                         ["ps", "-Aww", "-o", "pid=,ppid=,pgid=,pcpu=,etime=,comm="])
        self.assertEqual(check_machine.format_snapshot("check-end", snap),
                         "Machine sleep (check-end): 900.0s\n"
                         "  Outside CPU: 30.5%, elapsed 02:02, renderer\n"
                         "  Outside CPU: 15.0%, elapsed 1-03:01:02, Video Encoder\n"
                         "  Outside CPU: 5.2%, elapsed 02:03, compiler")

    def test_no_answer_is_distinct_from_a_quiet_machine(self):
        for proc in (subprocess.CompletedProcess([], 1, PS, ""),
                     subprocess.CompletedProcess([], 0, "", "")):
            with mock.patch.object(check_machine.subprocess, "run",
                                   return_value=proc):
                self.assertIsNone(check_machine.outside_cpu(10))
        with mock.patch.object(check_machine.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ps", 2)):
            self.assertIsNone(check_machine.outside_cpu(10))
        with mock.patch.object(check_machine.subprocess, "run", return_value=
                               subprocess.CompletedProcess([], 0,
                                                           PS.splitlines()[0], "")):
            self.assertEqual(check_machine.outside_cpu(10), [])

    def test_backwards_clock_step_reports_zero_sleep(self):
        start = check_machine.sample()
        self.clock.jump(-30)
        with mock.patch.object(check_machine, "outside_cpu", return_value=[]):
            sleep, _ = check_machine.snapshot(start, 10)
        self.assertEqual(sleep, 0)

    def test_flaky_report_uses_conditions_from_before_the_retry(self):
        data = {"run": 1, "skipped": 0, "unexpected": [], "times": {},
                "errors": [], "failures": [], "wall": 0.0}

        def run_unit(names, verbosity, base_tmp, label, live=False, machine=None):
            if live:
                self.clock.jump(900)
                failure = [("m.C.test_t", "AssertionError: first failure")]
                return label, dict(data, failures=failure), ""
            self.clock.jump(1200)
            return label, data, ""

        output = io.StringIO()
        with mock.patch.object(run_tests, "run_unit", run_unit), \
                mock.patch.object(run_tests, "_watch_parent"), \
                mock.patch.object(run_tests, "sweep_chrome"), \
                mock.patch.object(run_tests, "write_flaky_log"), \
                mock.patch.object(check_machine, "outside_cpu",
                                  side_effect=[[(8.0, "00:03", "encoder")], []]
                                  ) as ps, redirect_stdout(output):
            self.assertEqual(run_tests.main(["m", "--retry-failed", "1"]), 0)
        self.assertEqual(ps.call_args_list, [mock.call(os.getpid())] * 2)
        self.assertIn("FLAKY: m.C.test_t :: AssertionError: first failure\n"
                      "Machine sleep (flaky): 900.0s\n"
                      "  Outside CPU: 8.0%, elapsed 00:03, encoder", output.getvalue())
        self.assertIn("Machine sleep (test-run-end): 1200.0s\n"
                      "  Outside CPU: none reported", output.getvalue())

    def test_spawn_timeout_takes_snapshot_before_stopping_the_worker(self):
        start = check_machine.sample()
        self.clock.jump(600)
        proc = mock.Mock()
        proc.communicate.side_effect = [subprocess.TimeoutExpired("worker", 1),
                                        ("traceback", None)]
        proc.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(run_tests.subprocess, "Popen", return_value=proc), \
                mock.patch.object(run_tests, "_lifeline_fd", return_value=0), \
                mock.patch.object(run_tests, "leftover_errors", return_value=[]), \
                mock.patch.object(run_tests, "unit_timeout", return_value=1), \
                mock.patch.object(run_tests, "DUMP_SIGNAL", None), \
                mock.patch.object(check_machine, "outside_cpu", return_value=
                                  [(16.0, "00:08", "renderer")]) as ps, \
                redirect_stdout(io.StringIO()) as output:
            order = mock.Mock()
            order.attach_mock(ps, "snapshot")
            order.attach_mock(proc.kill, "kill")
            run_tests.run_unit(["m"], 1, tmp, "m.C",
                               machine=lambda: check_machine.snapshot(start, 10))
        self.assertEqual(order.mock_calls, [mock.call.snapshot(10), mock.call.kill()])
        self.assertIn("[run_tests] timed out after 1s (m.C)\n"
                      "Machine sleep (timeout): 600.0s\n"
                      "  Outside CPU: 16.0%, elapsed 00:08, renderer",
                      output.getvalue())

    def test_fork_timeout_takes_snapshot_before_asking_server_to_kill(self):
        start = check_machine.sample()
        self.clock.jump(600)
        server = run_tests.ForkServer()
        server.proc = mock.sentinel.server_process

        def send(msg):
            if "kill" in msg:
                server.waiting[msg["kill"]][0].set()
            return True

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(run_tests, "_FORK", server), \
                mock.patch.object(server, "_send", side_effect=send) as sent, \
                mock.patch.object(run_tests, "leftover_errors", return_value=[]), \
                mock.patch.object(run_tests, "unit_timeout", return_value=0), \
                mock.patch.object(check_machine, "outside_cpu",
                                  return_value=[]) as ps, \
                redirect_stdout(io.StringIO()) as output:
            order = mock.Mock()
            order.attach_mock(sent, "send")
            order.attach_mock(ps, "snapshot")
            run_tests.run_unit(["m"], 1, tmp, "m.C",
                               machine=lambda: check_machine.snapshot(start, 10))
        self.assertEqual([call[0] for call in order.mock_calls],
                         ["send", "snapshot", "send"])
        sent.assert_called_with({"kill": 1})
        self.assertIn("[run_tests] timed out after 0s (m.C)\n"
                      "Machine sleep (timeout): 600.0s\n"
                      "  Outside CPU: none reported", output.getvalue())
