"""Curses adapter for the terminal app: the palette, drawing and the one
key decoder for every screen."""

import contextlib
import curses
import locale
import math
import os
import re
import select
import sqlite3
import sys
import termios
import time

from pmtool import tui_frame, tui_keys, tui_palette
from pmtool.storage import MAX_BODY
from pmtool.tui_model import handle_key, refresh
from pmtool.tui_render import render


POLL_SECONDS = 1
POLL_BUSY_MS = 100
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
    terminal's own background, in the colours of `tui_palette` at the
    theme's depth.

    Any curses call that fails leaves that colour out (the word draws
    with its attributes only), never an error. At true colour the
    palette redefines exactly the xterm colours the 256-colour depth
    would use, so a terminal that says it can change colours and does
    not still shows the nearest colour; `restore` puts the terminal's
    own colours back."""

    def __init__(self, theme, background=None):
        theme = tui_frame.as_theme(theme)
        depth = theme.depth if theme.colour else "none"
        background = background or theme.background
        self.looks = tui_palette.Palette(depth, background)
        self.pairs = {}  # foreground -> curses colour pair attribute
        # "#rrggbb" -> the colour number that shows it (true colour)
        self.number = {hue: slot for slot, hue in getattr(self.looks, "slots", {}).values()}
        self.changed = []
        self.cache = {}
        self.background = -1
        self.ok = False
        if depth == "none":
            return
        try:
            curses.start_color()
        except curses.error:
            self.looks = tui_palette.Palette("none")  # attributes only, dim faint
            self.number = {}
            return
        self.ok = True
        try:
            curses.use_default_colors()
        except curses.error:
            self.background = curses.COLOR_BLACK
        for slot, hue in dict(getattr(self.looks, "slots", {}).values()).items():
            try:
                curses.init_color(slot, *(round(c * 1000) for c in tui_palette.rgb(hue)))
            except (curses.error, ValueError, OverflowError):
                continue  # the slot keeps its own, nearest colour
            self.changed.append(slot)

    def _pair(self, fg):
        if fg is None or not self.ok:
            return 0
        if fg not in self.pairs:
            self.pairs[fg] = 0
            # True colour: the slot redefined to it, which shows the nearest
            # 256 colour if the redefinition failed or was ignored.
            colour = self.number.get(fg, fg)
            number = sum(1 for p in self.pairs.values() if p) + 1
            try:
                if number < curses.COLOR_PAIRS and colour < curses.COLORS:
                    curses.init_pair(number, colour, self.background)
                    self.pairs[fg] = curses.color_pair(number)
            except (curses.error, ValueError, OverflowError, TypeError):
                self.pairs[fg] = 0
        return self.pairs[fg]

    def attr(self, style):
        if style not in self.cache:
            look = self.looks.look(style)
            value = self._pair(look.fg)
            for word in ("bold", "dim", "reverse", "underline"):
                if getattr(look, word):
                    value |= _ATTRIBUTES[word]
            self.cache[style] = value
        return self.cache[style]

    def restore(self, out=None):
        """Put back the colours this palette redefined: the terminal's
        `oc` (original colours), else xterm's reset of each one (OSC
        104). Call it after curses.endwin."""
        if not self.changed:
            return
        out = out or sys.stdout
        reset = None
        with contextlib.suppress(curses.error, AttributeError):
            reset = curses.tigetstr("oc")
        text = reset.decode("ascii", "replace") if reset else "".join(
            f"\x1b]104;{slot}\x07" for slot in self.changed)
        with contextlib.suppress(OSError, ValueError):
            out.write(text)
            out.flush()
        self.changed = []


_REPLY = re.compile(rb"\x1b\]11;rgba?:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})")
_DA1 = re.compile(rb"\x1b\[\?[0-9;]*c")


def parse_background(reply):
    """"#rrggbb" from a terminal's answer to OSC 11, or None."""
    found = _REPLY.search(reply or b"")
    if not found:
        return None
    return "#" + "".join("%02x" % round(int(part, 16) * 255 / (16 ** len(part) - 1))
                         for part in found.groups())


