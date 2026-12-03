"""The scheduler's timer (docs/spikes/skill-schedules.md, section 1):
pm skill schedule install, stop, start and uninstall, and the timer's own
tick.

Nothing here runs the real launchctl or systemctl or writes the real
user's LaunchAgents or systemd folders: every test has a temporary HOME
(the default install laid out in it: ~/.skillpm/app linked to this
checkout, ~/.local/bin/pm, ~/.skillpm/pm.db) and points
PM_SCHEDULER_FAKE_BIN at fake programs that log their arguments. pm
refuses the fakes with the account's own home and the real programs with
any other (GuardTest)."""

import fcntl
import hashlib
import os
import plistlib
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pmtool import cli, db, install_guard, pm_gate
from pmtool import skill_schedule_install as installer
from pmtool import skill_schedule_tick as ticks
from pmtool import skill_schedules as schedules

ROOT = str(Path(__file__).resolve().parents[1])
UID = os.getuid()

FAKE_TOOL = r"""#!/bin/sh
dir=$(dirname "$0")
name=$(basename "$0")
echo "$name $*" >> "$dir/calls.log"
key=$1
[ "$key" = "--user" ] && key=$2
[ -f "$dir/fail-$key" ] && { echo "fake $key failed" >&2; exit 1; }
case "$name $key" in
  "launchctl print")
    case "$2" in
      */*/*) [ -f "$dir/loaded" ] || { echo "not found" >&2; exit 113; } ;;
      *) [ -f "$dir/no-domain" ] && { echo "no gui domain" >&2; exit 112; } ;;
    esac ;;
  "launchctl bootstrap")
    [ -f "$dir/loaded" ] && { echo "already loaded" >&2; exit 5; }
    : > "$dir/loaded" ;;
  "launchctl bootout")
    [ -f "$dir/loaded" ] || { echo "no such process" >&2; exit 3; }
    /bin/rm -f "$dir/loaded" ;;
  "systemctl show-environment")
    [ -f "$dir/no-domain" ] && { echo "no bus" >&2; exit 1; } ;;
esac
exit 0
"""

# The design's values (section 1), written out, not computed.
TIMER_BODY = """[Unit]
Description=SkillPM scheduler: check saved job schedules once a minute

[Timer]
OnCalendar=*-*-* *:*:00 UTC
AccuracySec=1s
OnActiveSec=1s
Persistent=true
WakeSystem=false
Unit=skillpm-scheduler.service

[Install]
WantedBy=timers.target
"""
SERVICE_BODY = """[Unit]
Description=SkillPM scheduler tick (pm skill schedule tick)

[Service]
Type=oneshot
ExecStart=%(exec)s
WorkingDirectory=~
Environment="HOME=%(home)s"
Environment="PATH=/usr/bin:/bin"
Environment="PM_DB=%(db)s"
Environment="PM_HOME=%(pm_home)s"
Environment="PM_SCHEDULER_TOKEN=%(token)s"
TimeoutStartSec=55s
KillMode=process
StandardOutput=null
StandardError=null
"""


def header(token):
    return ("# Written by pm skill schedule install (install %s); pm skill "
            "schedule uninstall removes it.\n" % hashlib.sha256(token.encode()).hexdigest())


