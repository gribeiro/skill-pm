"""The terminal app's frame pieces, drawn as plain data (no curses).

How a screen plugs in
=====================

Each screen lives in its own module (`tui_board`, `tui_ask`,
`tui_roadmap`) and ends with one `SCREEN = tui_frame.Screen(...)`.
`tui_model.SCREENS` lists those three objects; nothing else in the shell
names a screen, so a screen's worker edits only its own module and tests.
The shell (`tui_render`) draws design B around every screen: the tab bar
on the top row, the key bar on the bottom row, and the screen's body in
between at the full width (`height` is the window's height minus 2).

- `render(state, width, height, theme) -> rows`: the screen's body.
  Return None when the screen has not loaded yet (the shell then shows
  "Loading…").
- `handle_key(state, key, width, height) -> (state, actions) | None`: one
  signature for every screen. `key` is a key name, one typed character
  or a `tui_keys.Paste` (see `tui_keys`); return None to let the shell
  have it (`q` quits, `?` opens the keys, `b` `a` `r` switch screens,
  and the keys screens share, below). While a text box or a prompt owns
  every key, return a result for every key and make `modal(state)` true.
- `refresh(conn, state) -> state`: the poll, once a second and after
  each action, on every screen (so every tab's badge stays current).
  `after_snapshot=True` runs it after the shared snapshot.
- `key_bar(state, width) -> [(key, label[, priority])]`: the bottom row.
  The shell adds ("?", "Keys") unless the screen lists "?" itself or
  `modal(state)` is true; see `key_bar` below for how entries drop when
  the window is narrow.
- `badge(state) -> int`: what waits on you there, shown on its tab.
- `help`: the screen's section of the keys page, ((keys, words), ...).
  The key bar and the keys page come from one key table per screen
  (`Key`, `key_table`, `help_rows`), and tests/test_tui_help.py proves
  every key either one shows is handled and every key handled is listed.
- `shared`: keys this screen offers on every screen, ((keys, words, fn),
  ...): when the screen on show leaves such a key to the shell, the shell
  calls `fn(state) -> state` (Ask the PM's `n`). They are listed under
  "Everywhere" on the keys page.
- `render_sheet(state, width, height, theme) -> rows`: the sheet that
  covers the screen while `state.sheet` is a `Sheet` whose `screen` is
  this screen's key. The shell dims the body below it and places it with
  `sheet_geometry`; keys still go to `handle_key`, which reads
  `state.sheet` first. Setting `state.sheet` back to None closes it.

Who edits what: a screen's worker changes only its own module and its
tests (`tests/test_tui_board.py`, `test_tui_ask.py`, `test_tui_roadmap.py`).
The shared pieces stay put: the frame pieces and styles (this file), key
names and the text-box rule (`tui_keys`), the decoder, palette and drawing
(`tui_terminal`), the tab bar, key bar, sheet layer and keys page
(`tui_render`), and the State fields every screen shares
(`tui_model.State.sheet`, `help_offset`). What only one screen needs
stays in that screen's own State field (`board`, `ask`, `roadmap`).

Rows are tuples of `Run(text, width, style)`. Build them with the pieces
below (`row`, `fit`, `box`, `card`, ...): each returns rows exactly as
wide as asked. `compose` stacks layers into a whole window that exactly
fills it and leaves the last cell of the last row empty (curses scrolls
when that cell is written). `finish` is applied once to every frame by
the shell: it merges runs, strips colour when there is none, and swaps
in the ASCII stand-ins when the terminal cannot draw Unicode, so pieces
always draw with the Unicode glyphs and semantic styles.

A style is "plain" or space-separated words: a colour, `you` (needs
you, review: purple), `danger` (blocked, P0, failed: red), `warn` (P1,
reconnecting: amber), `focus` (in progress: blue), `done` (done: green),
`live` (a run open, running: green), `accent` (the current view and
quiet headings: the board's accent green), `line` (borders that frame
without shouting), and attributes `bold`, `dim` (secondary text: the
board's muted colour where the terminal has 256 colours), `reverse`,
`underline`; `shade` is what `compose` adds under a sheet with `dim`
(one quiet grey where the terminal has 256 colours). Each colour is a board token (`tui_palette.WORDS`); at the
basic 8 colours `accent` and `line` have none and draw as their
attributes. Without colour (`NO_COLOR`, or a terminal without colours)
the colour words go and the attributes stay.
"""

