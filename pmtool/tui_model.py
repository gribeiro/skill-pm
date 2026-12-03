"""Data and key handling for the terminal app."""

from dataclasses import dataclass, replace

from pmtool import db, requests_store, tui_ask, tui_board
from pmtool import tui_frame, tui_keys, tui_roadmap


# Each screen describes itself in its own module (tui_frame.Screen); this
# order is the order of the tabs and of the keys page.
SCREENS = (tui_board.SCREEN, tui_ask.SCREEN, tui_roadmap.SCREEN)


@dataclass(frozen=True)
class Snapshot:
    event_id: int
    requests: tuple[dict, ...]


@dataclass(frozen=True)
class State:
    project: str
    screen: str = "b"
    help_open: bool = False
    snapshot: Snapshot | None = None
    repo_hint: str | None = None
    roadmap: tui_roadmap.Screen | None = None
    board: tui_board.Board | None = None
    ask: tui_ask.AskState = tui_ask.AskState()
    sheet: tui_frame.Sheet | None = None  # a sheet open over its screen
    help_offset: int = 0  # sections scrolled off the keys page


def screen_for(state):
    return next(spec for spec in SCREENS if spec.key == state.screen)


def refresh(conn, state):
    """Refresh the live screens and the shared previews, reusing unchanged
    state."""
    for spec in SCREENS:
        if spec.refresh is not None and not spec.after_snapshot:
            state = spec.refresh(conn, state)
    state = _snapshot(conn, state)
    for spec in SCREENS:
        if spec.refresh is not None and spec.after_snapshot:
            state = spec.refresh(conn, state)
    return state


def _snapshot(conn, state):
    with db.read_tx(conn):
        event_id = db.latest_event_id(conn, state.project)
        if state.snapshot is not None and event_id == state.snapshot.event_id:
            return state
        # The request rows behind Ask the PM's views. This query only reads.
        requests = requests_store.list_requests(conn, state.project)
    return replace(state, snapshot=Snapshot(event_id, tuple(requests)))


def handle_key(state, key, width=80, height=24):
    """Return (state, actions) for one key.

    `key` is a key name, a typed character or a tui_keys.Paste, as
    tui_terminal.read_key gives it; a raw control character ("\n",
    "\x1b") is named first. The screen on show sees the key before the
    shell's own keys and the keys screens share (`Screen.shared`).
    """
    key = tui_keys.name(key)
    if state.help_open:
        return _help_key(state, key, width, height)
    handled = screen_for(state).handle_key(state, key, width, height)
    if handled is not None:
        return handled
    if key == "q":
        return state, ("quit",)
    if key == "?":
        return replace(state, help_open=True, help_offset=0), ()
    for spec in SCREENS:
        if key == spec.key:
            return (state if key == state.screen else replace(state, screen=key)), ()
        for keys, _, open_ in spec.shared:
            if key in tui_keys.names(keys):
                return open_(state), ()
    return state, ()


def _help_key(state, key, width, height):
    if key == "q":
        return state, ("quit",)
    if key in ("?", "esc"):
        return replace(state, help_open=False), ()
    if key in ("up", "down"):
        from pmtool import tui_render

        offset = tui_render.help_scroll(state, width, height, 1 if key == "down" else -1)
        return replace(state, help_offset=offset), ()
    if key == "resize" or isinstance(key, tui_keys.Paste):
        return state, ()
    # "Press a key to try it": the keys page closes and the screen takes
    # the key.
    return handle_key(replace(state, help_open=False), key, width, height)
