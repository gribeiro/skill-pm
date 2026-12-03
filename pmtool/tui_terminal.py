"""Curses adapter for the terminal app."""

import contextlib
import curses
import math
import os
import time

from pmtool import tui_ask
from pmtool.tui_model import handle_key, refresh
from pmtool.tui_render import render


POLL_SECONDS = 1
KEY_NAMES = {curses.KEY_DOWN: "down", curses.KEY_UP: "up",
             curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
             curses.KEY_BACKSPACE: "backspace", curses.KEY_ENTER: "\n"}


def _palette():
    if "NO_COLOR" not in os.environ and curses.has_colors():
        with contextlib.suppress(curses.error):
            curses.start_color()
            curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_WHITE)
            return {"heading": curses.color_pair(1) | curses.A_BOLD,
                    "status": curses.color_pair(2)}
    return {}


def _draw(window, rows, palette):
    # Erase the virtual window only. Curses diffs it against the physical
    # screen, so unchanged cells are left alone.
    window.erase()
    for y, row in enumerate(rows):
        if row:
            window.addstr(y, 0, "".join(cell.text for cell in row),
                          palette.get(row[0].style, 0))
    window.noutrefresh()
    curses.doupdate()


def _loop(window, conn, state, paste):
    if state.screen == "a":
        paste.enter_context(tui_ask.bracketed_paste())
    palette = _palette()
    drawn, size = None, None
    next_poll = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_poll:
            state = tui_ask.refresh(conn, refresh(conn, state), state.repo_hint)
            next_poll = time.monotonic() + POLL_SECONDS
        height, width = window.getmaxyx()
        if state is not drawn or (height, width) != size:
            _draw(window, render(state, width, height, bool(palette)), palette)
            drawn, size = state, (height, width)

        window.timeout(max(1, math.ceil((next_poll - time.monotonic()) * 1000)))
        try:
            key = tui_ask.read_key(window) if state.screen == "a" else window.get_wch()
        except curses.error:  # input timeout
            continue
        previous = state
        named_key = (tui_ask.screen_key(key) if state.screen == "a"
                     else KEY_NAMES.get(key, key))
        state, actions = handle_key(state, named_key, width, height, raw=key)
        if state.screen != previous.screen:
            paste.close()
            if state.screen == "a":
                paste.enter_context(tui_ask.bracketed_paste())
            next_poll = 0
        elif state.screen == "a" and (actions or state.ask.opened != previous.ask.opened):
            next_poll = 0
        if "quit" in actions:
            return
        for action in actions:
            state = action(conn, state)


def run(conn, state):
    window = curses.initscr()
    try:
        curses.noecho()
        curses.cbreak()
        window.keypad(True)
        with contextlib.suppress(curses.error):
            curses.curs_set(0)
        with contextlib.ExitStack() as paste:
            _loop(window, conn, state, paste)
    finally:
        with contextlib.suppress(curses.error):
            window.keypad(False)
        curses.endwin()