from dataclasses import dataclass
from functools import lru_cache
import re
import unicodedata


MIN_WIDTH, MIN_HEIGHT = 39, 10
WIDE = 120  # from here a screen has room for columns side by side

# CSI (cursor moves, erases, colours), and control strings (OSC, DCS, SOS,
# PM, APC), in both their ESC and C1 forms. An unterminated string extends
# to the end of the field. The last alternative covers other ESC sequences.
ESCAPE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b\]|\x9d).*?(?:\x07|\x1b\\|\x9c|\Z)"
    r"|(?:\x1b[P^_X]|[\x90\x98\x9e\x9f]).*?(?:\x1b\\|\x9c|\Z)"
    r"|\x1b[ -/]*[0-~]",
    re.DOTALL,
)

COLOURS = ("shade", "selected", "you", "danger", "warn", "focus", "done", "live", "accent", "line")
ATTRIBUTES = ("bold", "dim", "reverse", "underline")
_ORDER = {word: i for i, word in enumerate(COLOURS + ("cursor",) + ATTRIBUTES)}

# Every Unicode character the frame draws, and its one-column stand-in
# for terminals that cannot draw it (and CJK locales that draw these two
# columns wide), so no layout moves.
ASCII = str.maketrans({
    "○": "o", "▶": "+", "◆": "*", "✖": "x", "✓": "v", "◉": "!", "●": "@",
    "›": ">", "‹": "<", "…": "~", "·": "-", "—": "-", "–": "-", "•": "*",
    "─": "-", "│": "|", "┌": "+", "┐": "+", "└": "+", "┘": "+", "├": "+",
    "┤": "+", "┬": "+", "┴": "+", "┼": "+",
    "═": "=", "║": "#", "╔": "+", "╗": "+", "╚": "+", "╝": "+",
    "█": "#", "░": ".", "▌": "[", "▐": "]", "▏": "|",
    "←": "<", "→": ">", "↑": "^", "↓": "v", "▸": ">", "◂": "<", "▾": "v",
})

# Status marks and their colours (section 2 of the design).
MARKS = {
    "backlog": ("○", "dim"), "in_progress": ("▶", "focus"),
    "review": ("◆", "you"), "blocked": ("✖", "danger"), "done": ("✓", "done"),
    "needs": ("◉", "you"), "run": ("●", "live"),
}
PRIORITY_STYLES = {"P0": "danger", "P1": "warn", "P2": "dim"}

# The looks every screen shares, so the same role reads the same everywhere.
CURRENT = "reverse bold accent"  # the tab you are on, the lane in focus
KEY = "accent bold"              # a key on the key bar and the keys page
# The selected row: reverse video; where the terminal has 256 colours, one
# even bar in the accent (`selected` outweighs the colours of its runs).
SELECTED = ("reverse", "selected")
# A box's border by its style: a plain box frames quietly, a bold one (the
# pane in focus, a sheet, a menu) in the accent. Other styles stay as given.
BORDERS = {"plain": "line", "bold": "accent bold"}

_SINGLE = dict(h="─", v="│", tl="┌", tr="┐", bl="└", br="┘")
_DOUBLE = dict(h="═", v="║", tl="╔", tr="╗", bl="╚", br="╝")


@dataclass(frozen=True)
class Run:
    """Text drawn in one style; `width` is its display columns."""

    text: str
    width: int
    style: str = "plain"


@dataclass(frozen=True)
class Theme:
    """How this terminal draws: colour at all, Unicode, the colour depth
    ("true", "256", "8" or "none") and the background the colours must
    read on ("dark", "light" or "unknown"; see `decide_background`)."""

    colour: bool = True
    ascii: bool = False
    depth: str = "8"
    background: str = "unknown"


@dataclass(frozen=True)
class Layer:
    rows: tuple
    x: int = 0
    y: int = 0
    dim_below: bool = False  # dim everything drawn before this layer


@dataclass(frozen=True)
class Sheet:
    """A sheet open over a screen (the task, a goal, a form).

    `screen` is the key of the screen that owns it; `kind` and `ref` say
    what it shows (for example "task" and a slug); `offset` is its scroll
    position and `draft` the text box it holds, if any.
    """

    screen: str
    kind: str
    ref: str = ""
    offset: int = 0
    draft: object = None


