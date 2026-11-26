#!/usr/bin/env python3
"""Check the board's colour contrast from the tokens in pmtool/static/app.css.

Usage:
    scripts/contrast_check.py [--css PATH]

By default it reads app.css and then every ``pmtool/static/css/*.css`` file
(the page's stylesheets, in their order). A feature adds its own pairs
next to its rules, as comments in its stylesheet, instead of editing PAIRS:

    /* contrast: you on you-soft text: label chip tone 1 */
    /* contrast: border on card ui: widget outline */

(``text`` needs 4.5:1, ``ui`` 3:1), and may add colour tokens in a
``:root { ... }`` block of its own stylesheet.

Reads the tokens from the ``:root`` blocks, where each colour token is
either one hex value (both themes) or a ``light-dark(#light, #dark)`` pair
(the only copy of the dark palette: ``data-theme`` on ``<html>`` and the OS
only switch ``color-scheme``), computes the WCAG 2.x contrast ratio of each foreground/background pair the page uses,
prints a table and exits 1 if any pair is under its threshold: 4.5:1 for
text, 3:1 for non-text boundaries (card, input, chip and badge borders, focus
rings). Standard library only; tests/test_contrast.py runs it.
"""

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = ROOT / "pmtool" / "static" / "app.css"
CSS_DIR = ROOT / "pmtool" / "static" / "css"
PAIR_RE = re.compile(r"/\*\s*contrast:\s*([\w-]+)\s+on\s+([\w-]+)\s+(text|ui)\s*:\s*(.*?)\s*\*/")

TEXT, UI = 4.5, 3.0

# (foreground token, background token, minimum, where it is used)
PAIRS = [
    # Text
    ("fg", "bg", TEXT, "body text on the page"),
    ("fg", "card", TEXT, "card and sheet text"),
    ("fg", "lane", TEXT, "text on a lane / kbd / hover rows"),
    ("fg", "accent-soft", TEXT, "Move menu item, focused or hovered"),
    ("muted", "bg", TEXT, "header labels, live status, lane-bar counts"),
    ("muted", "card", TEXT, "card meta, sheet labels, Move button"),
    ("muted", "lane", TEXT, "lane names and counts, 'Nothing here'"),
    ("accent", "bg", TEXT, "links"),
    ("accent", "card", TEXT, "links in the sheet, done chips"),
    ("accent", "lane", TEXT, "'Show N more' in the Done lane"),
    ("accent", "accent-soft", TEXT, "project chip, current view, running chip"),
    ("accent-fg", "accent", TEXT, "pressed chip, current lane tab"),
    ("p0", "card", TEXT, "P0 badge"),
    ("p1", "card", TEXT, "P1 badge, rework chip, escalation badge and stats"),
    ("p2", "card", TEXT, "P2 badge"),
    ("blocked", "card", TEXT, "blocked 'waits on', blocked stats"),
    ("blocked", "lane", TEXT, "Blocked lane name"),
    ("blocked", "bg", TEXT, "Blocked lane tab (phone)"),
    ("blocked", "error-soft", TEXT, "Blocked badge"),
    ("you", "card", TEXT, "owner 'you', needs-you strip title, squad tag"),
    ("you", "you-soft", TEXT, "needs-you badge and counts"),
    ("card", "you", TEXT, "pressed 'Needs you' toggle"),
    ("error", "error-soft", TEXT, "notice, errors, failed chips"),
    ("error", "card", TEXT, "alert events in the sheet"),
    ("warn", "bg", TEXT, "'reconnecting' status"),
    ("warn", "card", TEXT, "stopped squad status"),
    ("live", "card", TEXT, "running squad status"),
    # Non-text: component boundaries and indicators
    ("border", "card", UI, "card border, badge and chip borders on a card"),
    ("border", "lane", UI, "card border against its lane"),
    ("border", "bg", UI, "input, select, chip and button borders in the header"),
    ("focus", "bg", UI, "focus ring on the page"),
    ("focus", "card", UI, "focus ring inside a card or the sheet"),
    ("focus", "lane", UI, "focus ring on a lane's controls"),
    ("accent", "bg", UI, "pressed chip fill against the header"),
    ("live", "bg", UI, "live dot"),
    # Label chips (labels.js, app.css): the tones a label name hashes to
    ("accent", "accent-soft", TEXT, "label chip tone 0"),
    ("you", "you-soft", TEXT, "label chip tone 1"),
    ("fg", "lane", TEXT, "label chip tone 2"),
    ("p1", "card", TEXT, "label chip tone 3"),
    ("border", "card", UI, "label chip tone 3 border"),
    # Burn-up graph lines on the sprint strip (burnup.js)
    ("muted", "card", UI, "burn-up scope line"),
    ("focus", "card", UI, "burn-up started line (dashed)"),
    ("accent", "card", UI, "burn-up completed line"),
    ("accent", "accent-soft", UI, "burn-up completed line on its area"),
    ("border", "card", UI, "burn-up ideal line (dotted)"),
]

