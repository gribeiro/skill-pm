"""Render terminal rows as styled runs, independently of curses: the
shell around every screen (tab bar, key bar, sheet layer, keys page)."""

from pmtool import tui_frame, tui_model
from pmtool.tui_frame import ESCAPE as _ESCAPE, Run, line as _line


Cell = Run  # a row is a tuple of runs; a run of one character is a cell
__all__ = ("Cell", "Run", "render", "sections", "_ESCAPE", "_line")

NOTES = ("Every compose box: Enter sends, Ctrl+O starts a new line, "
         "Esc leaves and keeps the draft.",
         "Writes that cannot be taken back (merge, drop, remove a goal) ask you first.")


def everywhere():
    """The keys page's first section: the shell's keys and the keys a
    screen shares with every screen (`Screen.shared`)."""
    shared = tuple((keys, words) for spec in tui_model.SCREENS
                   for keys, words, _ in spec.shared)
    return ("Everywhere", (("b a r", "Switch screen"), *shared,
                           ("?", "These keys"), ("q", "Quit")))


def sections(state):
    """The keys page: Everywhere, then the screen on show, then the rest."""
    spec = tui_model.screen_for(state)
    ordered = sorted(tui_model.SCREENS, key=lambda s: s is not spec)
    return [everywhere()] + [(s.name, s.help) for s in ordered if s.help]


def help_page(state, width, height):
    """(rows, more) of the keys page's body in a window of this size."""
    return tui_frame.help_page(width, height - 2, sections(state), NOTES,
                               state.help_offset)


def help_scroll(state, width, height, step):
    """The keys page's offset after ↓ (step 1) or ↑ (step -1)."""
    return tui_frame.help_scroll(width, height - 2, sections(state), NOTES,
                                 state.help_offset, step)


def render(state, width, height, colour):
    """Return one tuple of runs per terminal row.

    `colour` is a `tui_frame.Theme`, or True or False for colour with
    Unicode. Every frame fills the window exactly, except the last cell
    of the last row, which stays empty.
    """
    theme = tui_frame.as_theme(colour)
    if width <= 0 or height <= 0:
        return ()
    return tui_frame.finish(_frame(state, width, height, theme), theme)


def _frame(state, width, height, theme):
    spec = tui_model.screen_for(state)
    modal = not state.help_open and spec.modal(state)
    if width < tui_frame.MIN_WIDTH or height < tui_frame.MIN_HEIGHT:
        return tui_frame.too_small(width, height, "Esc Back" if modal else "q Quit")
    tabs = [(s.key, s.name, s.badge(state)) for s in tui_model.SCREENS]
    Layer = tui_frame.Layer
    if state.help_open:
        body, more = help_page(state, width, height)
        keys = ([("↑↓", "Scroll")] if more or state.help_offset else []) + [
            ("Esc", "Back"), ("q", "Quit")]
        return tui_frame.compose(width, height, [
            Layer((tui_frame.tab_bar(width, tabs, spec.key, "Keys"),)),
            Layer(tuple(body), 0, 1),
            Layer((tui_frame.key_bar(width, keys),), 0, height - 1)])
    body = spec.render(state, width, height - 2, theme)
    if body is None:
        body = [tui_frame.row(" ", ("Loading…", "dim"))]
    layers = [Layer(tuple(body), 0, 1)]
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
