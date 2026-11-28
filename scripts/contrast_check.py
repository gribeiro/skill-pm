#!/usr/bin/env python3
"""Check the board's colour contrast from the tokens in pmtool/static/app.css.

Usage:
    scripts/contrast_check.py [--css PATH] [--theme ID ...] [--all-rows]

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

Themes (docs/design/themes.md): every ``pmtool/static/themes/<id>.css`` is
checked too, in both modes, with its tokens over the default ones: the same
pairs, plus the theme contract (CONTRACT_PAIRS: the focus ring on every
surface it lands on, text on the status fills) and DISTINCT: colours that
tell statuses apart must differ by at least MIN_DELTA_E (CIEDE2000). A
failure names the theme, the mode, the tokens and the value::

    FAIL harbor     dark  --muted         on --lane          4.12:1 (min 4.5)  ...
    FAIL harbor     light --focus         vs --you           ΔE 9.8 (min 15)   ...

Without ``--css`` it prints every row of the default theme, and only the
failures of the other themes plus one summary line per theme
(``--all-rows`` prints them all); ``--theme ID`` checks just that theme
(``default`` is app.css) and prints all its rows.
"""

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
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

# The theme contract (docs/design/themes.md), on top of PAIRS and the
# stylesheets' pairs: checked for the default theme and every theme.
CONTRACT_PAIRS = [
    # The focus ring (2 px, offset 2 px, or inset in lists) on every surface
    # it lands on.
    ("focus", "lane-drop", UI, "focus ring on a lane while a card is dragged over it"),
    ("focus", "you-soft", UI, "focus ring on a needs-you row"),
    ("focus", "error-soft", UI, "focus ring on a notice or a failed row"),
    ("focus", "progress-soft", UI, "focus ring on an in-progress badge's row"),
    # Text on the status and accent fills.
    ("fg", "you-soft", TEXT, "text on a needs-you fill"),
    ("fg", "error-soft", TEXT, "text on an error fill"),
    ("fg", "progress-soft", TEXT, "text on an in-progress fill"),
    ("fg", "amber-soft", TEXT, "text on a rework fill"),
    ("muted", "accent-soft", TEXT, "meta on a selected row"),
]

