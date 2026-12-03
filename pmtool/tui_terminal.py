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


def _loop(window, conn, state, hint):
    palette = _palette()
    drawn, size = None, None
    next_poll = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_poll:
            state = tui_ask.refresh(conn, refresh(conn, state), hint)
            next_poll = time.monotonic() + POLL_SECONDS
        height, width = window.getmaxyx()
        if state is not drawn or (height, width) != size:
            _draw(window, render(state, width, height, bool(palette)), palette)
            drawn, size = state, (height, width)

        window.timeout(max(1, math.ceil((next_poll - time.monotonic()) * 1000)))
        try:
            key = tui_ask.read_key(window)
        except curses.error:  # input timeout
            continue
        if state.screen == "a":
            key = tui_ask.screen_key(key)
        previous = state
        state, actions = handle_key(state, key, (width, height))
        if "quit" in actions:
            return
        state = tui_ask.apply_actions(conn, state, actions, hint)
        if state.screen == "a" and (actions or previous.screen != "a"
                                    or previous.ask.opened != state.ask.opened):
            next_poll = time.monotonic()


def run(conn, state, hint=None):
    window = curses.initscr()
    try:
        curses.noecho()
        curses.cbreak()
        window.keypad(True)
        with contextlib.suppress(curses.error):
            curses.curs_set(0)
        with tui_ask.bracketed_paste():
            _loop(window, conn, state, hint)
    finally:
        with contextlib.suppress(curses.error):
            window.keypad(False)
        curses.endwin()
