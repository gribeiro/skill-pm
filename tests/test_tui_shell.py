"""The terminal shell's pure pieces and real CLI under a pseudo-terminal."""

from contextlib import closing, contextmanager
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import cli, db, plugin_trust, prefs, requests_store, roadmap, text_mask
from pmtool import tui_cli
from pmtool.tui_model import SCREENS, Snapshot, State, handle_key, refresh, screen_for
from pmtool.tui_render import Cell, render
from scripts import proc_watch

try:
    import curses
    import fcntl
    import pty
    import select
    import struct
    import termios
except ImportError:
    curses = None


PM = Path(__file__).resolve().parent.parent / "bin" / "pm"
HOSTILE = ("Visible\x1b[2J\x1b[1;1H\x1b]0;EVIL TITLE\x07"
           "\x9d0;ANOTHER TITLE\x9c\x1bPdiscard\x1b\\"
           "\x1b(B\x9b31m\x00\x7f\u202e\n界e\u0301")


def row_text(row):
    return "".join(cell.text for cell in row)


class TuiRenderAndKeysTest(unittest.TestCase):
    def setUp(self):
        self.state = State("demo", snapshot=Snapshot(
            1, (HOSTILE,), (), (HOSTILE,)))

    def unframed(self):
        """A screen still drawn with the title and status lines; a framed
        screen's own tests check its frame."""
        spec = next((s for s in SCREENS if not s.framed and s.key != "a"), None)
        if spec is None:
            self.skipTest("every screen with a preview is framed")
        return spec.key

    def test_each_screen_at_both_sizes_in_colour_and_mono(self):
        for width, height in ((80, 24), (120, 40)):
            for colour in (False, True):
                for key, name in (("b", "Board"), ("a", "Ask the PM"),
                                  ("r", "Roadmap")):
                    with self.subTest(width=width, height=height,
                                      colour=colour, screen=name):
                        state, actions = handle_key(self.state, key)
                        self.assertEqual(actions, ())
                        if screen_for(state).framed:
                            continue
                        lines = render(state, width, height, colour)
                        self.assertEqual(len(lines), height)
                        self.assertTrue(all(sum(c.width for c in row) < width
                                            for row in lines))
                        self.assertEqual(row_text(lines[0]),
                                         f"SkillPM | {name} | demo")
                        if key == "a":
                            self.assertIn("No requests.", map(row_text, lines))
                        else:
                            self.assertEqual(row_text(lines[2]), "Visible 界é")
                            self.assertEqual(lines[2],
                                             (Cell("Visible 界é", 11, "plain"),))
                        self.assertEqual(row_text(lines[-1]),
                                         "Live   ? Help   q Quit")
                        self.assertEqual(lines[0][0].style,
                                         "heading" if colour else "plain")
                        self.assertEqual(lines[-1][0].style,
                                         "status" if colour else "plain")

    def test_truncation_keeps_combining_marks_and_leaves_out_half_a_wide_cell(self):
        rows = ("x" * 78 + "界", "x" * 78 + "éz",
                "x" * 77 + "界́z")
        state = State("demo", screen=self.unframed(), snapshot=Snapshot(1, rows, (), rows))
        rows = render(state, 80, 24, False)
        self.assertEqual(row_text(rows[2]), "x" * 78)
        self.assertEqual(row_text(rows[3]), "x" * 78 + "é")
        self.assertEqual(row_text(rows[4]), "x" * 77 + "界́")

    def test_unterminated_control_string_is_removed(self):
        rows = ("hello\x1b]0;discard this", "hello\x9fdiscard this")
        state = State("demo", screen=self.unframed(), snapshot=Snapshot(1, rows, (), rows))
        self.assertEqual([row_text(row) for row in
                          render(state, 80, 24, False)[2:4]],
                         ["hello", "hello"])

    def test_help_keys_and_small_windows(self):
        self.state = State("demo", screen=self.unframed(), snapshot=self.state.snapshot)
        state, actions = handle_key(self.state, "?")
        self.assertFalse(actions)
        for width, height in ((40, 10), (80, 24), (120, 40)):
            help_text = "\n".join(map(row_text, render(state, width, height, False)))
            for line in ("Keyboard shortcuts", "b   Board", "a   Ask the PM",
                         "r   Roadmap", "?   Toggle help", "Esc Close help",
                         "q   Quit"):
                self.assertIn(line, help_text)
            self.assertNotIn("Visible", help_text)
        self.assertEqual(handle_key(state, "?"), (self.state, ()))
        self.assertEqual(handle_key(state, "\x1b"), (self.state, ()))
        switched, _ = handle_key(state, "r")
        self.assertEqual(switched.screen, "r")
        self.assertFalse(switched.help_open)
        self.assertIs(handle_key(switched, 410)[0], switched)  # resize
        self.assertIs(handle_key(switched, "r")[0], switched)
        self.assertEqual(handle_key(state, "q"), (state, ("quit",)))
        for colour in (False, True):
            lines = render(state, 20, 3, colour)
            self.assertEqual(list(map(row_text, lines)),
                             ["Window too small", "", "q Quit"])
        self.assertEqual(render(state, 1, 1, False), ((),))
        self.assertEqual(render(state, 0, 0, False), ())