def _none(*_):
    return None


def _false(*_):
    return False


def _nothing(*_):
    return ()


def _zero(*_):
    return 0


@dataclass(frozen=True)
class Screen:
    """How a screen plugs into the shell (see the module's docstring)."""

    key: str
    name: str
    render: object
    handle_key: object
    refresh: object = None
    after_snapshot: bool = False
    modal: object = _false
    key_bar: object = _nothing
    badge: object = _zero
    help: tuple = ()
    render_sheet: object = _none
    shared: tuple = ()


@dataclass(frozen=True)
class Key:
    """One entry of a screen's key table.

    `keys` as drawn ("←→", "1-4 o", "Ctrl+O"; see `tui_keys.names`),
    `bar` its words on the key bar, `help` its words on the keys page.
    Entries that share a `group` (keys, words) are one line of the keys
    page ("p u  Approve, unapprove"). An entry with neither `help` nor a
    group is a key only a prompt or a box shows; its bar is its help.
    """

    keys: str
    bar: str = ""
    help: str = ""
    group: tuple = ()


def key_table(*keys):
    """A screen's key table: {drawn keys: Key}, in the keys page's order."""
    table = {}
    for key in keys:
        if key.keys in table:
            raise ValueError(f"{key.keys!r} is in the table twice")
        table[key.keys] = key
    return table


def help_rows(table):
    """The keys page's section for a key table: ((keys, words), ...)."""
    out = []
    for key in table.values():
        line_ = key.group or ((key.keys, key.help) if key.help else ())
        if line_ and line_ not in out:
            out.append(line_)
    return tuple(out)


def bar_entry(table, keys, rank=None, label=None):
    """The key bar entry for `keys` from its table, with its bar words, or
    `label` where the screen's state words it differently."""
    key = table[keys]
    entry = (key.keys, key.bar if label is None else label)
    return entry if rank is None else (*entry, rank)


# Theme ---------------------------------------------------------------

def decide_theme(environ, has_colors, codeset, colors=8, can_change=False,
                 background="unknown"):
    """The one place that decides colour and Unicode.

    Colour needs a terminal with colours and no `NO_COLOR` (set at all,
    even empty); its depth is `decide_depth`'s. Unicode needs a UTF-8
    locale; `PM_TUI_ASCII=1` forces the ASCII stand-ins.
    """
    depth = decide_depth(environ, has_colors, colors, can_change)
    forced = environ.get("PM_TUI_ASCII", "") not in ("", "0")
    utf8 = "utf8" in (codeset or "").lower().replace("-", "").replace("_", "")
    return Theme(colour=depth != "none", ascii=forced or not utf8, depth=depth,
                 background=background if depth in ("true", "256") else "unknown")


DEPTH_NAMES = {"true": "true", "truecolor": "true", "24bit": "true", "256": "256",
               "8": "8", "none": "none", "0": "none"}


def decide_depth(environ, has_colors, colors=8, can_change=False):
    """The colour depth: "true", "256", "8" or "none".

    - "none" without colours or with `NO_COLOR`;
    - "true" (the board's exact hues) when `COLORTERM` is truecolor or
      24bit and curses can redefine colours (`can_change_color`) of a
      terminal with 256 or more;
    - "256" (the nearest of xterm's 256) with 256 colours or more;
    - else "8", the terminal's own basic colours.

    `PM_TUI_COLOURS` (true, 256, 8 or none) asks for a depth; it never
    goes above what curses can do.
    """
    if not has_colors or "NO_COLOR" in environ:
        return "none"
    able = "true" if colors >= 256 and can_change else "256" if colors >= 256 else "8"
    asked = DEPTH_NAMES.get(environ.get("PM_TUI_COLOURS", "").strip().lower())
    if asked is None:
        said = environ.get("COLORTERM", "").strip().lower()
        asked = "true" if said in ("truecolor", "24bit") else "256"
    order = ("none", "8", "256", "true")
    return order[min(order.index(asked), order.index(able))]