def query_background(fin, fout, timeout=0.2):
    """Ask the terminal for its background colour (OSC 11), before curses
    starts: "#rrggbb", or None when it does not say.

    The question is followed by a device attributes request (DA1), which
    every terminal answers, so a terminal that ignores OSC 11 costs no
    wait: reading stops at the DA1 answer, or after `timeout`.
    """
    try:
        if not (os.isatty(fin) and os.isatty(fout)):
            return None
        modes = termios.tcgetattr(fin)
    except (termios.error, OSError, ValueError):
        return None
    raw = [*modes[:6], list(modes[6])]
    raw[3] &= ~(termios.ICANON | termios.ECHO)
    raw[6][termios.VMIN], raw[6][termios.VTIME] = 0, 0
    got = b""
    try:
        termios.tcsetattr(fin, termios.TCSANOW, raw)
        os.write(fout, b"\x1b]11;?\x1b\\\x1b[c")
        end = time.monotonic() + timeout
        while not _DA1.search(got):
            left = end - time.monotonic()
            if left <= 0 or not select.select([fin], [], [], left)[0]:
                break
            chunk = os.read(fin, 1024)
            if not chunk:
                break
            got += chunk
    except (termios.error, OSError, ValueError):
        pass
    finally:
        with contextlib.suppress(termios.error, OSError, ValueError):
            termios.tcsetattr(fin, termios.TCSANOW, modes)
    return parse_background(got)


def terminal_background(environ=None):
    """The background for `tui_frame.decide_background`: the environment
    first; the terminal is asked only when that does not say and it has
    256 colours or more (at 8 colours the terminal's own colours are
    used, which suit its background)."""
    environ = os.environ if environ is None else environ
    decided = tui_frame.decide_background(environ)
    if decided != "unknown" or "NO_COLOR" in environ:
        return decided
    try:
        curses.setupterm()
        if curses.tigetnum("colors") < 256:
            return decided
        fin, fout = sys.stdin.fileno(), sys.stdout.fileno()
    except (curses.error, OSError, ValueError, AttributeError):
        return decided
    return tui_frame.decide_background(environ, query_background(fin, fout))


def theme(background="unknown"):
    """Colour and Unicode for this terminal (tui_frame.decide_theme)."""
    try:
        codeset = locale.nl_langinfo(locale.CODESET)
    except (AttributeError, ValueError):
        codeset = sys.stdout.encoding or ""
    has = curses.has_colors()
    try:  # curses.COLORS is only set once colour has started
        colors, change = curses.tigetnum("colors"), curses.can_change_color()
    except (AttributeError, curses.error):
        colors, change = 8, False
    return tui_frame.decide_theme(os.environ, has, codeset, colors, change, background)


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


def _poll(conn, state):
    """Keep the last frame during contention and try again on the next poll."""
    timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute(f"PRAGMA busy_timeout = {POLL_BUSY_MS}")
    try:
        return refresh(conn, state)
    except sqlite3.OperationalError as exc:
        code = getattr(exc, "sqlite_errorcode", None)
        if code is not None:
            busy = (code & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
        else:  # Python 3.10 does not expose SQLite result codes.
            busy = str(exc) in ("database is locked", "database table is locked")
        if not busy:
            raise
        return state
    finally:
        conn.execute(f"PRAGMA busy_timeout = {timeout}")


def _loop(window, conn, state, look, palette):
    drawn, size = None, None
    next_poll = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_poll:
            state = _poll(conn, state)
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
    background = terminal_background()
    window = curses.initscr()
    palette = None
    try:
        curses.noecho()
        curses.cbreak()
        _keys_reach_the_app()
        window.keypad(True)
        with contextlib.suppress(curses.error):
            curses.curs_set(0)
        with contextlib.suppress(curses.error):
            curses.flushinp()  # an answer to the background question that came late
        look = theme(background)
        palette = Palette(look)
        with bracketed_paste():
            _loop(window, conn, state, look, palette)
    finally:
        with contextlib.suppress(curses.error):
            window.keypad(False)
        curses.endwin()
        if palette is not None:
            palette.restore()
