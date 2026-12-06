"""Sprint 25 checks for published README animations and check diagnostics."""
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from tests.clock_jump import ClockJump
from tests.qa.test_cli_sprint25 import ROOT, Sprint25Fixture


class Sprint25PublishedEvidence(Sprint25Fixture):
    def test_readme_workflows_are_distinct_looping_animations(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("FFmpeg is required to decode the README GIFs")
        readme = (ROOT / "README.md").read_text()
        animations = re.findall(r"!\[(.*?)\]\((docs/design/shots/readme/[^)]+\.gif)\)", readme)
        self.assertEqual([Path(path).name for _, path in animations],
                         ["request-to-done.gif", "needs-you.gif", "roadmap.gif"])
        self.assertLess(readme.index(animations[0][1]), readme.index("\n## "))
        self.assertIn("Needs you", animations[1][0])
        self.assertIn("Roadmap", animations[2][0])
        for _, path in animations:
            with self.subTest(path=path):
                gif = ROOT / path
                self.assertIn(b"NETSCAPE2.0\x03\x01\x00\x00", gif.read_bytes())
                digest = self.cmd(ffmpeg, "-v", "error", "-threads", "1",
                                  "-ignore_loop", "1", "-i", str(gif),
                                  "-threads", "1", "-f", "framemd5", "-").stdout
                frames = {line.rsplit(",", 1)[1].strip()
                          for line in digest.splitlines() if not line.startswith("#")}
                self.assertGreater(len(frames), 1)
        self.assertIn("python3 scripts/board_gifs.py",
                      (ROOT / "README_AGENTS.md").read_text())
        self.assertIn("Show three looping demos on the README",
                      (ROOT / "CHANGELOG.md").read_text())

    def test_check_reports_sleep_and_cpu_before_retry_and_in_merge_event(self):
        clock = ClockJump(self.root)
        marker = self.root / "first-attempt"
        module = self.root / "s25_machine_probe.py"
        module.write_text(f"""from pathlib import Path
import unittest

class Sprint25SimulatedFlake(unittest.TestCase):
    def test_with_sleep(self):
        marker = Path({str(marker)!r})
        if not marker.exists():
            marker.touch()
            Path({clock.path!r}).write_text("42")
            self.fail("QA failure before retry")
""")
        ps = self.fake.with_name("ps")
        ps.write_text(f"""#!{sys.executable}
import os, sys
if sys.argv[1:] == ["-Aww", "-o", "pid=,ppid=,pgid=,pcpu=,etime=,comm="]:
    root = os.getppid()
    print(f"{{root}} 1 {{root}} 99.0 00:04 check")
    print("999999 1 999999 20.1 00:03 /qa/renderer")
else:
    os.execv("/bin/ps", ["ps", *sys.argv[1:]])
""")
        ps.chmod(0o755)
        clock_env = clock.env({"PYTHONPATH": os.pathsep.join((str(self.root), str(ROOT)))})
        command = [sys.executable, str(ROOT / "scripts/run_tests.py"),
                   "--jobs", "1", "--retry-failed", "1", "s25_machine_probe"]
        run = self.cmd(*command, env=clock_env)
        self.assertRegex(run.stdout, r"FLAKY: .*test_with_sleep :: AssertionError: QA failure before retry"
                         r"\nMachine sleep \(flaky\): 42\.0s\n"
                         r"  Outside CPU: 20\.1%, elapsed 00:03, renderer")
        self.assertIn("Machine sleep (test-run-end)", run.stdout)

        marker.unlink()
        clock.jump(0)
        test_cmd = shlex.join(["env", *(f"{k}={v}" for k, v in clock_env.items()), *command])
        self.pm("project", "set", "--test-cmd", test_cmd)
        self.add("diagnostics")
        self.pm("task", "move", "diagnostics", "review", "--branch", "pm/diagnostics")
        self.cmd("git", "branch", "pm/diagnostics")
        worktree = self.root / "diagnostics"
        self.cmd("git", "worktree", "add", "-q", str(worktree), "pm/diagnostics")
        self.cmd("git", "commit", "--allow-empty", "-qm", "Diagnostics", cwd=worktree)
        self.pm("merge", "diagnostics", "--no-push", env=clock_env)
        events = self.j("log", "--task", "diagnostics")["events"]
        landed, = [event for event in events if event["kind"] == "merge"]
        incident, = [entry for entry in landed["data"]["tests"]["machine"]
                     if entry["at"] == "flaky"]
        self.assertAlmostEqual(incident["sleep_seconds"], 42.0, delta=0.1)
        self.assertEqual(incident["outside_processes"],
                         [{"command": "renderer", "cpu_percent": 20.1, "elapsed": "00:03"}])
