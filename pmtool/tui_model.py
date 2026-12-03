"""Read-only data and key handling for the terminal app."""

from dataclasses import dataclass, replace

from pmtool import archive, db, requests_store, roadmap


SCREENS = (
    ("b", "Board", "No tasks."),
    ("a", "Ask the PM", "No requests."),
    ("r", "Roadmap", "No goals."),
)


@dataclass(frozen=True)
class Snapshot:
    event_id: int
    tasks: tuple[str, ...]
    requests: tuple[str, ...]
    goals: tuple[str, ...]


@dataclass(frozen=True)
class State:
    project: str
    screen: str = "b"
    help_open: bool = False
    snapshot: Snapshot | None = None


def refresh(conn, state):
    """Return the same state if the project has no new events."""
    with db.read_tx(conn):
        event_id = db.latest_event_id(conn, state.project)
        if state.snapshot is not None and event_id == state.snapshot.event_id:
            return state

        # The board's task list, the request rows behind the assistant's
        # views, and the items in the roadmap view. These queries only read.
        tasks, _ = archive.unarchived(conn, state.project)
        requests = requests_store.list_requests(conn, state.project)
        goals = roadmap.list_items(conn, state.project,
                                   states=("proposed", "approved", "planned"))
        snapshot = Snapshot(
            event_id,
            tuple(f"{task['status']}  {task['title']}" for task in tasks),
            tuple(f"#{request['id']}  {request['body']}" for request in requests),
            tuple(f"{goal['title']}  {goal['goal']}" for goal in goals),
        )
    return replace(state, snapshot=snapshot)


def handle_key(state, key):
    """Return (state, actions) for one key from the terminal."""
    if key == "q":
        return state, ("quit",)
    if key == "?":
        return replace(state, help_open=not state.help_open), ()
    if key == "\x1b" and state.help_open:
        return replace(state, help_open=False), ()
    if key != state.screen or state.help_open:
        for shortcut, _, _ in SCREENS:
            if key == shortcut:
                return replace(state, screen=shortcut, help_open=False), ()
    return state, ()
