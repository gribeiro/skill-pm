"""Render terminal rows as display cells, independently of curses."""

from dataclasses import dataclass
import re
import unicodedata

from pmtool import tui_ask
from pmtool import tui_board
from pmtool import tui_roadmap
from pmtool.tui_model import SCREENS


# CSI (cursor moves, erases, colours), and control strings (OSC, DCS, SOS,
# PM, APC), in both their ESC and C1 forms. An unterminated string extends
# to the end of the field. The last alternative covers other ESC sequences.
_ESCAPE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b\]|\x9d).*?(?:\x07|\x1b\\|\x9c|\Z)"
    r"|(?:\x1b[P^_X]|[\x90\x98\x9e\x9f]).*?(?:\x1b\\|\x9c|\Z)"
    r"|\x1b[ -/]*[0-~]",
    re.DOTALL,
)


@dataclass(frozen=True)
class Cell:
    text: str
    width: int
    style: str


def _safe(text):
    for ch in _ESCAPE.sub("", text):
        if ch.isspace():
            yield " "
        elif not unicodedata.category(ch).startswith("C"):
            yield ch


def _line(text, width, style="plain"):
    row = []
    for ch in _safe(text):
        if unicodedata.category(ch) in ("Mn", "Me"):
            if row:
                last = row[-1]
                row[-1] = Cell(last.text + ch, last.width, style)
            continue
        columns = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if columns > width:
            break
        row.append(Cell(ch, columns, style))
        width -= columns
    return tuple(row)


def render(state, width, height, colour):
    """Return one tuple of cells per terminal row. Leave a right margin."""
    if width <= 0 or height <= 0:
        return ()
    width -= 1  # avoid writing the lower-right cell, where curses scrolls
    heading = "heading" if colour else "plain"
    status = "status" if colour else "plain"
    composing = state.screen == "a" and not state.help_open and tui_ask.composing(state.ask)
    road = state.roadmap if state.screen == "r" and not state.help_open else None
    modal = composing or (road is not None and tui_roadmap.captures_shell_keys(road))
    if width < 39 or height < 10:
        lines = [_line("Window too small", width)]
        if height > 1:
            lines.extend([()] * (height - 2))
            footer = "Esc Back" if composing else "Esc Cancel"
            lines.append(_line(footer if modal else "q Quit", width, status))
        return tuple(lines)

    index = next(i for i, (key, _, _) in enumerate(SCREENS)
                 if key == state.screen)
    _, name, empty = SCREENS[index]
    lines = [_line(f"SkillPM | {name} | {state.project}", width, heading), ()]
    room = height - 3
    if state.help_open:
        content = ["Keyboard shortcuts"]
        content += [f"  {key}   {name}" for key, name, _ in SCREENS]
        content += ["  ?   Toggle help", "  Esc Close help", "  q   Quit"]
        lines.extend(_line(text, width, heading if i == 0 else "plain")
                     for i, text in enumerate(content[:room]))
    elif state.screen == "a":
        lines.extend(tui_ask.render(state, width, room))
    elif state.screen == "b" and state.board is not None:
        lines.extend(tui_board.render_rows(state, width, room, _line))
    elif road is not None:
        lines.extend(tui_roadmap.render(road, width, room, _line, _ESCAPE))
    else:
        snapshot = state.snapshot
        previews = (snapshot.tasks, (), snapshot.goals)[index] if snapshot is not None else ()
        visible = previews or (empty,)
        if len(visible) > room:
            visible = (*visible[:room - 1], f"… {len(visible) - room + 1} more")
        lines.extend(_line(text, width) for text in visible)
    lines.extend([()] * (height - 1 - len(lines)))
    lines.append(_line("Live" if modal else "Live   ? Help   q Quit", width, status))
    return tuple(lines)
