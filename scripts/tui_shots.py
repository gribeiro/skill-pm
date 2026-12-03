#!/usr/bin/env python3
"""Pictures of pm tui in colour, for looking at (a dev tool, not a test).

Usage:
    scripts/tui_shots.py OUT_DIR [--depth true|256|8|none ...]
                         [--background dark|light ...] [--only NAME ...]
                         [--unknown] [--html-only]

Renders the screens of the seeded demo project (tests/tui_demo.py) with
the real render code, turns each frame (rows of styled runs) into an HTML
page on a monospace grid, with the exact colours the terminal would get
at each colour depth (pmtool/tui_palette.py), over a dark and over a light
terminal background, and screenshots each page with headless Chrome
(scripts/board_shots.py's client). The basic 8 colours are the terminal's
own: they are drawn with a sample terminal palette (Alacritty's default
on dark, Terminal.app's "Basic" on light), so they show roughly, not
exactly, what a given terminal shows.

Run it with a temp PM_HOME (it seeds its own temp store, never the real
one). Writes OUT_DIR/<screen>-<depth>-<background>.png (and .html).
"""

import argparse
import base64
from dataclasses import replace
import html
import os
from pathlib import Path
import sys
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pmtool import tui_frame, tui_palette  # noqa: E402

# A sample of the terminal's own colours for the basic depth: index 0-15,
# and the default foreground and background.
SAMPLE_TERMINALS = {
    # Alacritty's default (Tomorrow Night).
    "dark": {"fg": "#c5c8c6", "bg": "#1d1f21", "dim_mix": 0.66, "colours": (
        "#1d1f21", "#cc6666", "#b5bd68", "#f0c674", "#81a2be", "#b294bb", "#8abeb7", "#c5c8c6",
        "#666666", "#d54e53", "#b9ca4a", "#e7c547", "#7aa6da", "#c397d8", "#70c0b1", "#eaeaea")},
    # Terminal.app's "Basic" profile.
    "light": {"fg": "#000000", "bg": "#ffffff", "dim_mix": 0.66, "colours": (
        "#000000", "#990000", "#00a600", "#999900", "#0000b2", "#b200b2", "#00a6b2", "#bfbfbf",
        "#666666", "#e50000", "#00d900", "#e5e500", "#0000ff", "#e500e5", "#00e5e5", "#e5e5e5")},
}


def cell_colours(look, terminal):
    """(foreground, background, bold, underline) of a resolved look."""
    def colour(value, default):
        if value is None:
            return default
        if isinstance(value, str):
            return value
        if value < 16:
            return terminal["colours"][value]
        return tui_palette.xterm(value)

    fg = colour(look.fg, terminal["fg"])
    bg = terminal["bg"]
    if look.dim:
        fg = tui_palette.mix(fg, bg, terminal["dim_mix"])
    if look.reverse:
        fg, bg = bg, fg
    return fg, bg, look.bold, look.underline


# Box lines and blocks are drawn with CSS, not the font: fonts draw them with
# gaps or at other widths. Box: (up, down, left, right), 1 single, 2 double.
BOX = {"─": (0, 0, 1, 1), "│": (1, 1, 0, 0), "┌": (0, 1, 0, 1), "┐": (0, 1, 1, 0),
       "└": (1, 0, 0, 1), "┘": (1, 0, 1, 0), "├": (1, 1, 0, 1), "┤": (1, 1, 1, 0),
       "┬": (0, 1, 1, 1), "┴": (1, 0, 1, 1), "┼": (1, 1, 1, 1),
       "═": (0, 0, 2, 2), "║": (2, 2, 0, 0), "╔": (0, 2, 0, 2), "╗": (0, 2, 2, 0),
       "╚": (2, 0, 0, 2), "╝": (2, 0, 2, 0)}