def decide_background(environ, reply=None):
    """The terminal's background: "light", "dark" or "unknown".

    `PM_TUI_BACKGROUND` (light or dark) says it; else `COLORFGBG` (set by
    rxvt, Konsole and others: "15;0" is light text on a dark background);
    else `reply`, the background colour the terminal gave when asked
    (OSC 11, "#rrggbb"); else unknown, and the colours are the ones that
    read on both.
    """
    said = environ.get("PM_TUI_BACKGROUND", "").strip().lower()
    if said in ("light", "dark"):
        return said
    last = environ.get("COLORFGBG", "").split(";")[-1].strip()
    if last.isdigit() and int(last) < 16:
        return "light" if int(last) in (7, 15) or 9 <= int(last) <= 14 else "dark"
    if reply:
        from pmtool.tui_palette import luminance
        return "light" if luminance(reply) > 0.18 else "dark"
    return "unknown"


def as_theme(value):
    """A Theme, from a Theme or from today's colour flag."""
    return value if isinstance(value, Theme) else Theme(colour=bool(value))


@lru_cache(maxsize=256)
def style(*words):
    """Join style words in one order; "plain" when there are none."""
    seen = []
    for word in words:
        for part in (word or "").split():
            if part != "plain" and part not in seen:
                seen.append(part)
    seen.sort(key=lambda w: _ORDER.get(w, len(_ORDER)))
    return " ".join(seen) or "plain"


def _themed(name, theme):
    if theme.colour:
        return name
    return style(*(w for w in name.split() if w not in COLOURS))


# Text and rows ---------------------------------------------------------

def _safe(text):
    for ch in ESCAPE.sub("", text):
        if ch.isspace():
            yield " "
        elif not unicodedata.category(ch).startswith("C"):
            yield ch


def cells(text):
    """Display cells of others' text: [(characters, columns)].

    Control and escape sequences are removed, white space becomes a
    space, a combining mark stays with its character, and East Asian
    wide and full-width characters take two columns.
    """
    return list(_measure(text)[0])


@lru_cache(maxsize=4096)
def _measure(text):
    """(cells, columns, narrow): `cells` as `cells` gives them, and whether
    every cell is one column. Frames draw the same texts again and again
    (borders, padding, labels), so this is cached."""
    if text.isascii() and text.isprintable():  # nothing to remove or widen
        return tuple((ch, 1) for ch in text), len(text), True
    out = []
    for ch in _safe(text):
        if unicodedata.category(ch) in ("Mn", "Me"):
            if out:
                out[-1] = (out[-1][0] + ch, out[-1][1])
            continue
        out.append((ch, 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1))
    columns = sum(w for _, w in out)
    return tuple(out), columns, columns == len(out)


def width_of(value):
    """Display columns of a text or a row."""
    if isinstance(value, str):
        return _measure(value)[1]
    return sum(run.width for run in value)


def run(text, style_name="plain"):
    found, columns, _ = _measure(text)
    shown = text if text.isascii() and text.isprintable() else "".join(c for c, _ in found)
    return Run(shown, columns, style(style_name))


def line(text, width, style_name="plain"):
    """Today's row: one run per cell, cut (no ellipsis) at `width`."""
    out = []
    for ch, columns in cells(text):
        if columns > width:
            break
        out.append(Run(ch, columns, style_name))
        width -= columns
    return tuple(out)


def row(*parts):
    """A row from parts: text, (text, style), a Run or a row."""
    out = []
    for part in parts:
        if isinstance(part, Run):
            out.append(part)
        elif isinstance(part, str):
            out.append(run(part))
        elif part and isinstance(part[0], Run):
            out.extend(part)
        elif part:
            out.append(run(part[0], part[1]))
    return tuple(r for r in out if r.text)


def _as_row(value, style_name="plain"):
    return row((value, style_name)) if isinstance(value, str) else row(value)


def restyle(value, *words):
    """Add style words to every run of a row."""
    return tuple(Run(r.text, r.width, style(r.style, *words)) for r in value)