class TuiStoreAndCliTest(unittest.TestCase):
    def test_no_reload_on_unchanged_or_unrelated_events(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.db"
            with closing(db.connect(path)) as reader, closing(db.connect(path)) as writer:
                db.upsert_project(writer, "demo")
                state = refresh(reader, State("demo"))
                db.upsert_project(writer, "other")
                with mock.patch("pmtool.archive.unarchived") as tasks:
                    self.assertIs(refresh(reader, state), state)
                    tasks.assert_not_called()
                db.add_task(writer, "demo", "task", HOSTILE, writer=text_mask.USER)
                requests_store.add_request(writer, "demo", "A request",
                                           writer=text_mask.USER)
                roadmap.add_item(writer, "demo", "A goal", "Its detail")
                updated = refresh(reader, state)
                self.assertGreater(updated.snapshot.event_id,
                                   state.snapshot.event_id)
                self.assertEqual(updated.snapshot.tasks, ("backlog  " + HOSTILE,))
                self.assertEqual(updated.snapshot.requests[0]["body"], "A request")
                self.assertEqual(updated.snapshot.goals, ("A goal  Its detail",))
                self.assertIs(refresh(reader, updated), updated)
                self.assertFalse(reader.in_transaction)

    def test_piped_refusal_and_agent_refusal(self):
        for agent, message in (
            ({}, "pm tui needs an interactive terminal, so use pm status."),
            ({"PM_AGENT": "1"}, "Only the user can run pm tui"),
            ({"CODEX_THREAD_ID": "test"}, "Only the user can run pm tui"),
        ):
            with self.subTest(agent=agent):
                run = subprocess.run(
                    [sys.executable, str(PM), "tui"], capture_output=True,
                    text=True, env=dict(user_env(), **agent), timeout=15)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")
                self.assertEqual(len(run.stderr.splitlines()), 1)
                self.assertIn(message, run.stderr)

    def test_windows_refusal(self):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(os.environ, user_env(), clear=True):
            with self.assertRaisesRegex(
                cli.PMError, "^pm tui is unavailable on Windows because "
                r"its Python standard library has no curses module\.$",
            ):
                tui_cli.cmd_tui(None, None)


def user_env():
    return {k: v for k, v in os.environ.items()
            if k not in (*plugin_trust.AGENT_ENVS, "COLUMNS", "LINES", "NO_COLOR",
                         "PM_NO_PLUGINS")}


PTY_ENTRY = """
import os, sys

if not os.environ.get("TUI_TEST_EXCEPTION"):
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])

from pmtool import tui_terminal
from pmtool.cli import main

def fail(*args):
    raise RuntimeError("injected draw failure")

tui_terminal.render = fail
sys.exit(main(sys.argv[2:]))
"""


def resize(fd, width, height):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))