BLOCKS = {"█": "linear-gradient(currentColor,currentColor) 0 0/100% 100% no-repeat",
          "▌": "linear-gradient(currentColor,currentColor) 0 0/50% 100% no-repeat",
          "▐": "linear-gradient(currentColor,currentColor) 100% 0/50% 100% no-repeat",
          "░": "color-mix(in srgb, currentColor 28%, transparent)"}


def glyph_css(ch):
    """(text, extra css) for a character: drawn lines for box glyphs."""
    if ch in BLOCKS:
        return "", "background:%s" % BLOCKS[ch]
    if ch not in BOX:
        return ch, ""
    up, down, left, right = BOX[ch]
    layers = []
    line = "linear-gradient(currentColor,currentColor)"

    def offsets(kind):
        return ("50%",) if kind == 1 else ("calc(50% - 2px)", "calc(50% + 2px)")

    for kind, horizontal, start in ((left, True, True), (right, True, False),
                                    (up, False, True), (down, False, False)):
        if not kind:
            continue
        for off in offsets(kind):
            if horizontal:
                width = "calc(50% + 2px)" if (up or down) else "51%"
                pos = "%s %s" % ("0" if start else "100%", off)
                layers.append("%s %s/%s 1.4px no-repeat" % (line, pos, width))
            else:
                height = "calc(50% + 2px)" if (left or right) else "51%"
                pos = "%s %s" % (off, "0" if start else "100%")
                layers.append("%s %s/1.4px %s no-repeat" % (line, pos, height))
    return "", "background:%s" % ",".join(layers)


def page(rows, depth, background, title, known=True):
    """The HTML of a frame; `known` false draws the colours chosen when
    the app could not learn the background."""
    terminal = SAMPLE_TERMINALS[background]
    palette = tui_palette.Palette(depth, background if known else "unknown")
    out = []
    for value in rows:
        cells = []
        for run in value:
            fg, bg, bold, underline = cell_colours(palette.look(run.style), terminal)
            css = "color:%s;background:%s%s%s" % (
                fg, bg, ";font-weight:700" if bold else "",
                ";text-decoration:underline" if underline else "")
            for ch, columns in tui_frame.cells(run.text) or [(c, 1) for c in run.text]:
                text, extra = glyph_css(ch)
                cells.append('<i style="%s;width:%dch"><b style="%s">%s</b></i>'
                             % (css, columns, extra, html.escape(text) or "&nbsp;"))
        out.append('<div class="r">%s</div>' % "".join(cells))
    return """<!doctype html><meta charset="utf-8"><title>%s</title>
<style>
html, body { margin: 0; background: %s; }
body { padding: 12px; font: 15px/1.0 Menlo, "SF Mono", monospace; }
.r { height: 19px; white-space: pre; }
.r i { display: inline-block; font-style: normal; height: 19px; line-height: 19px;
       text-align: center; overflow: visible; vertical-align: top; }
.r b { display: block; height: 19px; font-weight: inherit; }
</style>
%s
""" % (html.escape(title), terminal["bg"], "\n".join(out))


# The screens -----------------------------------------------------------------

def demo_states(conn):
    from pmtool.tui_model import State, handle_key, refresh
    from tests.tui_demo import board_with_draft

    def press(state, *keys, size=(80, 24)):
        for key in keys:
            state, actions = handle_key(state, key, *size)
            for action in actions:
                state = action(conn, state)
            state = refresh(conn, state)
        return state

    board = refresh(conn, State("demo", repo_hint=str(ROOT)))
    ask = refresh(conn, replace(board, screen="a"))
    roadmap = refresh(conn, replace(board, screen="r"))
    lane_cards = press(board, "right")
    shots = [
        ("board", board, (80, 24)),
        ("board-wide", board, (160, 45)),
        ("board-lane", lane_cards, (80, 24)),
        ("card", press(lane_cards, "enter"), (80, 24)),
        ("card-wide", press(lane_cards, "enter", size=(160, 45)), (160, 45)),
        ("menu", press(lane_cards, "S"), (80, 24)),
        ("comment", press(lane_cards, "c"), (80, 24)),
        ("answer-box", board_with_draft(board, editing=True), (80, 24)),
        ("confirm", press(board, "3", "enter"), (80, 24)),
        ("ask", ask, (80, 24)),
        ("ask-wide", ask, (160, 45)),
        ("ask-compose", press(ask, "n", *"Why is the favicon blurry?"), (80, 24)),
        ("roadmap", roadmap, (80, 24)),
        ("roadmap-wide", roadmap, (160, 45)),
        ("roadmap-goal", press(roadmap, "enter"), (80, 24)),
        ("roadmap-confirm", press(roadmap, "x"), (80, 24)),
        ("keys", press(board, "?"), (80, 24)),
        ("keys-wide", press(board, "?", size=(160, 45)), (160, 45)),
        ("narrow-60", board, (60, 20)),
        ("narrow-50", board, (50, 16)),
        ("narrow-39", board, (39, 10)),
    ]
    return shots


