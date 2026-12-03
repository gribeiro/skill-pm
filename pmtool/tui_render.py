"""Render terminal rows as styled runs, independently of curses."""

from pmtool import tui_frame, tui_model
from pmtool.tui_frame import ESCAPE as _ESCAPE, Run, line as _line


Cell = Run  # a row is a tuple of runs; a run of one character is a cell
__all__ = ("Cell", "Run", "render", "_ESCAPE", "_line")

# The keys page's first section: the shell's own keys.
EVERYWHERE = ("Everywhere", (("b a r", "Switch screen"), ("?", "These keys"),
                             ("q", "Quit")))
NOTES = ("Every text box: Enter sends, Ctrl+O starts a new line, "
         "Esc leaves and keeps the draft.",)


def render(state, width, height, colour):
    """Return one tuple of runs per terminal row.

    `colour` is a `tui_frame.Theme`, or True or False for colour with
    Unicode. A framed screen fills the window exactly, except the last
    cell; the others leave a right margin, as before.
    """
    theme = tui_frame.as_theme(colour)
    if width <= 0 or height <= 0:
        return ()
    spec = tui_model.screen_for(state)
    if spec.framed:
        return tui_frame.finish(_framed(state, spec, width, height, theme), theme)
    return tui_frame.finish(_today(state, spec, width, height, theme), theme)


def _today(state, spec, width, height, theme):
    width -= 1  # avoid writing the lower-right cell, where curses scrolls
    heading = "heading" if theme.colour else "plain"
    status = "status" if theme.colour else "plain"
    modal = not state.help_open and spec.modal(state)
    if width < tui_frame.MIN_WIDTH or height < tui_frame.MIN_HEIGHT:
        lines = [_line("Window too small", width)]
        if height > 1:
            lines.extend([()] * (height - 2))
            footer = "Esc Back" if state.screen == "a" and modal else "Esc Cancel"
            lines.append(_line(footer if modal else "q Quit", width, status))
        return tuple(lines)

    index = tui_model.SCREENS.index(spec)
    lines = [_line(f"SkillPM | {spec.name} | {state.project}", width, heading), ()]
    room = height - 3
    if state.help_open:
        content = ["Keyboard shortcuts"]
        content += [f"  {s.key}   {s.name}" for s in tui_model.SCREENS]
        content += ["  ?   Toggle help", "  Esc Close help", "  q   Quit"]
        body = [_line(text, width, heading if i == 0 else "plain")
                for i, text in enumerate(content[:room])]
    else:
        body = spec.render(state, width, room, theme)
    if body is None:
        snapshot = state.snapshot
        previews = (snapshot.tasks, (), snapshot.goals)[index] if snapshot is not None else ()
        visible = previews or (spec.empty,)
        if len(visible) > room:
            visible = (*visible[:room - 1], f"… {len(visible) - room + 1} more")
        body = [_line(text, width) for text in visible]
    lines.extend(body)
    lines.extend([()] * (height - 1 - len(lines)))
    lines.append(_line("Live" if modal else "Live   ? Help   q Quit", width, status))
    return tuple(lines)


def _framed(state, spec, width, height, theme):
    modal = not state.help_open and spec.modal(state)
    if width < tui_frame.MIN_WIDTH or height < tui_frame.MIN_HEIGHT:
        return tui_frame.too_small(width, height, "Esc Back" if modal else "q Quit")
    tabs = [(s.key, s.name, s.badge(state)) for s in tui_model.SCREENS]
    Layer = tui_frame.Layer
    if state.help_open:
        sections = [EVERYWHERE] + [(s.name, s.help) for s in
                                   sorted(tui_model.SCREENS, key=lambda s: s is not spec) if s.help]
        body, more = tui_frame.help_page(width, height - 2, sections, NOTES,
                                         state.help_offset)
        keys = ([("↑↓", "Scroll")] if more or state.help_offset else []) + [
            ("Esc", "Back"), ("q", "Quit")]
        return tui_frame.compose(width, height, [
            Layer((tui_frame.tab_bar(width, tabs, spec.key, "Keys"),)),
            Layer(tuple(body), 0, 1),
            Layer((tui_frame.key_bar(width, keys),), 0, height - 1)])
    layers = [Layer(tuple(spec.render(state, width, height - 2, theme) or ()), 0, 1)]
    sheet = state.sheet
    if sheet is not None and sheet.screen == spec.key:
        x, y, w, h = tui_frame.sheet_geometry(width, height)
        layers.append(Layer(tuple(spec.render_sheet(state, w, h, theme) or ()), x, y,
                            dim_below=True))
    keys = list(spec.key_bar(state, width))
    if not modal and not any(entry[0] == "?" for entry in keys):
        keys.append(("?", "All keys" if width >= tui_frame.WIDE else "Keys", 0))
    layers.append(Layer((tui_frame.tab_bar(width, tabs, spec.key, state.project),)))
    layers.append(Layer((tui_frame.key_bar(width, keys),), 0, height - 1))
    return tui_frame.compose(width, height, layers)