ROOT_RE = re.compile(r":root\s*\{([^}]*)\}")
# A second, hand-kept dark palette (the old structure) would drift.
DARK_RE = re.compile(r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\b[^{]*\{([^}]*)\}")
HEX = r"#[0-9a-fA-F]{3,8}\b"
TOKEN_RE = re.compile(r"--([\w-]+)\s*:\s*(?:(%s)|light-dark\(\s*(%s)\s*,\s*(%s)\s*\))\s*;"
                      % (HEX, HEX, HEX))


def css_pairs(css):
    """(fg, bg, minimum, note) for each ``/* contrast: ... */`` comment."""
    return [(fg, bg, TEXT if kind == "text" else UI, note)
            for fg, bg, kind, note in PAIR_RE.findall(css)]


def page_css():
    """app.css, then every static/css/*.css file in file-name order."""
    files = [CSS] + sorted(CSS_DIR.glob("*.css"))
    return "".join(f.read_text(encoding="utf-8") for f in files)


def themes(css):
    """{"light": {...}, "dark": {...}} from the :root blocks: a plain
    hex token is the same in both, light-dark(a, b) gives a to light and b
    to dark, as the browser resolves it."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    roots = ROOT_RE.findall(css)
    if not roots:
        raise ValueError("app.css: no :root block")
    if DARK_RE.search(css):
        raise ValueError("app.css: dark tokens in a prefers-color-scheme block; "
                         "give each token a light-dark() pair in :root instead")
    lt, dk = {}, {}
    for name, both, light, dark in TOKEN_RE.findall("\n".join(roots)):
        lt[name] = (both or light).lower()
        dk[name] = (both or dark).lower()
    return {"light": lt, "dark": dk}


def rgb(hex_):
    h = hex_.lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def luminance(hex_):
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def check(css_text):
    """[(theme, fg, bg, ratio, minimum, ok, note)] for every pair."""
    out = []
    for theme, t in themes(css_text).items():
        for fg, bg, minimum, note in PAIRS + css_pairs(css_text):
            if fg not in t or bg not in t:
                raise KeyError("%s theme: no --%s or --%s token" % (theme, fg, bg))
            r = ratio(t[fg], t[bg])
            # Round down, so 4.49 never prints as a passing 4.5.
            r = int(r * 100) / 100
            out.append((theme, fg, bg, r, minimum, r >= minimum, note))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--css", help="stylesheet to read (default: app.css and static/css/*.css)")
    args = ap.parse_args(argv)
    text = (pathlib.Path(args.css).read_text(encoding="utf-8") if args.css
            else page_css())
    rows = check(text)
    bad = 0
    for theme, fg, bg, r, minimum, ok, note in rows:
        bad += not ok
        print("%-4s %-5s --%-11s on --%-11s %5.2f:1 (min %.1f)  %s" % (
            "ok" if ok else "FAIL", theme, fg, bg, r, minimum, note))
    print("%d pairs, %d under the threshold" % (len(rows), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