class TimerCase(unittest.TestCase):
    PLATFORM = "darwin"
    HOME_NAME = "home"

    def setUp(self):
        install_guard.reset()
        self.addCleanup(install_guard.reset)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="pmsched."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, self.HOME_NAME)
        self.skillpm = os.path.join(self.home, ".skillpm")
        os.makedirs(self.skillpm)
        os.makedirs(os.path.join(self.home, ".local", "bin"))
        os.symlink(ROOT, os.path.join(self.skillpm, "app"))
        self.pm = os.path.join(self.home, ".local", "bin", "pm")
        os.symlink(os.path.join(self.skillpm, "app", "bin", "pm"), self.pm)
        self.db_path = os.path.join(self.skillpm, "pm.db")
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.fakes = os.path.join(self.tmp, "fakes")
        os.makedirs(self.fakes)
        for name in ("launchctl", "systemctl"):
            path = os.path.join(self.fakes, name)
            with open(path, "w") as f:
                f.write(FAKE_TOOL)
            os.chmod(path, 0o755)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin:relative/bin:/usr/bin",
                    "TMPDIR": os.environ.get("TMPDIR") or tempfile.gettempdir(),
                    installer.FAKE_BIN_ENV: self.fakes,
                    installer.FAKE_PLATFORM_ENV: self.PLATFORM}
        self.plist = os.path.join(self.home, "Library", "LaunchAgents",
                                  "com.skillpm.scheduler.plist")
        units = os.path.join(self.home, ".config", "systemd", "user")
        self.service = os.path.join(units, "skillpm-scheduler.service")
        self.timer = os.path.join(units, "skillpm-scheduler.timer")

    # ------------------------------------------------------------ helpers

    def row(self):
        return self.conn.execute("SELECT * FROM skill_scheduler WHERE id = 1").fetchone()

    def calls(self):
        try:
            with open(os.path.join(self.fakes, "calls.log")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def clear_calls(self):
        try:
            os.unlink(os.path.join(self.fakes, "calls.log"))
        except FileNotFoundError:
            pass

    def fail_on(self, key):
        open(os.path.join(self.fakes, "fail-" + key), "w").close()

    def install(self, env=None):
        return installer.install(self.conn, env or self.env, lambda t: True)

    def token(self):
        if self.PLATFORM == "darwin":
            with open(self.plist, "rb") as f:
                return plistlib.load(f)["EnvironmentVariables"]["PM_SCHEDULER_TOKEN"]
        with open(self.service) as f:
            for line in f:
                if line.startswith('Environment="PM_SCHEDULER_TOKEN='):
                    return line.strip()[len('Environment="PM_SCHEDULER_TOKEN='):-1]

    def states_seen(self):
        """Wrap each launchctl / systemctl call to record the stored
        timer_state at the moment it runs."""
        seen = []
        real = installer._run

        def run(t, name, *args):
            state = sqlite3.connect(self.db_path).execute(
                "SELECT timer_state FROM skill_scheduler").fetchone()[0]
            seen.append((args[0] if name == "launchctl" else args[1], state))
            return real(t, name, *args)
        patch = mock.patch.object(installer, "_run", side_effect=run)
        patch.start()
        self.addCleanup(patch.stop)
        return seen

    def mode(self, path):
        return stat.S_IMODE(os.lstat(path).st_mode)


# ---------------------------------------------------------------- launchd

class LaunchdTimerTest(TimerCase):
    def test_install_writes_the_exact_plist_and_activates(self):
        before = self.row()["revision"]
        data, text = self.install()
        self.assertEqual(self.mode(self.plist), 0o600)
        with open(self.plist, "rb") as f:
            plist = plistlib.load(f)
        token = plist["EnvironmentVariables"]["PM_SCHEDULER_TOKEN"]
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        self.assertEqual(plist, {
            "Label": "com.skillpm.scheduler",
            "ProgramArguments": [self.pm, "skill", "schedule", "tick"],
            "RunAtLoad": True,
            "StartCalendarInterval": [{"Minute": m} for m in range(60)],
            "EnvironmentVariables": {
                "HOME": self.home, "PM_HOME": self.skillpm, "PM_DB": self.db_path,
                "PATH": "/usr/bin:/bin", "PM_SCHEDULER_TOKEN": token},
            "WorkingDirectory": self.home,
            "StandardOutPath": "/dev/null",
            "StandardErrorPath": "/dev/null",
        })
        self.assertNotIn("KeepAlive", plist)
        self.assertEqual(self.calls(), [
            "launchctl print gui/%d" % UID,
            "launchctl enable gui/%d/com.skillpm.scheduler" % UID,
            "launchctl bootstrap gui/%d %s" % (UID, self.plist)])
        row = self.row()
        self.assertEqual((row["timer_state"], row["backend"], row["timer_error"]),
                         ("active", "launchd", None))
        self.assertEqual(row["tick_token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertIsNone(row["last_tick"])
        self.assertIsNotNone(row["activated_at"])
        self.assertEqual(row["revision"], before + 2)  # starting, then active
        self.assertEqual(text.splitlines()[0], "Scheduler installed")
        self.assertIn(self.plist, text)
        self.assertIn("launchctl print gui/%d/com.skillpm.scheduler" % UID, text)
        self.assertEqual(data["files"], [self.plist])
        self.assertEqual(data["scheduler"]["timer_state"], "active")
        self.assertNotIn(token, text)

    def test_a_second_install_changes_nothing(self):
        self.install()
        with open(self.plist, "rb") as f:
            first = f.read()
        revision = self.row()["revision"]
        self.clear_calls()
        data, text = self.install()
        self.assertEqual(self.calls(), [])
        with open(self.plist, "rb") as f:
            self.assertEqual(f.read(), first)
        self.assertEqual(self.row()["revision"], revision)
        self.assertIn("Already installed; nothing changed.", text)
        self.assertFalse(data["changed"])

    def test_install_repairs_an_interrupted_install_with_the_same_file(self):
        self.install()
        with open(self.plist, "rb") as f:
            first = f.read()
        self.conn.execute("UPDATE skill_scheduler SET timer_state = 'starting'")
        self.conn.commit()
        self.clear_calls()
        self.install()
        with open(self.plist, "rb") as f:
            self.assertEqual(f.read(), first)  # matching: not replaced
        self.assertEqual(self.row()["timer_state"], "active")
        self.assertIn("launchctl enable gui/%d/com.skillpm.scheduler" % UID, self.calls())

    def test_install_replaces_its_own_outdated_file_keeping_the_token(self):
        self.install()
        token = self.token()
        self.env["PATH"] = "/opt/tools/bin:/usr/bin"
        self.clear_calls()
        self.install()
        with open(self.plist, "rb") as f:
            plist = plistlib.load(f)
        self.assertEqual(plist["EnvironmentVariables"]["PATH"], "/opt/tools/bin:/usr/bin")
        self.assertEqual(self.token(), token)
        # Reloaded: the loaded copy is booted out before the new bootstrap.
        self.assertEqual(self.calls()[1:], [
            "launchctl enable gui/%d/com.skillpm.scheduler" % UID,
            "launchctl bootout gui/%d/com.skillpm.scheduler" % UID,
            "launchctl bootstrap gui/%d %s" % (UID, self.plist)])

    def test_failed_activation_rolls_back_and_stays_disarmed(self):
        self.fail_on("bootstrap")
        with self.assertRaises(installer.Refused) as caught:
            self.install()
        self.assertIn("the timer could not be started", str(caught.exception))
        self.assertIn("Run pm skill schedule install to retry", str(caught.exception))
        self.assertFalse(os.path.lexists(self.plist))
        self.assertIn("launchctl disable gui/%d/com.skillpm.scheduler" % UID, self.calls())
        row = self.row()
        self.assertEqual((row["timer_state"], row["timer_error"]),
                         ("error", "activation_failed"))
        out = ticks.tick(self.conn)
        self.assertTrue(out["disarmed"], out)
        # Retrying once the manager works installs it.
        os.unlink(os.path.join(self.fakes, "fail-bootstrap"))
        self.install()
        self.assertEqual(self.row()["timer_state"], "active")

    def test_no_gui_domain_is_manager_unavailable(self):
        open(os.path.join(self.fakes, "no-domain"), "w").close()
        with self.assertRaises(installer.Refused):
            self.install()
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.row()["timer_error"], "manager_unavailable")
        self.assertEqual(self.calls(), ["launchctl print gui/%d" % UID])

    def test_a_foreign_file_is_never_replaced(self):
        os.makedirs(os.path.dirname(self.plist))
        with open(self.plist, "wb") as f:
            f.write(b"<plist>someone else's</plist>")
        revision = self.row()["revision"]
        with self.assertRaises(installer.Refused) as caught:
            self.install()
        self.assertIn("was not written by pm skill schedule install", str(caught.exception))
        with open(self.plist, "rb") as f:
            self.assertEqual(f.read(), b"<plist>someone else's</plist>")
        self.assertEqual(self.calls(), [])
        self.assertEqual((self.row()["revision"], self.row()["timer_state"]),
                         (revision, "absent"))
        with self.assertRaises(installer.Refused):
            installer.uninstall(self.conn, self.env)
        self.assertTrue(os.path.exists(self.plist))

    def test_a_plist_of_another_install_is_foreign(self):
        self.install()
        self.conn.execute("UPDATE skill_scheduler SET tick_token_hash = ?",
                          (hashlib.sha256(b"other").hexdigest(),))
        self.conn.commit()
        with self.assertRaises(installer.Refused) as caught:
            self.install()
        self.assertIn("not written by this install", str(caught.exception))

    def test_a_link_at_the_destination_is_refused(self):
        os.makedirs(os.path.dirname(self.plist))
        target = os.path.join(self.tmp, "elsewhere.plist")
        open(target, "w").close()
        os.symlink(target, self.plist)
        with self.assertRaises(installer.Refused) as caught:
            self.install()
        self.assertIn("is a link", str(caught.exception))
        self.assertTrue(os.path.islink(self.plist))
        self.assertEqual(os.path.getsize(target), 0)

    def test_another_owners_file_is_foreign(self):
        self.install()
        stored = self.row()["tick_token_hash"]
        self.assertEqual(installer.classify(self.plist, stored)[0], "ours")
        with mock.patch("os.getuid", return_value=UID + 1):
            kind, why, _ = installer.classify(self.plist, stored)
        self.assertEqual(kind, "foreign")
        self.assertIn("belongs to another user", why)

    def test_stop_persists_the_gate_before_touching_the_timer(self):
        self.install()
        seen = self.states_seen()
        data, text = installer.stop(self.conn, self.env)
        self.assertEqual(text, "Scheduler stopped")
        self.assertEqual(seen, [("print", "stopped"), ("disable", "stopped"),
                                ("bootout", "stopped")])
        self.assertEqual(self.row()["timer_state"], "stopped")
        self.assertTrue(os.path.exists(self.plist))  # stop keeps the file
        self.assertTrue(ticks.tick(self.conn)["disarmed"])

    def test_start_activates_then_clears_the_gate(self):
        self.install()
        installer.stop(self.conn, self.env)
        self.conn.execute("UPDATE skill_scheduler SET last_tick = 5")
        self.conn.commit()
        seen = self.states_seen()
        data, text = installer.start(self.conn, self.env)
        self.assertEqual(text.splitlines()[0], "Scheduler started")
        self.assertEqual(seen, [("print", "starting"), ("enable", "starting"),
                                ("bootstrap", "starting")])
        row = self.row()
        self.assertEqual(row["timer_state"], "active")
        self.assertIsNone(row["last_tick"])
        self.assertIsNotNone(row["activated_at"])

    def test_install_and_start_never_override_pause_all(self):
        self.conn.execute("UPDATE skill_scheduler SET paused = 1")
        self.conn.commit()
        _, text = self.install()
        self.assertEqual(self.row()["paused"], 1)
        self.assertIn("All schedules are paused", text)
        installer.stop(self.conn, self.env)
        installer.start(self.conn, self.env)
        self.assertEqual(self.row()["paused"], 1)

    def test_a_failed_stop_leaves_the_timer_disarmed(self):
        self.install()
        self.fail_on("bootout")
        with self.assertRaises(installer.Refused) as caught:
            installer.stop(self.conn, self.env)
        self.assertIn("Run pm skill schedule stop to retry", str(caught.exception))
        self.assertEqual((self.row()["timer_state"], self.row()["timer_error"]),
                         ("error", "removal_failed"))

    def test_stop_of_an_unloaded_timer_is_harmless(self):
        self.install()
        os.unlink(os.path.join(self.fakes, "loaded"))
        installer.stop(self.conn, self.env)
        self.assertEqual(self.row()["timer_state"], "stopped")

    def test_start_without_its_file_is_a_config_conflict(self):
        self.install()
        installer.stop(self.conn, self.env)
        os.unlink(self.plist)
        with self.assertRaises(installer.Refused) as caught:
            installer.start(self.conn, self.env)
        self.assertIn("Run pm skill schedule install to retry", str(caught.exception))
        self.assertEqual(self.row()["timer_error"], "config_conflict")

    def test_stop_and_start_need_an_install(self):
        for action in (installer.stop, installer.start):
            with self.assertRaises(installer.Refused) as caught:
                action(self.conn, self.env)
            self.assertEqual(str(caught.exception), installer.NOT_INSTALLED)
        self.assertEqual(self.calls(), [])

    def test_uninstall_removes_exactly_what_install_wrote(self):
        self.conn.execute("UPDATE skill_scheduler SET paused = 1, daily_cap_cents = 700")
        self.conn.commit()
        self.install()
        other = os.path.join(os.path.dirname(self.plist), "com.example.other.plist")
        with open(other, "w") as f:
            f.write("other")
        seen = self.states_seen()
        data, text = installer.uninstall(self.conn, self.env)
        self.assertEqual(seen, [("print", "stopped"), ("disable", "stopped"),
                                ("bootout", "stopped")])
        self.assertFalse(os.path.lexists(self.plist))
        self.assertTrue(os.path.exists(other))
        self.assertEqual(text.splitlines()[:2], ["Scheduler removed", "Removed " + self.plist])
        self.assertEqual(data["removed"], [self.plist])
        row = self.row()
        self.assertEqual((row["timer_state"], row["backend"], row["tick_token_hash"],
                          row["timer_error"], row["activated_at"]),
                         ("absent", None, None, None, None))
        self.assertEqual((row["paused"], row["daily_cap_cents"]), (1, 700))
        self.clear_calls()
        data, text = installer.uninstall(self.conn, self.env)
        self.assertEqual(text, installer.NOTHING_TO_REMOVE)
        self.assertEqual(self.calls(), [])

    def test_the_lock_serializes_lifecycle_changes(self):
        fd = os.open(os.path.join(self.skillpm, installer.LOCK_NAME),
                     os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with self.assertRaises(installer.Refused) as caught:
            self.install()
        self.assertEqual(str(caught.exception), installer.BUSY)
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.row()["timer_state"], "absent")


# ---------------------------------------------------------------- the tick

class TimerTickTest(TimerCase):
    def tick_env(self, token, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin",
               installer.TOKEN_ENV: token}
        env.update(extra)
        return env

    def run_timer(self, env):
        with mock.patch.object(ticks, "tick") as tick:
            self.assertEqual(installer.timer_main(env), 0)
        return tick.call_count

    def test_only_the_installed_token_dispatches(self):
        self.install()
        token = self.token()
        env = self.tick_env(token)
        self.assertEqual(self.run_timer(env), 1)
        self.assertNotIn(installer.TOKEN_ENV, env)  # never passed on to a run
        self.assertEqual(self.run_timer(self.tick_env("0" * 64)), 0)
        self.assertEqual(self.run_timer(self.tick_env("")), 0)
        self.assertEqual(self.run_timer(self.tick_env(token, PM_AGENT="1")), 0)
        self.assertEqual(self.run_timer(self.tick_env(token, CLAUDECODE="1")), 0)
        other = os.path.join(self.tmp, "other.db")
        db.connect(other).close()
        self.assertEqual(self.run_timer(self.tick_env(token, PM_DB=other)), 0)
        self.assertEqual(self.run_timer(self.tick_env(
            token, PM_HOME=os.path.join(self.tmp, "elsewhere"))), 0)

    def test_a_leftover_timer_after_uninstall_does_nothing(self):
        self.install()
        token = self.token()
        installer.uninstall(self.conn, self.env)
        self.assertEqual(self.run_timer(self.tick_env(token)), 0)
        # A real run of it: not even a heartbeat.
        installer.timer_main(self.tick_env(token))
        self.assertIsNone(self.row()["last_tick"])

    def test_a_reinstall_invalidates_the_old_token(self):
        self.install()
        old = self.token()
        installer.uninstall(self.conn, self.env)
        self.install()
        self.assertNotEqual(self.token(), old)
        self.assertEqual(self.run_timer(self.tick_env(old)), 0)
        self.assertEqual(self.run_timer(self.tick_env(self.token())), 1)

    def test_the_timer_tick_is_disarmed_while_stopped(self):
        self.install()
        token = self.token()
        installer.stop(self.conn, self.env)
        installer.timer_main(self.tick_env(token))
        self.assertIsNotNone(self.row()["last_tick"])  # heartbeat only
        installer.start(self.conn, self.env)
        out = ticks.tick(self.conn)
        self.assertFalse(out["disarmed"], out)

    def subprocess_env(self, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin",
               "TMPDIR": self.env["TMPDIR"], "PM_INSIGHTS_AUTO": "0"}
        env.update(extra)
        return env

    def test_the_early_hook_runs_before_the_parser_and_plugins(self):
        self.install()
        token = self.token()
        code = ("import sys; from pmtool import cli\n"
                "def no(*a, **k): raise SystemExit('parser built')\n"
                "cli.build_parser = no\n"
                "rc = cli.main(['skill', 'schedule', 'tick'])\n"
                "loaded = [m for m in ('pmtool.skill_schedule_cmd', 'pmtool.plugins',"
                " 'pmtool.pm_gate') if m in sys.modules]\n"
                "print(rc, loaded)\n")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                           text=True, timeout=60,
                           env=self.subprocess_env(PM_SCHEDULER_TOKEN=token))
        self.assertEqual(r.stdout.strip(), "0 []", r.stderr)
        self.assertIsNotNone(self.row()["last_tick"])

    def test_the_installed_command_ticks_and_a_stale_token_does_not(self):
        self.install()
        token = self.token()
        r = subprocess.run([self.pm, "skill", "schedule", "tick"], capture_output=True,
                           text=True, timeout=60, cwd=self.home,
                           env=self.subprocess_env(PM_SCHEDULER_TOKEN="1" * 64))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertIsNone(self.row()["last_tick"])
        r = subprocess.run([self.pm, "skill", "schedule", "tick"], capture_output=True,
                           text=True, timeout=60, cwd=self.home,
                           env=self.subprocess_env(PM_SCHEDULER_TOKEN=token))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertIsNotNone(self.row()["last_tick"])
        # The ordinary command line with a stale token checks nothing either.
        self.conn.execute("UPDATE skill_scheduler SET last_tick = NULL")
        self.conn.commit()
        r = subprocess.run([self.pm, "--json", "skill", "schedule", "tick"],
                           capture_output=True, text=True, timeout=60, cwd=self.home,
                           env=self.subprocess_env(PM_SCHEDULER_TOKEN="2" * 64))
        self.assertEqual(r.stdout.strip(), '{\n  "tick": null\n}', r.stderr)
        self.assertIsNone(self.row()["last_tick"])


# ---------------------------------------------------------------- systemd

class SystemdTimerTest(TimerCase):
    PLATFORM = "linux"

    def expected_service(self, token, exec_line=None, home=None):
        home = home or self.home
        return header(token) + SERVICE_BODY % {
            "exec": exec_line or self.pm + " skill schedule tick", "home": home,
            "db": self.db_path, "pm_home": self.skillpm, "token": token}

    def test_install_writes_the_exact_units_and_activates(self):
        self.install()
        token = self.token()
        with open(self.timer) as f:
            self.assertEqual(f.read(), header(token) + TIMER_BODY)
        with open(self.service) as f:
            self.assertEqual(f.read(), self.expected_service(token))
        self.assertEqual((self.mode(self.timer), self.mode(self.service)), (0o600, 0o600))
        self.assertEqual(self.calls(), [
            "systemctl --user show-environment",
            "systemctl --user daemon-reload",
            "systemctl --user enable --now skillpm-scheduler.timer"])
        self.assertEqual((self.row()["timer_state"], self.row()["backend"]),
                         ("active", "systemd"))

    def test_stop_start_and_uninstall_calls(self):
        self.install()
        seen = self.states_seen()
        installer.stop(self.conn, self.env)
        self.assertEqual(seen, [("show-environment", "stopped"), ("disable", "stopped"),
                                ("stop", "stopped")])
        self.clear_calls()
        installer.start(self.conn, self.env)
        self.assertEqual(self.calls(), [
            "systemctl --user show-environment",
            "systemctl --user daemon-reload",
            "systemctl --user enable --now skillpm-scheduler.timer"])
        self.clear_calls()
        data, text = installer.uninstall(self.conn, self.env)
        self.assertEqual(self.calls(), [
            "systemctl --user show-environment",
            "systemctl --user disable --now skillpm-scheduler.timer",
            "systemctl --user stop skillpm-scheduler.service",
            "systemctl --user clean --what=state skillpm-scheduler.timer",
            "systemctl --user daemon-reload"])
        self.assertEqual(data["removed"], [self.timer, self.service])
        self.assertFalse(os.path.lexists(self.timer) or os.path.lexists(self.service))
        self.assertTrue(os.path.isdir(os.path.dirname(self.timer)))
        self.assertEqual(self.row()["timer_state"], "absent")

    def test_another_xdg_config_folder_is_refused(self):
        env = dict(self.env, XDG_CONFIG_HOME=os.path.join(self.tmp, "cfg"))
        with self.assertRaises(installer.Refused) as caught:
            self.install(env)
        self.assertEqual(str(caught.exception), installer.XDG)
        self.install(dict(self.env, XDG_CONFIG_HOME=os.path.join(self.home, ".config")))

    def test_a_foreign_timer_unit_is_never_replaced(self):
        os.makedirs(os.path.dirname(self.timer))
        with open(self.timer, "w") as f:
            f.write("[Timer]\nOnCalendar=daily\n")
        with self.assertRaises(installer.Refused):
            self.install()
        with open(self.timer) as f:
            self.assertEqual(f.read(), "[Timer]\nOnCalendar=daily\n")
        self.assertFalse(os.path.exists(self.service))


class SystemdEscapingTest(TimerCase):
    PLATFORM = "linux"
    HOME_NAME = 'we ird %h $USER "q" \\b'

    def test_special_characters_are_not_expanded(self):
        self.install()
        token = self.token()
        with open(self.service) as f:
            text = f.read()
        quoted = (self.pm.replace("\\", "\\\\").replace('"', '\\"')
                  .replace("%", "%%").replace("$", "$$"))
        self.assertIn('ExecStart="%s" skill schedule tick\n' % quoted, text)
        home = self.home.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        self.assertIn('Environment="HOME=%s"\n' % home, text)
        self.assertIn('Environment="PM_SCHEDULER_TOKEN=%s"\n' % token, text)
        self.assertNotIn("WorkingDirectory=" + self.home, text)


# ---------------------------------------------------------------- gates

class GuardTest(TimerCase):
    def refused(self, text, env=None, **kw):
        with self.assertRaises(installer.Refused) as caught:
            self.install(env)
        self.assertEqual(str(caught.exception), text)
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.row()["timer_state"], "absent")

    def test_the_real_programs_are_refused_with_a_temporary_home(self):
        env = dict(self.env)
        del env[installer.FAKE_BIN_ENV]
        with mock.patch("subprocess.run", side_effect=AssertionError("ran a program")):
            with self.assertRaises(installer.Refused) as caught:
                installer.install(self.conn, env, lambda t: True)
            for name in ("launchctl", "systemctl"):
                with self.assertRaises(installer.Refused):
                    installer._tool(name, env)
        self.assertIn(str(caught.exception), (installer.NOT_HERE, installer.UNSUPPORTED))
        self.assertFalse(os.path.lexists(self.plist))
        # Even if HOME were the account's own, this home's temporary paths
        # and a checkout that isn't the installed app keep them refused.
        with mock.patch.object(installer, "_own_login", return_value=True):
            self.assertFalse(installer._real_tools_allowed(env))
            os.unlink(os.path.join(self.skillpm, "app"))
            self.assertFalse(installer._real_tools_allowed(env))

    def test_the_fakes_are_refused_for_the_accounts_own_home(self):
        with mock.patch.object(installer, "_own_login", return_value=True):
            with self.assertRaises(installer.Refused) as caught:
                installer.backend_of(self.env)
        self.assertEqual(str(caught.exception), installer.FAKE_REFUSED)
        outside = dict(self.env, HOME="/nonexistent-home-for-test")
        with self.assertRaises(installer.Refused):
            installer._tool("launchctl", outside)

    def test_a_checkout_is_refused(self):
        os.unlink(os.path.join(self.skillpm, "app"))
        self.refused(installer.CHECKOUT)
        other = os.path.join(self.tmp, "other-checkout")
        os.makedirs(os.path.join(other, "pmtool"))
        os.symlink(other, os.path.join(self.skillpm, "app"))
        install_guard.reset()
        self.refused(installer.CHECKOUT)

    def test_a_missing_or_other_executable_is_refused(self):
        os.unlink(self.pm)
        self.refused(installer.NO_EXECUTABLE)
        os.symlink("/bin/sh", self.pm)
        self.refused(installer.NO_EXECUTABLE)

    def test_overrides_selecting_other_data_are_refused(self):
        other = os.path.join(self.tmp, "data")
        os.makedirs(other)
        db.connect(os.path.join(other, "pm.db")).close()
        self.refused(installer.OTHER_DATA, dict(self.env, PM_HOME=other))
        self.refused(installer.OTHER_DATA, dict(self.env, PM_DB=os.path.join(other, "pm.db")))
        # Naming the default data is not another selection.
        self.install(dict(self.env, PM_HOME=self.skillpm, PM_DB=self.db_path))
        self.assertEqual(self.row()["timer_state"], "active")

    def test_an_unsupported_platform(self):
        self.refused(installer.UNSUPPORTED, dict(self.env, PM_SCHEDULER_FAKE_PLATFORM="sunos5"))

    def test_only_the_user_at_a_terminal(self):
        tty = mock.Mock(isatty=lambda: True)
        for marker in ("PM_AGENT", "CLAUDECODE", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT"):
            with self.assertRaises(installer.Refused) as caught:
                installer._human(dict(self.env, **{marker: "1"}), "install", tty)
            self.assertEqual(str(caught.exception), pm_gate.USER_ONLY_TEXT)
        with self.assertRaises(installer.Refused) as caught:
            installer._human(self.env, "stop", mock.Mock(isatty=lambda: False))
        self.assertEqual(str(caught.exception), installer.TTY % "stop")
        installer._human(self.env, "install", tty)
        for name in ("install", "stop", "start", "uninstall"):
            self.assertIn("pmtool.skill_schedule_cmd.cmd_" + name, pm_gate.USER_ONLY)

    def test_no_flag_skips_the_question(self):
        parser = cli.build_parser([], plugins=False)
        for flag in ("--yes", "-y", "--force"):
            with self.assertRaises((SystemExit, cli._UsageError)), \
                    mock.patch("sys.stderr"):
                parser.parse_args(["skill", "schedule", "install", flag])


# ---------------------------------------------------------------- consent

class ConsentTest(TimerCase):
    """The real command at a pseudo-terminal."""

    def spawn(self, answer, extra=None, tty=True):
        env = dict(self.env, PM_INSIGHTS_AUTO="0")
        env.update(extra or {})
        if not tty:
            r = subprocess.run([self.pm, "skill", "schedule", "install"], env=env,
                               input=answer, capture_output=True, text=True,
                               timeout=60, cwd=self.home)
            return r.returncode, r.stdout + r.stderr
        master, slave = os.openpty()
        proc = subprocess.Popen([self.pm, "skill", "schedule", "install"], env=env,
                                stdin=slave, stdout=slave, stderr=slave,
                                cwd=self.home, close_fds=True)
        os.close(slave)
        out = b""
        sent = False
        deadline = time.monotonic() + 60
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.2)
                if ready:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        chunk = b""
                    if not chunk:
                        break
                    out += chunk
                if not sent and installer.QUESTION.strip().encode() in out:
                    os.write(master, answer.encode())
                    sent = True
                if proc.poll() is not None and not ready:
                    break
            rc = proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
        return rc, out.decode("utf-8", "replace").replace("\r\n", "\n")

    def test_blank_declines(self):
        rc, out = self.spawn("\n")
        self.assertEqual(rc, 0, out)
        question = out.index("Install the scheduler for this login? [y/N]")
        self.assertLess(out.index("pm checks the command list when the job uses pm"),
                        question)
        self.assertLess(out.index(self.plist), question)
        self.assertIn("Scheduler installation canceled", out[question:])
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.row()["timer_state"], "absent")

    def test_no_declines(self):
        rc, out = self.spawn("n\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("Scheduler installation canceled", out)
        self.assertFalse(os.path.lexists(self.plist))

    def test_yes_installs(self):
        rc, out = self.spawn("y\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("Scheduler installed", out)
        self.assertTrue(os.path.exists(self.plist))
        self.assertEqual(self.row()["timer_state"], "active")

    def test_without_a_terminal_nothing_is_asked_or_installed(self):
        rc, out = self.spawn("y\n", tty=False)
        self.assertEqual(rc, 2, out)
        self.assertIn(installer.TTY % "install", out)
        self.assertNotIn("[y/N]", out)
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.calls(), [])

    def test_an_agent_is_refused_even_at_a_terminal(self):
        rc, out = self.spawn("y\n", {"PM_AGENT": "1"})
        self.assertEqual(rc, 2, out)
        self.assertIn(pm_gate.USER_ONLY_TEXT, out)
        self.assertNotIn("[y/N]", out)
        self.assertFalse(os.path.lexists(self.plist))
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