def seeded(tmp):
    from pmtool import db, roadmap_run
    from tests.tui_demo import seed_demo
    home = Path(tmp) / "home"
    pm_home = home / "pmhome"
    pm_home.mkdir(parents=True)
    fake = home / "fake-claude"
    fake.write_text("#!/bin/sh\nexit 91\n")
    fake.chmod(0o700)
    os.environ.update(HOME=str(home), PM_HOME=str(pm_home), PM_DB=str(pm_home / "pm.db"),
                      PM_CLAUDE_BIN=str(fake), PM_INSIGHTS_AUTO="0")
    mock.patch.object(roadmap_run, "_spawn").start()
    conn = db.connect(pm_home / "pm.db")
    seed_demo(conn)
    return conn


def shoot(pages, log=print):
    from scripts import board_shots as bs
    binary = bs.find_chrome()
    if not binary:
        raise SystemExit(bs.chrome_missing_message())
    with bs.Chrome(binary) as chrome:
        chrome.wait_port()
        ws = bs.WebSocket(chrome.page_ws_url())
        try:
            cdp = bs.CDP(ws)
            cdp.call("Page.enable")
            for path, (width, height) in pages:
                px_w = 24 + round(width * 9.03) + 4
                px_h = 24 + height * 19
                cdp.call("Emulation.setDeviceMetricsOverride", width=px_w, height=px_h,
                         deviceScaleFactor=2, mobile=False)
                cdp.navigate(path.resolve().as_uri())
                data = cdp.call("Page.captureScreenshot", format="png",
                                fromSurface=True)["data"]
                png = path.with_suffix(".png")
                png.write_bytes(base64.b64decode(data))
                log(png)
        finally:
            ws.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out")
    parser.add_argument("--depth", action="append", choices=tui_palette.DEPTHS)
    parser.add_argument("--background", action="append", choices=("dark", "light"))
    parser.add_argument("--only", action="append")
    parser.add_argument("--html-only", action="store_true")
    parser.add_argument("--unknown", action="store_true",
                        help="also the colours for a background the app could not learn")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    from pmtool.tui_render import render
    pages = []
    with tempfile.TemporaryDirectory() as tmp:
        conn = seeded(tmp)
        try:
            for name, state, (width, height) in demo_states(conn):
                if args.only and name not in args.only:
                    continue
                for depth in args.depth or ("true", "256", "8"):
                    theme = tui_frame.Theme(colour=depth != "none")
                    rows = render(state, width, height, theme)
                    for background in args.background or ("dark", "light"):
                        for known in (True, False) if args.unknown and depth != "8" else (True,):
                            tag = background if known else "unknown-on-" + background
                            path = out / f"{name}-{depth}-{tag}.html"
                            path.write_text(page(rows, depth, background, name, known),
                                            encoding="utf-8")
                            pages.append((path, (width, height)))
        finally:
            conn.close()
    if not args.html_only:
        shoot(pages)
    return 0


if __name__ == "__main__":
    sys.exit(main())