def clip(value, width, ellipsis=False):
    """Cut a row (or text) to `width` columns, with "…" if `ellipsis`."""
    value = _as_row(value)
    if width <= 0:
        return ()
    if width_of(value) <= width:
        return value
    room = width - 1 if ellipsis else width
    out, used, last = [], 0, value[0].style
    for r in value:
        last = r.style
        if used + r.width <= room:
            out.append(r)
            used += r.width
            continue
        kept = []
        for ch, columns in cells(r.text):
            if used + columns > room:
                break
            kept.append((ch, columns))
            used += columns
        if kept:
            out.append(Run("".join(c for c, _ in kept), sum(w for _, w in kept), r.style))
        break
    if ellipsis:
        # The ellipsis follows the last word kept; any room left goes after.
        while out and out[-1].text.endswith(" "):
            kept = out.pop()
            text = kept.text.rstrip(" ")
            used -= kept.width - width_of(text)
            if text:
                out.append(Run(text, width_of(text), kept.style))
                break
        out.append(Run("…", 1, last))
        used += 1
    if used < width:  # half of a wide character did not fit, or spaces went
        out.append(Run(" " * (width - used), width - used, last))
    return tuple(out)


def pad(value, width, style_name="plain"):
    value = _as_row(value)
    gap = width - width_of(value)
    return value + (Run(" " * gap, gap, style_name),) if gap > 0 else value


def fit(value, width, style_name="plain", ellipsis=True):
    """Exactly `width` columns: cut with "…" when too long, else padded."""
    return pad(clip(_as_row(value, style_name), width, ellipsis), width)


def merge(value):
    out = []
    for r in value:
        if not r.text:
            continue
        if out and out[-1].style == r.style:
            out[-1] = Run(out[-1].text + r.text, out[-1].width + r.width, r.style)
        else:
            out.append(r)
    return tuple(out)


def finish(rows, theme):
    """Every frame goes through here once, before it is drawn."""
    theme = as_theme(theme)
    done = []
    for value in rows:
        if theme.ascii:
            value = (Run(r.text.translate(ASCII), r.width, r.style) for r in value)
        if not theme.colour:
            value = (Run(r.text, r.width, _themed(r.style, theme)) for r in value)
        done.append(merge(value))
    return tuple(done)


# Pieces ----------------------------------------------------------------

def box(width, height, rows=(), title="", note="", double=False,
        style_name="plain", title_style=None, pad_x=1):
    """A box: border single or double, title on top, a note at the bottom."""
    if width < 2 or height < 1:
        return [fit("", max(0, width))] * max(0, height)
    g = _DOUBLE if double else _SINGLE
    inner = width - 2
    border = BORDERS.get(style_name, style_name)
    title_row = _as_row(title, title_style or style_name)
    top = row((g["tl"], border))
    if title_row and inner >= 4:
        top += row((g["h"] + " ", border)) + clip(title_row, inner - 3, True) + row((" ", border))
    top = top + row((g["h"] * (width - 1 - width_of(top)), border), (g["tr"], border))
    bottom = row((g["bl"], border))
    note_row = _as_row(note)
    if note_row and inner >= 4:
        note_row = clip(note_row, inner - 3, True)
        bottom += row((g["h"] * (inner - 3 - width_of(note_row)) + " ", border))
        bottom += note_row + row((" " + g["h"], border))
    else:
        bottom += row((g["h"] * inner, border))
    bottom += row((g["br"], border))
    if height == 1:
        return [top]
    body = []
    content = max(0, inner - 2 * pad_x)
    side = row((g["v"], border))
    space = row(" " * pad_x) if pad_x and inner >= 2 * pad_x else ()
    for i in range(height - 2):
        value = rows[i] if i < len(rows) else ""
        middle = space + fit(value, content) + space if space else fit(value, inner)
        body.append(side + fit(middle, inner) + side)
    return [top, *body, bottom]


def rule(width, title="", style_name="line dim"):
    """A rule across a box, with a heading: "─ Detail ─────"."""
    if not title:
        return row(("─" * width, style_name))
    head = row(("─ ", style_name)) + clip(row((title, "bold")), max(0, width - 4), True)
    return fit(head + row((" " + "─" * width, style_name)), width, ellipsis=False)


