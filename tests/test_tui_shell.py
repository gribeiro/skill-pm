"""The terminal shell's pure pieces and real CLI under a pseudo-terminal."""

from contextlib import closing, contextmanager
from dataclasses import replace
import os
import signal
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import cli, db, plugin_trust, prefs, requests_store, roadmap, text_mask
from pmtool import tui_board, tui_cli, tui_frame, tui_model, tui_palette
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render
from scripts import proc_watch
from tests.tui_demo import SIZES, DemoStore, board_with_draft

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


class TuiFramedShellTest(DemoStore, unittest.TestCase):
    """Every screen inside the frame: the tab bar on the top row, the key
    bar on the bottom row, and the whole window filled exactly."""

    def states(self):
        s = self.state
        a = tui_model.refresh(self.conn, replace(s, screen="a"))
        r = tui_model.refresh(self.conn, replace(s, screen="r"))
        return {
            "Board": s, "Board keys page": handle_key(s, "?")[0],
            "Board answer box": board_with_draft(s, editing=True),
            "Ask the PM": a, "Ask the PM typing": handle_key(a, "n")[0],
            "Roadmap": r, "Roadmap goal sheet": handle_key(r, "enter")[0],
            "Roadmap dialogue": handle_key(r, "d")[0],
            "Roadmap keys page scrolled": handle_key(handle_key(r, "?")[0], "down")[0],
        }

    def test_every_screen_fills_every_size_with_colour_without_and_in_ascii(self):
        themes = (tui_frame.Theme(), tui_frame.Theme(colour=False),
                  tui_frame.Theme(colour=False, ascii=True))
        for name, state in self.states().items():
            for width, height in SIZES:
                for theme in themes:
                    with self.subTest(state=name, size=(width, height), theme=theme):
                        rows = render(state, width, height, theme)
                        self.assertEqual([sum(c.width for c in row) for row in rows],
                                         [width] * (height - 1) + [width - 1])
                        top, bottom = row_text(rows[0]), row_text(rows[-1])
                        self.assertTrue(top.startswith(" "), top)
                        self.assertTrue(top.endswith(" "), top)  # its right margin
                        self.assertTrue(bottom.startswith(" ") and bottom.strip(), bottom)
                        styles = {run.style for row in rows for run in row}
                        if not theme.colour:
                            self.assertFalse({w for st in styles for w in st.split()}
                                             & set(tui_frame.COLOURS))
                        if theme.ascii:
                            self.assertTrue(all(row_text(row).isascii() for row in rows))

    def test_first_and_last_rows_agree_between_screens(self):
        tops = {}
        for name, state in self.states().items():
            rows = render(state, 80, 24, False)
            tops[name] = row_text(rows[0]).replace("▌", " ").replace("▐", " ")
            self.assertRegex(row_text(rows[-1]), r"^ \S")
        right = {top.rstrip().rsplit(" ", 1)[1] for top in tops.values()}
        self.assertEqual(right, {"demo", "Keys"})
        self.assertEqual(len({top.rsplit("  ", 1)[0].rstrip() for top in tops.values()}), 1,
                         tops)

    def test_window_too_small_and_empty_windows(self):
        for name, state in self.states().items():
            modal = tui_model.screen_for(state).modal(state) and not state.help_open
            for colour in (False, True):
                with self.subTest(state=name, colour=colour):
                    lines = list(map(row_text, render(state, 38, 10, colour)))
                    self.assertEqual([line.rstrip() for line in lines],
                                     ["Window too small"] + [""] * 8 +
                                     ["Esc Back" if modal else "q Quit"])
                    self.assertEqual(list(map(row_text, render(state, 80, 9, colour)))[0]
                                     .rstrip(), "Window too small")
            self.assertEqual(render(state, 1, 1, False), ((),))
            self.assertEqual(render(state, 0, 0, False), ())

    def test_others_text_never_reaches_the_terminal_as_controls(self):
        db.add_task(self.conn, "demo", "hostile", HOSTILE, sprint="Board polish",
                    priority="P0", writer=text_mask.USER)
        db.update_task(self.conn, "demo", "hostile", status="in_progress",
                       writer=text_mask.USER)
        # The store refuses control characters in requests and goals; a
        # task title keeps them, and so may a view read from elsewhere.
        self.state = tui_model.refresh(self.conn, self.state)
        a = tui_model.refresh(self.conn, replace(self.state, screen="a"))
        rows = tuple(replace(r, body=HOSTILE) for r in a.ask.rows)
        r = tui_model.refresh(self.conn, replace(self.state, screen="r"))
        view = dict(r.roadmap.view, vision=HOSTILE, items=[
            dict(goal, title=HOSTILE, goal=HOSTILE) for goal in r.roadmap.view["items"]])
        for screen, state in (("b", self.state), ("a", replace(a, ask=replace(a.ask, rows=rows))),
                              ("r", replace(r, roadmap=replace(r.roadmap, view=view)))):
            text = "\n".join(map(row_text, render(state, 160, 45, True)))
            with self.subTest(screen=screen):
                self.assertIn("Visible", text)
                self.assertNotIn("EVIL TITLE", text)
                self.assertNotIn("ANOTHER TITLE", text)
                self.assertFalse(any(ord(ch) < 32 or 0x7f <= ord(ch) < 0xa0 for ch in text
                                     if ch != "\n"))

    def test_a_resize_keeps_the_selection_drafts_and_an_open_sheet(self):
        self.press("down", "]", "1")  # a card, the next question, a choice
        self.press("r", "right", "enter", "a", "n", *"half a thought", "esc", "r")
        before = self.state
        self.assertIsNotNone(before.sheet)
        for width, height in (*SIZES, (80, 24)):
            self.state = handle_key(self.state, "resize", width, height)[0]
            render(self.state, width, height, True)
        for screen in "bar":
            self.press(screen, width=39, height=10)
            self.press("resize", width=160, height=45)
        self.press("r")
        after = self.state
        self.assertEqual(after.sheet, before.sheet)
        self.assertEqual(after.ask.kept, before.ask.kept)
        self.assertEqual(after.ask.selected, before.ask.selected)
        self.assertEqual(after.roadmap.selected, before.roadmap.selected)
        self.assertEqual(after.roadmap.lane, before.roadmap.lane)
        board_before, board_after = before.board, after.board
        self.assertEqual((board_after.lane, board_after.ask, board_after.drafts),
                         (board_before.lane, board_before.ask, board_before.drafts))
        self.assertEqual(tui_board.selected(board_after), tui_board.selected(board_before))
        # The Ask draft being typed survives a resize too.
        self.press("a", "n", width=60, height=20)
        self.press("resize", width=39, height=10)
        self.assertEqual(self.state.ask.draft.text, "half a thought")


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
                self.assertEqual(updated.board.cards["backlog"][0].title, HOSTILE)
                self.assertEqual(updated.snapshot.requests[0]["body"], "A request")
                self.assertEqual(tui_model.SCREENS[2].badge(updated), 1)  # the goal
                self.assertIs(refresh(reader, updated), updated)
                self.assertFalse(reader.in_transaction)

    @unittest.skipUnless(curses is not None, "requires curses")
    def test_a_busy_poll_preserves_state_and_reads_the_next_commit(self):
        from pmtool import tui_terminal

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.db"
            with closing(db.connect(path)) as conn:
                db.upsert_project(conn, "demo")
                conn.execute("PRAGMA journal_mode = DELETE")
            # In rollback journal mode an exclusive writer blocks readers.
            # The production WAL store usually lets a poll read straight through.
            with closing(sqlite3.connect(path)) as reader, \
                    closing(sqlite3.connect(path)) as writer:
                reader.row_factory = sqlite3.Row
                state = refresh(reader, State("demo"))
                writer.row_factory = sqlite3.Row
                writer.execute("BEGIN EXCLUSIVE")
                self.assertIs(tui_terminal._poll(reader, state), state)
                self.assertFalse(reader.in_transaction)
                self.assertEqual(reader.execute("PRAGMA busy_timeout").fetchone()[0],
                                 5000)
                db.add_task(writer, "demo", "new-card", "Released after busy")
                updated = tui_terminal._poll(reader, state)
                self.assertEqual(updated.board.cards["backlog"][0].title,
                                 "Released after busy")
                self.assertFalse(reader.in_transaction)

    def test_piped_refusal_and_agent_refusal(self):
        for agent, message in (
            ({}, "pm tui needs an interactive terminal, so use pm status."),
            ({"PM_AGENT": "1"}, "Only you can run pm tui."),
            ({"CODEX_THREAD_ID": "test"}, "Only you can run pm tui."),
        ):
            with self.subTest(agent=agent):
                run = subprocess.run(
                    [sys.executable, str(PM), "tui"], capture_output=True,
                    text=True, env=dict(user_env(), **agent), timeout=15)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.stderr, f"pm: error: {message}\n")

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
            self.read_until(master, b"press a key to try it")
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
            # The thread of the request just sent is on show at once.
            with closing(db.connect(self.path)) as conn:
                requests_store.add_message(conn, "demo", 2, "A live PM reply",
                                           author="pm", writer=text_mask.USER)
            self.read_until(master, b"A live PM reply")
            os.write(master, b"q")
            self.read_until(master, b"\x1b[?2004l")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_colour_terminal_uses_the_palette(self):
        # 8 colours (TERM=xterm): the terminal's own yellow, as before.
        with self.session(TERM="xterm", COLORTERM="truecolor") as (child, master, _):
            out = self.read_until(master, b"Board")
            self.assertIn(b"\x1b[33m", out)  # the task's P1, yellow
            os.write(master, b"q")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_256_colours_draw_the_board_palette(self):
        index = tui_palette.nearest("dark")
        with self.session(COLORTERM="", PM_TUI_BACKGROUND="dark") as (child, master, _):
            out = self.read_until(master, b"Board")
            self.assertIn(b"\x1b[38;5;%dm1" % index["you"], out)  # Ask's badge, purple
            self.assertIn(b"\x1b[38;5;%dm\xe2\x96\x8cBoard" % index["accent"], out)
            self.assertNotIn(b"\x1b]4;", out)  # no colour redefined
            self.assertNotIn(b"\x1b]11;?", out)  # the background was said
            os.write(master, b"q")
            self.assertEqual(self.wait_for_exit(child, master), 0)

    def test_true_colour_redefines_and_restores_the_colours(self):
        warn = tui_palette.nearest("unknown")["warn"]
        hue = tui_palette.hues("unknown")["warn"]
        with self.session(COLORTERM="truecolor", COLORFGBG="") as (child, master, _):
            out = self.read_until(master, b"Board")
            # The terminal was asked for its background (nothing answers a
            # test pty, so the colours are the ones for both).
            self.assertIn(b"\x1b]11;?", out)
            red = round(int(hue[1:3], 16) * 1000 / 255) * 255 // 1000
            self.assertIn(b"\x1b]4;%d;rgb:%02X" % (warn, red), out.upper().replace(
                b"\x1b]4;%d;RGB:" % warn, b"\x1b]4;%d;rgb:" % warn))
            os.write(master, b"q")
            out = self.read_until(master, b"\x1b]104;")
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