# Colours that alone tell states apart (lane and sprint-bar statuses, chart
# marks, priority badges, squad states, sprint health) differ by at least MIN_DELTA_E
# (CIEDE2000). About 2 is a just-noticeable difference side by side; these
# are small marks (8 px swatches, 11 px badges, chart bars) read apart from
# each other, so the floor is well clear of that. The default theme's
# closest pair (in progress and review, blue and purple) is 19.6.
MIN_DELTA_E = 15.0
DISTINCT = [
    (("focus", "you", "blocked", "accent", "border"),
     "statuses: in progress, review, blocked, done, backlog"),
    (("p0", "p1", "p2"), "priorities P0, P1, P2"),
    (("live", "warn", "error"), "squad and live states: running, stopped, failed"),
    # The sprint health badge (css/330-sprint-updates.css): the text colour
    # of each state it can show. Its shape and word are the cue beyond colour.
    (("accent", "p1", "blocked"), "sprint health: on track, at risk, off track"),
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


# ------------------------------------------------------------ themes

def lab(hex_):
    """CIE L*a*b* (D65) of an sRGB hex colour."""
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb(hex_))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a, b):
    """CIEDE2000 colour difference of two hex colours."""
    import math
    L1, a1, b1 = lab(a)
    L2, a2, b2 = lab(b)
    cb = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    g = 0.5 * (1 - math.sqrt(cb ** 7 / (cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1, c2 = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1 = math.degrees(math.atan2(b1, a1p)) % 360 if c1 else 0.0
    h2 = math.degrees(math.atan2(b2, a2p)) % 360 if c2 else 0.0
    dl, dc = L2 - L1, c2 - c1
    dh = 0.0
    if c1 * c2:
        dh = h2 - h1
        dh -= 360 if dh > 180 else -360 if dh < -180 else 0
    dH = 2 * math.sqrt(c1 * c2) * math.sin(math.radians(dh / 2))
    lb, cbp = (L1 + L2) / 2, (c1 + c2) / 2
    if not c1 * c2:
        hb = h1 + h2
    elif abs(h1 - h2) <= 180:
        hb = (h1 + h2) / 2
    else:
        hb = (h1 + h2 + (360 if h1 + h2 < 360 else -360)) / 2
    t = (1 - 0.17 * math.cos(math.radians(hb - 30)) + 0.24 * math.cos(math.radians(2 * hb))
         + 0.32 * math.cos(math.radians(3 * hb + 6)) - 0.2 * math.cos(math.radians(4 * hb - 63)))
    rc = 2 * math.sqrt(cbp ** 7 / (cbp ** 7 + 25 ** 7))
    sl = 1 + 0.015 * (lb - 50) ** 2 / math.sqrt(20 + (lb - 50) ** 2)
    sc, sh = 1 + 0.045 * cbp, 1 + 0.015 * cbp * t
    rt = -math.sin(math.radians(60 * math.exp(-((hb - 275) / 25) ** 2))) * rc
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2
                     + rt * (dc / sc) * (dH / sh))


def theme_palettes(css_text, ids=None):
    """[(theme id, {"light": {...}, "dark": {...}})]: the default theme
    (``css_text``'s tokens), then each theme file's tokens over it."""
    from pmtool import themes as th
    base = themes(css_text)
    out = [(th.DEFAULT_ID, base)]
    for tid in th.theme_ids():
        cols = th.colours(th.tokens(th.read(tid), tid))
        out.append((tid, {m: dict(base[m], **cols[m]) for m in base}))
    return [r for r in out if ids is None or r[0] in ids]


def check_palette(theme_id, palette, pairs, partial=False):
    """[(theme, mode, fg, bg, value, minimum, ok, note, kind)]: contrast
    (kind "on") for ``pairs`` + CONTRACT_PAIRS, colour difference (kind
    "vs") for DISTINCT. ``partial`` (one stylesheet, ``--css``): the
    contract rows whose tokens it lacks are skipped."""
    import itertools
    out = []
    for mode, t in palette.items():
        contract = [p for p in CONTRACT_PAIRS if not partial or (p[0] in t and p[1] in t)]
        distinct = [(tuple(n for n in names if n in t) if partial else names, note)
                    for names, note in DISTINCT]
        for fg, bg, minimum, note in pairs + contract:
            if fg not in t or bg not in t:
                raise KeyError("%s %s: no --%s or --%s token" % (theme_id, mode, fg, bg))
            r = int(ratio(t[fg], t[bg]) * 100) / 100
            out.append((theme_id, mode, fg, bg, r, minimum, r >= minimum, note, "on"))
        for names, note in distinct:
            for a, b in itertools.combinations(names, 2):
                d = int(delta_e(t[a], t[b]) * 10) / 10
                out.append((theme_id, mode, a, b, d, MIN_DELTA_E, d >= MIN_DELTA_E, note, "vs"))
    return out


def fmt(row):
    theme, mode, fg, bg, v, minimum, ok, note, kind = row
    value = ("%5.2f:1 (min %.1f)" % (v, minimum) if kind == "on"
             else "ΔE %4.1f (min %g)" % (v, minimum))
    return "%-4s %-10s %-5s --%-13s %s --%-13s %-18s  %s" % (
        "ok" if ok else "FAIL", theme, mode, fg, kind, bg, value, note)


def check_themes(css_text, ids=None):
    """(rows, problems) for the default theme and every theme file (or
    just ``ids``): the rows of check_palette, and each theme file's
    contract problems (pmtool.themes.problems)."""
    from pmtool import themes as th
    pairs = PAIRS + css_pairs(css_text)
    rows, probs = [], []
    for tid, palette in theme_palettes(css_text, ids):
        if tid != th.DEFAULT_ID:
            probs += th.problems(tid)
        rows += check_palette(tid, palette, pairs)
    return rows, probs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--css", help="stylesheet to read (default: app.css and static/css/*.css); "
                                  "checks that one stylesheet's tokens, no theme files")
    ap.add_argument("--theme", action="append", metavar="ID",
                    help="check only this theme (repeatable; 'default' is app.css)")
    ap.add_argument("--all-rows", action="store_true", help="print every row of every theme")
    args = ap.parse_args(argv)
    if args.css:
        text = pathlib.Path(args.css).read_text(encoding="utf-8")
        rows = check_palette("default", themes(text), PAIRS + css_pairs(text), partial=True)
        probs = []
    else:
        from pmtool import themes as th
        known = [th.DEFAULT_ID] + th.theme_ids()
        for tid in args.theme or []:
            if tid not in known:
                ap.error("no theme %r (themes: %s)" % (tid, ", ".join(known)))
        rows, probs = check_themes(page_css(), args.theme)
    bad = sum(not r[6] for r in rows)
    shown = args.css or args.theme or args.all_rows
    per = {}
    for r in rows:
        per.setdefault(r[0], [0, 0])
        per[r[0]][0] += 1
        per[r[0]][1] += not r[6]
        if shown or r[0] == "default" or not r[6]:
            print(fmt(r))
    for p in probs:
        print("FAIL " + p)
    if len(per) > 1:
        for tid, (n, b) in per.items():
            print("theme %-10s %d checks, %d failed" % (tid, n, b))
    print("%d pairs, %d under the threshold (%d themes)" % (len(rows), bad, len(per)))
    if probs:
        print("%d theme file problems" % len(probs))
    return 1 if bad or probs else 0


if __name__ == "__main__":
    sys.exit(main())