def tab_bar(width, tabs, current, right="", brand="SkillPM"):
    """The top row: a tab per screen, the current one as ▌Board▐.

    `tabs` is [(key, label, badge)], with badge a count (0 hides it) and
    `current` the key of the screen on show. When the row is too narrow
    the brand goes, then `right`, then each tab shows only its key.
    """
    def build(show_brand, show_right, short):
        out = row((" " + brand, "accent bold")) if show_brand else ()
        for i, (key, label, badge) in enumerate(tabs):
            here = key == current
            look = CURRENT if here else "plain"
            slot = row(("▌" if here else " ", look), (key if short else label, look))
            if badge:
                slot += row((" ", look), (str(badge), style("you bold", look)))
            out += row("  " if show_brand or i else " ") + slot \
                + row(("▐" if here else " ", look))
        tail = row((right, "dim"), " ") if show_right and right else ()
        gap = width - width_of(out) - width_of(tail)
        return out + row(" " * max(0, gap)) + tail, gap >= 0

    for options in ((True, True, False), (False, True, False),
                    (False, False, False), (False, False, True)):
        built, fits = build(*options)
        if fits:
            return built
    return fit(built, width, ellipsis=False)


def progress(width, done, total):
    """A bar of `width` cells, done part green."""
    full = round(width * done / total) if total else 0
    full = max(0, min(width, full))
    return row(("█" * full, "done"), ("░" * (width - full), "dim"))


def sprint_band(width, title, done, total, facts=(), bar=20, gap=" ", sep=" · "):
    """The sprint line: name, progress bar, then facts (text or
    (text, style)). Facts drop from the end down to the first one (the
    Board's "◉ 12" when its strip is folded), then the bar narrows, then
    the first fact drops and the name is cut, until it fits."""
    facts = list(facts)
    while True:
        out = row(" ", (title, "bold"), "  ") + progress(bar, done, total)
        if facts:
            out += row(gap)
            for i, fact in enumerate(facts):
                if i:
                    out += row((sep, "dim"))
                out += _as_row(fact)
        if width_of(out) <= width:
            return pad(out, width)
        if len(facts) > 1:
            facts.pop()
        elif bar > 5:
            bar = max(5, bar - (width_of(out) - width))
        elif facts:
            facts.pop()
        else:
            return fit(out, width)


def lane_tabs(width, lanes, current, lead=" "):
    """Lane (or state) tabs: "  Backlog 5 │▌In progress 5▐│ Review 5".

    `lanes` is [(label, count)], `current` an index. Too narrow for all
    of them: "◂ In progress 5 ▸".
    """
    out = row(lead)
    for i, (label, count) in enumerate(lanes):
        text = f"{label} {count}" if count is not None else label
        if i:
            out += row(("│", "line dim"))
        if i == current:
            out += row(("▌" + text + "▐", CURRENT))
        else:
            out += row(" " + text + " ")
    if width_of(out) <= width:
        return pad(out, width)
    label, count = lanes[current]
    text = f"{label} {count}" if count is not None else label
    return fit(row(lead, ("◂ " if current else "  ", "dim"),
                   (text, CURRENT),
                   (" ▸" if current < len(lanes) - 1 else "", "dim")), width)


def card(width, title, mark, priority="", meta=(), selected=False, wrap=False):
    """A task card: "› ▶ P0 Title" and a meta line "        pm · ● run 1".

    `mark` is a key of MARKS (or a glyph), `meta` a list of text or
    (text, style), dim by default. With `wrap` the title takes a second
    line when it does not fit. The selected card's title is reversed.
    """
    glyph, mark_style = MARKS.get(mark, (mark, "plain"))
    head = row(("›" if selected else " ", "bold"), " ", (glyph, mark_style), " ")
    if priority:
        head += row((priority, PRIORITY_STYLES.get(priority, "plain")), " ")
    title_cells = cells(title)
    room = width - width_of(head)
    text = "".join(c for c, _ in title_cells)
    lines = [head + fit(text, room)]
    if wrap and width_of(text) > room:
        used, space = 0, -1
        for i, (ch, columns) in enumerate(title_cells):
            if used + columns > room:
                break
            used += columns
            if ch == " ":
                space = i
        if space > 0:
            first = "".join(c for c, _ in title_cells[:space])
            rest = "".join(c for c, _ in title_cells[space + 1:])
            lines = [head + fit(first, room), fit(row(" " * 8, rest), width)]
    if selected:
        lines[:] = [restyle(value, *SELECTED) for value in lines]
    if meta:
        out = row(" " * 8)
        for i, item in enumerate(meta):
            if i:
                out += row((" · ", "dim"))
            out += _as_row(item, "dim")
        lines.append(fit(out, width, "dim"))
    return lines


