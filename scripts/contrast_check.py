#!/usr/bin/env python3
"""Check the board's colour contrast from the tokens in pmtool/static/app.css.

Usage:
    scripts/contrast_check.py [--css PATH]

Reads the light tokens (the first ``:root`` block) and the dark ones (the
``:root`` block inside ``@media (prefers-color-scheme: dark)``), computes the
WCAG 2.x contrast ratio of each foreground/background pair the page uses,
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
    ("p1", "card", TEXT, "P1 badge, rework chip"),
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
]

ROOT_RE = re.compile(r":root\s*\{([^}]*)\}")
DARK_RE = re.compile(r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{([^}]*)\}")
TOKEN_RE = re.compile(r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,8})\b")


def tokens(block):
    return {k: v.lower() for k, v in TOKEN_RE.findall(block)}


def themes(css):
    """{"light": {...}, "dark": {...}}: dark inherits the light tokens it
    doesn't override, as in the browser."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    light = ROOT_RE.search(css)
    dark = DARK_RE.search(css)
    if not light or not dark:
        raise ValueError("app.css: no light or dark :root block")
    lt = tokens(light.group(1))
    dk = dict(lt)
    dk.update(tokens(dark.group(1)))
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
        for fg, bg, minimum, note in PAIRS:
            if fg not in t or bg not in t:
                raise KeyError("%s theme: no --%s or --%s token" % (theme, fg, bg))
            r = ratio(t[fg], t[bg])
            # Round down, so 4.49 never prints as a passing 4.5.
            r = int(r * 100) / 100
            out.append((theme, fg, bg, r, minimum, r >= minimum, note))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--css", default=str(CSS), help="stylesheet to read (default: app.css)")
    args = ap.parse_args(argv)
    rows = check(pathlib.Path(args.css).read_text(encoding="utf-8"))
    bad = 0
    for theme, fg, bg, r, minimum, ok, note in rows:
        bad += not ok
        print("%-4s %-5s --%-11s on --%-11s %5.2f:1 (min %.1f)  %s" % (
            "ok" if ok else "FAIL", theme, fg, bg, r, minimum, note))
    print("%d pairs, %d under the threshold" % (len(rows), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