@unittest.skipUnless(curses is not None, "requires curses and a Unix pty")
class TuiPtyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name) / "home"
        pm_home = home / "pmhome"
        pm_home.mkdir(parents=True)
        self.path = pm_home / "pm.db"
        fake = home / "fake-claude"
        fake.write_text("#!/bin/sh\nexit 91\n")
        fake.chmod(0o700)
        self.env = dict(user_env(), HOME=str(home), PM_HOME=str(pm_home),
                        PM_DB=str(self.path), TERM="xterm-256color",
                        PM_CLAUDE_BIN=str(fake), PM_INSIGHTS_AUTO="0",
                        LC_ALL="C.UTF-8", PYTHON_COLORS="0")
        with closing(db.connect(self.path)) as conn:
            db.upsert_project(conn, "demo")
            db.add_task(conn, "demo", "task", HOSTILE, writer=text_mask.USER)
            prefs.set_pref(conn, "project", "assistant.enabled", False, "demo")
            requests_store.add_request(conn, "demo", "Request preview",
                                       writer=text_mask.USER)
            roadmap.add_item(conn, "demo", "Goal preview")

    @contextmanager
    def session(self, **env):
        master, slave = pty.openpty()
        try:
            resize(slave, 80, 24)
            before = self.terminal_modes(slave)
            # A controlling terminal is revoked when its session leader exits
            # on macOS. Keep the pty detached so its modes can be compared.
            child = subprocess.Popen(
                [sys.executable, "-c", PTY_ENTRY, str(PM), "-p", "demo", "tui"],
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                env=dict(self.env, **env), cwd=PM.parent.parent)
            watch = proc_watch.watch(child.pid, "pm-tui-test", deadline_s=100)
            try:
                yield child, master, slave
                self.assertEqual(self.terminal_modes(slave), before)
            finally:
                if child.poll() is None:
                    child.kill()
                try:
                    self.wait_for_exit(child)
                finally:
                    proc_watch.release(watch)
                    if watch is not None:
                        self.wait_for_exit(watch)
        finally:
            os.close(master)
            os.close(slave)

    def terminal_modes(self, fd):
        modes = termios.tcgetattr(fd)
        # BSD sets PENDIN when canonical input resumes, until the next read.
        modes[3] &= ~getattr(termios, "PENDIN", 0)
        return modes

    def wait_for_exit(self, child, fd=None, timeout=10):
        deadline = time.monotonic() + timeout
        while (code := child.poll()) is None and time.monotonic() < deadline:
            if fd is None:
                time.sleep(0.02)
            elif select.select([fd], [], [], 0.02)[0]:
                os.read(fd, 65536)
        self.assertIsNotNone(code, f"process {child.pid} did not exit")
        return code

    def read_until(self, fd, token, timeout=10):
        end = time.monotonic() + timeout
        out = bytearray()
        while token not in out and time.monotonic() < end:
            if select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
                out.extend(os.read(fd, 65536))
        self.assertIn(token, out, bytes(out))
        return out

    def test_keys_live_refresh_resize_and_restoration(self):
        with self.session(NO_COLOR="") as (child, master, slave):
            out = self.read_until(master, b"Board")
            self.assertIn("Visible 界é".encode(), out)
            self.assertNotIn(b"EVIL TITLE", out)
            self.assertNotIn(b"ANOTHER TITLE", out)
            self.assertNotIn(b"\x1b[46m", out)
            os.write(master, b"a")
            self.read_until(master, b"Request preview")
            os.write(master, b"r")
            out = self.read_until(master, b"Goal")
            self.assertIn(b"Roadmap", out)
            os.write(master, b"?")
            self.read_until(master, b"Keyboard shortcuts")
            os.write(master, b"b")
            self.read_until(master, b"Board")
            resize(slave, 20, 4)
            child.send_signal(signal.SIGWINCH)
            self.read_until(master, b"Window too small")
            resize(slave, 120, 40)
            child.send_signal(signal.SIGWINCH)
            self.read_until(master, b"Board")
            with closing(db.connect(self.path)) as conn:
                db.add_task(conn, "demo", "live", "Live task added",
                            writer=text_mask.USER)
            self.read_until(master, b"Live task added")
            os.write(master, b"q")
            self.read_until(master, b"\x1b[?1049l")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_ask_pastes_edits_and_sends_a_request(self):
        with self.session(NO_COLOR="") as (child, master, _):
            self.read_until(master, b"Board")
            os.write(master, b"an")
            self.read_until(master, b"Enter Send")
            os.write(master, b"\x1b[200~" + "Ask 界\nKeep qra?".encode() + b"\x1b[201~")
            self.read_until(master, b"Keep qra?")
            os.write(master, b"\x1bOD!\x0f")  # xterm Left, then Ctrl+O
            self.read_until(master, "│?".encode())
            with closing(db.connect(self.path)) as conn:
                self.assertEqual(len(requests_store.list_requests(conn, "demo")), 1)
            os.write(master, b"\r")
            self.read_until(master, b"Request #2 sent.")
            with closing(db.connect(self.path)) as conn:
                self.assertEqual(requests_store.get_request(conn, "demo", 2)["body"],
                                 "Ask 界\nKeep qra!\n?")
            os.write(master, b"\r")
            self.read_until(master, b"You asked")
            with closing(db.connect(self.path)) as conn:
                requests_store.add_message(conn, "demo", 2, "A live PM reply",
                                           author="pm", writer=text_mask.USER)
            self.read_until(master, b"A live PM reply")
            os.write(master, b"q")
            self.read_until(master, b"\x1b[?2004l")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_colour_terminal_uses_the_palette(self):
        with self.session() as (child, master, _):
            out = self.read_until(master, b"Board")
            self.assertIn(b"\x1b[33m", out)  # the task's P1, yellow
            os.write(master, b"q")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_monochrome_terminal_and_ctrl_c_restore_modes(self):
        with self.session(TERM="vt100") as (child, master, slave):
            self.read_until(master, b"Board")
            flags = termios.tcgetattr(slave)[3]
            self.assertTrue(flags & termios.ISIG)
            self.assertFalse(flags & (termios.ECHO | termios.ICANON))
            child.send_signal(signal.SIGINT)  # the tty's Ctrl-C signal
            self.assertEqual(self.wait_for_exit(child, master), 130)

    def test_exception_restores_modes(self):
        with self.session(TUI_TEST_EXCEPTION="1") as (child, master, _):
            self.read_until(master, b"RuntimeError: injected draw failure")
            self.assertEqual(self.wait_for_exit(child, master), 1)