def key_bar(width, entries):
    """The bottom row: " ←→ Lane  ↑↓ Card  Enter Open  ...".

    `entries` are (key, label) or (key, label, priority); `key` is drawn
    bold, unless it is a row, drawn as it is (Ask's "Typing: Enter" puts
    a plain word before a bold key). A lower
    priority stays longer; without one an entry's priority is its
    position, so the last entries drop first when the row is narrow.
    Give the help key priority 0 to keep it. The row is `width - 1`
    columns: it is the last row, whose last cell stays empty.
    """
    ranked = []
    for i, entry in enumerate(entries):
        key, label, *rest = entry
        ranked.append((rest[0] if rest else i + 1, i, key, label))
    room = width - 1

    def build(items):
        out = row(" ")
        for n, (_, _, key, label) in enumerate(sorted(items, key=lambda e: e[1])):
            if n:
                out += row("  ")
            if key:
                out += key if isinstance(key, tuple) else row((key, KEY))
            if key and label:
                out += row(" ")
            if label:
                out += row(label)
        return out

    items = list(ranked)
    while items and width_of(build(items)) > room:
        items.remove(max(items, key=lambda e: (e[0], e[1])))
    return fit(build(items), room)


def _help_lines(width, sections, notes):
    """The keys page below its title: (rows, blocks), a block being
    (first row, section names) for a section, or for a row of sections
    side by side in columns of 40 when the window is wide."""
    def entry(keys, words):
        return row((keys, KEY), " " * max(1, 8 - width_of(keys)), words)

    columns = 1 + (width - 3 - 37) // 40 if width >= WIDE else 1
    rows, blocks = [], []
    for start in range(0, len(sections), columns):
        group = sections[start:start + columns]
        blocks.append((len(rows), [name for name, _ in group]))
        if len(group) == 1:
            heading, items = group[0]
            rows += [row("   ", (heading, "bold")),
                     *(row("     ") + entry(*item) for item in items)]
        else:
            for y in range(max(len(items) for _, items in group) + 1):
                value = row("   ")
                for i, (heading, items) in enumerate(group):
                    if y == 0:
                        cell = row((heading, "bold"))
                    elif y - 1 < len(items):
                        cell = row("  ") + entry(*items[y - 1])
                    else:
                        cell = ()
                    value += fit(cell, 40, ellipsis=False) if i < len(group) - 1 else cell
                rows.append(value)
        rows.append(())
    rows.extend(row("   ", note) for note in notes)
    return rows, blocks


def help_page(width, height, sections, notes=(), offset=0):
    """The keys page: [(heading, [(keys, words)])] and notes.

    Side by side in columns of 40 when the window is wide, else one under
    another. When the rest does not fit, the page ends at a section and a
    line names what is below ("Ask the PM and Roadmap: ↓ scroll for
    more"); a section is cut when ending before it would leave most of
    the page empty. `offset` is the row
    the page is scrolled to (see `help_scroll`). Returns (rows, more)
    with `height` rows.
    """
    rows, blocks = _help_lines(width, list(sections), notes)
    room = max(1, height - 2)
    offset = max(0, min(offset, len(rows) - 1))
    shown, more = rows[offset:], False
    if len(shown) > room:
        end = offset + room - 1  # the last row is the "more" line
        # End at a section when that fills at least half the page; else
        # cut the section, so the page never opens nearly empty.
        cut = max((first for first, _ in blocks if offset < first <= end), default=end)
        if cut - offset < room // 2:
            cut = end
        # The sections not wholly shown: from the one the page ends in.
        last = max((first for first, _ in blocks if first <= cut), default=0)
        below = [name for first, names in blocks if first >= last for name in names]
        below = below or ["More"]
        joined = (", ".join(below[:-1]) + " and " + below[-1]
                  if len(below) > 1 else below[0])
        more_line = row("   ", joined + ": ", ("↓", KEY), " scroll for more")
        if width_of(more_line) > width:
            more_line = row("   ", ("↓", KEY), " scroll for more")
        shown = rows[offset:cut] + [more_line]
        more = True
    title = row(" ", ("Keys", "bold"), " · press a key to try it, Esc to go back")
    if width_of(title) > width:
        title = row(" ", ("Keys", "bold"), " · Esc to go back")
    page = [title, ()]
    page = [fit(value, width, ellipsis=False) for value in (page + shown)[:height]]
    page.extend(fit("", width) for _ in range(height - len(page)))
    return page, more


