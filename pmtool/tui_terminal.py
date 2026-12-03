"""Curses adapter for the terminal app: the palette, drawing and the one
key decoder for every screen."""

import contextlib
import curses
import locale
import math
import os
import sys
import termios
import time

from pmtool import tui_frame, tui_keys
from pmtool.storage import MAX_BODY
from pmtool.tui_model import handle_key, refresh
from pmtool.tui_render import render


POLL_SECONDS = 1
PASTE_START, PASTE_END = "[200~", "\x1b[201~"
KEYS = {
    curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left",
    curses.KEY_RIGHT: "right", curses.KEY_HOME: "home", curses.KEY_END: "end",
    curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn", curses.KEY_IC: "insert",
    curses.KEY_DC: "delete", curses.KEY_BACKSPACE: "backspace",
    curses.KEY_ENTER: "enter", curses.KEY_BTAB: "shift+tab",
    curses.KEY_SLEFT: "shift+left", curses.KEY_SRIGHT: "shift+right",
    curses.KEY_RESIZE: "resize",
    **{getattr(curses, f"KEY_F{n}"): f"f{n}" for n in range(1, 13)},
}
_COLOURS = {"you": curses.COLOR_MAGENTA, "danger": curses.COLOR_RED,
            "warn": curses.COLOR_YELLOW, "focus": curses.COLOR_BLUE,
            "done": curses.COLOR_GREEN}
_ATTRIBUTES = {"bold": curses.A_BOLD, "dim": curses.A_DIM,
               "reverse": curses.A_REVERSE, "underline": curses.A_UNDERLINE}


def decode(key):
    """Name what curses read: an int key code or one character."""
    if isinstance(key, int):
        if key in KEYS:
            return KEYS[key]
        try:
            name = curses.keyname(key).decode("ascii", errors="replace")
        except (curses.error, ValueError):
            return f"key:{key}"
        return "key:" + name.lower().removeprefix("key_")
    return tui_keys.name(key)


def read_key(window):
    """Read one key, as a name, typed text or a tui_keys.Paste.

    Bracketed paste is on for every screen, so pasted text arrives whole
    and is never read as shortcuts.
    """
    key = window.get_wch()
    if key != "\x1b":
        return decode(key)
    lookahead = []
    window.timeout(35)
    for expected in PASTE_START:
        try:
            part = window.get_wch()
        except curses.error:
            break
        lookahead.append(part)
        if part != expected:
            break
    else:
        return _read_paste(window)
    for part in reversed(lookahead):
        if isinstance(part, int):
            curses.ungetch(part)
        else:
            curses.unget_wch(part)
    return "esc"


def _read_paste(window):
    text, tail = [], ""
    window.keypad(False)
    window.timeout(1000)
    try:
        while True:
            try:
                key = window.get_wch()
            except curses.error:
                return tui_keys.Paste("")  # incomplete paste
            if not isinstance(key, str):
                continue
            tail += key
            if tail == PASTE_END:
                return tui_keys.Paste("".join(text) if len(text) <= MAX_BODY else None)
            while not PASTE_END.startswith(tail):
                if len(text) <= MAX_BODY:
                    text.append(tail[0])
                tail = tail[1:]
    finally:
        window.keypad(True)


@contextlib.contextmanager
def bracketed_paste():
    sys.stdout.write("\x1b[?2004h")
    sys.stdout.flush()
    try:
        yield
    finally:
        sys.stdout.write("\x1b[?2004l")
        sys.stdout.flush()


class Palette:
    """Curses attributes for the frame's style words, over the
    terminal's own background."""

    def __init__(self, colour):
        self.pairs = {}
        self.cache = {}
        if not colour:
            return
        with contextlib.suppress(curses.error):
            curses.start_color()
            background = -1
            try:
                curses.use_default_colors()
            except curses.error:
                background = curses.COLOR_BLACK
            for n, (word, fg) in enumerate(_COLOURS.items(), 1):
                curses.init_pair(n, fg, background)
                self.pairs[word] = curses.color_pair(n)
            # Today's title and status bars, until the shell is framed.
            curses.init_pair(6, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_WHITE)
            self.pairs["heading"] = curses.color_pair(6) | curses.A_BOLD
            self.pairs["status"] = curses.color_pair(7)

    def attr(self, style):
        if style not in self.cache:
            value = 0
            for word in style.split():
                value |= self.pairs.get(word, 0) | _ATTRIBUTES.get(word, 0)
            self.cache[style] = value
        return self.cache[style]


def theme():
    """Colour and Unicode for this terminal (tui_frame.decide_theme)."""
    try:
        codeset = locale.nl_langinfo(locale.CODESET)
    except (AttributeError, ValueError):
        codeset = sys.stdout.encoding or ""
    return tui_frame.decide_theme(os.environ, curses.has_colors(), codeset)


def _draw(window, rows, palette):
    # Erase the virtual window only. Curses diffs it against the physical
    # screen, so unchanged cells are left alone.
    window.erase()
    for y, row in enumerate(rows):
        x = 0
        for run in row:
            # A run ending on the last column moves the cursor past it.
            with contextlib.suppress(curses.error):
                window.addstr(y, x, run.text, palette.attr(run.style))
            x += run.width
    window.noutrefresh()
    curses.doupdate()


def _loop(window, conn, state):
    look = theme()
    palette = Palette(look.colour)
    drawn, size = None, None
    next_poll = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_poll:
            state = refresh(conn, state)
            next_poll = time.monotonic() + POLL_SECONDS
        height, width = window.getmaxyx()
        if state is not drawn or (height, width) != size:
            _draw(window, render(state, width, height, look), palette)
            drawn, size = state, (height, width)

        window.timeout(max(1, math.ceil((next_poll - time.monotonic()) * 1000)))
        try:
            key = read_key(window)
        except curses.error:  # input timeout
            continue
        previous = state
        state, actions = handle_key(state, key, width, height)
        if state.screen != previous.screen:
            next_poll = 0
        elif state.screen == "a" and (actions or state.ask.opened != previous.ask.opened):
            next_poll = 0
        if "quit" in actions:
            return
        for action in actions:
            state = action(conn, state)


def _keys_reach_the_app():
    # Without IEXTEN the terminal driver keeps Ctrl+O (discard output on
    # BSD and macOS) and Ctrl+V (next character literally) for itself.
    # Ctrl+C still interrupts. endwin puts the saved modes back.
    with contextlib.suppress(termios.error, ValueError, OSError):
        fd = sys.stdin.fileno()
        modes = termios.tcgetattr(fd)
        modes[3] &= ~termios.IEXTEN
        termios.tcsetattr(fd, termios.TCSANOW, modes)


def run(conn, state):
    window = curses.initscr()
    try:
        curses.noecho()
        curses.cbreak()
        _keys_reach_the_app()
        window.keypad(True)
        with contextlib.suppress(curses.error):
            curses.curs_set(0)
        with bracketed_paste():
            _loop(window, conn, state)
    finally:
        with contextlib.suppress(curses.error):
            window.keypad(False)
        curses.endwin()
