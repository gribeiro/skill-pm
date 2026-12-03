"""The terminal app's colours, from the web board's palette (no curses).

Each colour style word of `tui_frame` gets the hue of one board token
(`WORDS`), read from the `light-dark()` pairs in `pmtool/static/app.css`
`:root`, so the hues are typed in one place, the board's. The terminal's
background is never painted, so the hues depend on the background:

- `light`: the board's light-mode value of each token;
- `dark`: its dark-mode value;
- `unknown` (the app could not learn the background): a mix of the two,
  chosen to read on both a light and a dark terminal (about 3.5:1 on
  each, where the light and dark values pass 4.5:1 on theirs).

At a colour depth (`DEPTHS`): `true` is the exact hue, `256` the nearest
xterm colour (16-255, never 0-15, which each terminal themes its own
way) that still meets the contrast floor, `8` the terminal's own basic
colour as before (`BASIC`), `none` no colour at all: the attributes
`bold`, `dim`, `reverse` and `underline` stay.

`Palette(depth, background).look(style)` says how a style draws: its
foreground (None for the terminal's own, a palette index, or "#rrggbb"
at true colour) and its attributes. tui_terminal turns a look into
curses calls; scripts/tui_shots.py into pictures.
"""

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import re


DEPTHS = ("true", "256", "8", "none")
BACKGROUNDS = ("dark", "light", "unknown")

# Style word -> the board token whose hue it takes (docs/design/direction.md
# section 3; docs/spikes/tui-design-mockups.md section 2 for the meanings).
WORDS = {
    "shade": "border",     # what lies under a sheet (256 colours and more)
    "selected": "accent",  # the selected row's bar (256 colours and more)
    "you": "you",          # needs you, review
    "danger": "blocked",   # blocked, P0, failed
    "warn": "p1",          # P1, escalation, reconnecting
    "focus": "focus",      # in progress
    "done": "accent",      # done, the progress bar
    "live": "live",        # a run open, live, running
    "accent": "accent",    # the tab and lane you are on, keys, focused borders
    "muted": "muted",      # `dim`: secondary text, P2, ages, meta
    "line": "border",      # borders and rules that frame without shouting
}
# The terminal's own 8 colours (curses.COLOR_*), as the app drew before.
# None: no basic colour (the word draws with its attributes only).
BLACK, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, WHITE = range(8)
BASIC = {"shade": None, "selected": None, "you": MAGENTA, "danger": RED, "warn": YELLOW,
         "focus": BLUE, "done": GREEN, "live": GREEN, "accent": None, "muted": None,
         "line": None}
# The contrast each colour keeps on a terminal background: the light and
# dark sets on theirs, the unknown set on both. `line` frames, so it needs
# the 3:1 of a component boundary; text needs 4.5:1.
LIGHT_BACKGROUNDS = ("#ffffff", "#f8f8f8", "#eeeeee")
DARK_BACKGROUNDS = ("#000000", "#1a1a1a", "#282828")
FLOORS = {"light": 4.5, "dark": 4.5, "unknown": 3.0}
LINE_FLOOR = 3.0

APP_CSS = Path(__file__).resolve().parent / "static" / "app.css"
_ROOT = re.compile(r":root\s*\{([^}]*)\}")
_HEX = r"#[0-9a-fA-F]{6}\b"
_TOKEN = re.compile(r"--([\w-]+)\s*:\s*(?:(%s)|light-dark\(\s*(%s)\s*,\s*(%s)\s*\))\s*;"
                    % (_HEX, _HEX, _HEX))


# Colour maths: WCAG 2.x contrast and CIEDE2000, as scripts/contrast_check.py
# computes them
# (tests/test_tui_palette.py holds the two to the same numbers).

def rgb(hex_):
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def luminance(hex_):
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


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


def distance(a, b):
    """How far apart two colours look (CIEDE2000)."""
    return delta_e(a, b)


def mix(a, b, share):
    """`share` of `a` and the rest of `b`, as "#rrggbb"."""
    return "#%02x%02x%02x" % tuple(round(255 * (share * x + (1 - share) * y))
                                   for x, y in zip(rgb(a), rgb(b)))