def help_scroll(width, height, sections, notes, offset, step):
    """The keys page's offset after ↓ (step 1) or ↑ (step -1): to the next
    or previous section, or a page at a time inside a tall one."""
    rows, blocks = _help_lines(width, list(sections), notes)
    room = max(1, height - 2)
    starts = [first for first, _ in blocks]
    if step > 0:
        if not help_page(width, height, sections, notes, offset)[1]:
            return offset
        following = min((s for s in starts if s > offset), default=len(rows))
        return following if following - offset <= room - 1 else offset + room - 1
    previous = max((s for s in starts if s < offset), default=0)
    return previous if offset - previous <= room - 1 else offset - (room - 1)


def sheet_geometry(width, height):
    """Where a sheet goes: (x, y, width, height).

    Wide windows keep the screen visible on the left and give the sheet
    the right 76 columns; others cover all but two columns each side.
    """
    if width >= WIDE:
        return width - 76, 1, 76, height - 2
    if width >= 60:
        return 2, 1, width - 4, height - 2
    return 0, 1, width, height - 2


def too_small(width, height, footer="q Quit"):
    """The whole window when it is under 39x10."""
    if width <= 0 or height <= 0:
        return ()
    rows = [fit("Window too small", width)] + [fit("", width)] * (height - 1)
    if height > 1:
        rows[-1] = row((footer, "bold"))
    return compose(width, height, [Layer(tuple(rows))])


# Layers ----------------------------------------------------------------

def compose(width, height, layers):
    """Paint layers in order onto a window and return its rows.

    Each row is exactly `width` columns, except the last row, whose last
    cell stays empty. A layer with `dim_below` dims what is already
    painted (the screen under a sheet). A wide character cut in half by
    a layer becomes spaces.
    """
    if width <= 0 or height <= 0:
        return ()
    blank = (" ", "plain")
    grid = [[blank] * width for _ in range(height)]
    for layer in layers:
        if layer.dim_below:
            grid = [[(t, style(s, "dim", "shade")) for t, s in line_] for line_ in grid]
        for dy, value in enumerate(layer.rows):
            y = layer.y + dy
            if not 0 <= y < height:
                continue
            target = grid[y]
            x = layer.x
            for r in value:
                if x >= width:
                    break
                found, columns, narrow = _measure(r.text)
                if narrow and x >= 0:
                    # One column a cell: paint the run as a slice; only its
                    # two ends can cut a wide character in half.
                    end = min(x + columns, width)
                    if x > 0 and target[x][0] == "":
                        target[x - 1] = (" ", target[x - 1][1])
                    if end < width and target[end][0] == "":
                        target[end] = (" ", target[end][1])
                    name = r.style
                    target[x:end] = [(ch, name) for ch, _ in found[:end - x]]
                    x += columns
                    continue
                for ch, wide in found:
                    if x + wide > width:
                        break
                    if x >= 0:
                        _put(target, x, ch, wide, r.style)
                    x += wide
    rows = []
    for y, line_ in enumerate(grid):
        if y == height - 1:
            line_ = line_[:width - 1]
            if line_ and line_[-1][0] != "" and width >= 2 and grid[y][width - 1][0] == "":
                line_[-1] = blank
        out, text, used, current = [], [], 0, None
        last = len(line_) - 1
        for i, (ch, name) in enumerate(line_):
            if ch == "":
                continue
            columns = 2 if i < last and line_[i + 1][0] == "" else 1
            if name != current and text:
                out.append(Run("".join(text), used, current))
                text, used = [], 0
            current = name
            text.append(ch)
            used += columns
        if text:
            out.append(Run("".join(text), used, current))
        rows.append(tuple(out))
    return tuple(rows)


def _put(target, x, ch, columns, name):
    if target[x][0] == "" and x > 0:
        target[x - 1] = (" ", target[x - 1][1])  # head of a wide char cut in half
    end = x + columns
    if end < len(target) and target[end][0] == "":
        target[end] = (" ", target[end][1])  # its tail
    target[x] = (ch, name)
    if columns == 2:
        target[x + 1] = ("", name)