def xterm(index):
    """The standard colour of xterm palette index 16-255."""
    if index >= 232:
        v = 8 + 10 * (index - 232)
        return "#%02x%02x%02x" % (v, v, v)
    index -= 16
    steps = (0, 95, 135, 175, 215, 255)
    return "#%02x%02x%02x" % (steps[index // 36], steps[index // 6 % 6], steps[index % 6])


def backgrounds(background):
    """The terminal backgrounds a colour of this set must read on."""
    return {"light": LIGHT_BACKGROUNDS, "dark": DARK_BACKGROUNDS}.get(
        background, LIGHT_BACKGROUNDS + DARK_BACKGROUNDS)


def floor(word, background):
    return LINE_FLOOR if word in ("line", "shade") else FLOORS[background]


def worst(colour, background):
    """The lowest contrast of `colour` on the backgrounds of a set."""
    return min(ratio(colour, bg) for bg in backgrounds(background))


# The palette ------------------------------------------------------------------

@lru_cache(maxsize=4)
def tokens(path=APP_CSS):
    """{"light": {token: hex}, "dark": {...}} from app.css's :root blocks."""
    css = re.sub(r"/\*.*?\*/", "", Path(path).read_text(encoding="utf-8"), flags=re.S)
    light, dark = {}, {}
    for name, both, lt, dk in _TOKEN.findall("\n".join(_ROOT.findall(css))):
        light[name] = (both or lt).lower()
        dark[name] = (both or dk).lower()
    return {"light": light, "dark": dark}


@lru_cache(maxsize=8)
def hues(background, path=APP_CSS):
    """{word: "#rrggbb"} for a background: "light", "dark" or "unknown"."""
    found = tokens(path)
    out = {}
    for word, token in WORDS.items():
        light, dark = found["light"][token], found["dark"][token]
        if background in ("light", "dark"):
            out[word] = light if background == "light" else dark
            continue
        # Unknown: the mix of the two that reads best on both.
        out[word] = max((mix(light, dark, i / 100) for i in range(101)),
                        key=lambda c: worst(c, "unknown"))
    return out


@lru_cache(maxsize=8)
def nearest(background, path=APP_CSS):
    """{word: xterm index} at 256 colours: the nearest index meeting the
    contrast floor, a different one for each word (a true colour terminal
    redefines exactly these, so one that ignores the change still shows
    the nearest colour)."""
    taken, out, by_hue = set(), {}, {}
    for word, hue in hues(background, path).items():
        if hue in by_hue:  # words of one hue share its colour
            out[word] = by_hue[hue]
            continue
        candidates = [i for i in range(16, 256) if i not in taken]
        good = [i for i in candidates if worst(xterm(i), background) >= floor(word, background)]
        index = min(good or candidates, key=lambda i: distance(xterm(i), hue))
        taken.add(index)
        out[word] = by_hue[hue] = index
    return out


@dataclass(frozen=True)
class Look:
    """How one style draws. `fg`: None (the terminal's own), a palette
    index, or "#rrggbb" at true colour."""

    fg: object = None
    bold: bool = False
    dim: bool = False
    reverse: bool = False
    underline: bool = False


COLOUR_ORDER = ("shade", "selected", "you", "danger", "warn", "focus", "done", "live", "accent", "line", "muted")


class Palette:
    """The colours of one depth on one background, and each style's look."""

    def __init__(self, depth="8", background="unknown", path=APP_CSS):
        self.depth = depth if depth in DEPTHS else "8"
        self.background = background if background in BACKGROUNDS else "unknown"
        self.colours = {}
        if self.depth == "8":
            self.colours = {w: c for w, c in BASIC.items() if c is not None}
        elif self.depth in ("256", "true"):
            index = nearest(self.background, path)
            if self.depth == "256":
                self.colours = dict(index)
            else:
                self.colours = hues(self.background, path)
                self.slots = {w: (index[w], h) for w, h in self.colours.items()}
        self._looks = {}

    def look(self, style):
        found = self._looks.get(style)
        if found is None:
            words = set(style.split())
            colour = next((w for w in COLOUR_ORDER if w in words and w in self.colours), None)
            # `line` and `shade` are already quiet; a selected bar is one even bar.
            dim = "dim" in words and colour not in ("line", "shade", "selected")
            if colour is None and dim and "muted" in self.colours:
                # Secondary text is the board's muted colour where the
                # terminal can show it, not the terminal's own faint text.
                colour, dim = "muted", False
            found = Look(self.colours.get(colour), "bold" in words, dim,
                         "reverse" in words, "underline" in words)
            self._looks[style] = found
        return found
