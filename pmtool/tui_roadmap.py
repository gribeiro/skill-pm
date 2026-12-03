"""Design B's terminal Roadmap and the user's roadmap actions."""

from dataclasses import dataclass, replace
from functools import partial
from sqlite3 import OperationalError

from pmtool import db, roadmap, roadmap_order, roadmap_run, text_mask
from pmtool import tui_frame as frame, tui_keys
from pmtool.sprint_label import sprint_label


UP = ("up",)
DOWN = ("down",)  # arrows move; letters act, on every screen
SCROLL = (*UP, *DOWN, "home", "end", "pgup", "pgdn")
MOVES = {"u": ("by_step", -1), "d": ("by_step", 1), "t": ("top", True)}
LIMITS = {"write": roadmap.MAX_BODY, "vision_edit": roadmap.MAX_BODY,
          "position": 8, "other": 1000, "filter": 200}
STATES = roadmap.STATES
GOAL_KEYS = {"proposed": ("p", "x"), "approved": ("u", "x"), "planned": (),
             "removed": ("R",)}  # a goal's own keys, by its state
Key = frame.Key
# The one key table: the key bar and the keys page are both drawn from it.
KEYS = frame.key_table(
    Key("←→", "State", group=("←→ ↑↓", "State, goal")),
    Key("↑↓", "Goal", group=("←→ ↑↓", "State, goal")),
    Key("Enter", "Open", "Open the goal"),
    Key("p", "Approve", group=("p u", "Approve, unapprove")),
    Key("u", "Unapprove", group=("p u", "Approve, unapprove")),
    Key("x", "Remove", "Remove a goal"),
    Key("m", "Move", group=("m z", "Move, undo the move")),
    Key("z", "Undo", group=("m z", "Move, undo the move")),
    Key("w", "Write", group=("w f", "Write, answer the owner")),
    Key("f", "Answer", group=("w f", "Write, answer the owner")),
    Key("s", "Start or retry", "Start or retry the owner"),
    Key("e", "Edit vision", group=("e v", "Edit, read the vision")),
    Key("v", "Vision", group=("e v", "Edit, read the vision")),
    Key("h", "Removed", group=("h R", "Removed goals, restore")),
    Key("R", "Restore", group=("h R", "Removed goals, restore")),
    Key("d", "Dialogue", "Open the dialogue"),
    Key("Tab", "Next pane", "Next pane"),
    Key("/", "Filter", "Filter goals"),
    Key("PgUp PgDn", "Page", "A page"),
    Key("Home End", "", "First, last"),
    Key("Esc", "Back", "Back; clear the filter"),
    # Keys only a prompt or a box shows (its key bar says what they do).
    Key("y"), Key("n"), Key("1-4", "Choose"), Key("o", "Other"), Key("←", "Previous"),
    Key("Ctrl+O", "New line"), Key("u d", "Up/down"), Key("t", "Top"),
)
DIALOGUE_KEYS = ("w", "f", "s")


def _key(keys, label=None, rank=None):
    return frame.bar_entry(KEYS, keys, rank, label)
GOAL_ACTIONS = {
    "p": ("approve", roadmap.approve, "Approved. The PM can now plan this goal."),
    "u": ("unapprove", roadmap.unapprove, "Approval taken back."),
    "x": ("remove", roadmap.remove_item, "Removed from the roadmap."),
    "R": ("restore", roadmap.restore_item, "Restored as a proposed goal."),
}


@dataclass(frozen=True)
class Questions:
    message: int
    questions: tuple
    choices: tuple
    index: int = 0


@dataclass(frozen=True)
class Screen:
    event: int
    view: dict
    sprints: dict
    lane: str = "proposed"
    selected: tuple = (None,) * len(STATES)
    dialogue_focus: bool = False
    mode: str = "goals"
    offset: int = 0
    notice: str = ""
    draft: str = ""
    cursor: int = 0
    kept: str = ""
    vision_draft: str | None = None
    vision_base: tuple = ()
    query: str = ""
    questions: Questions | None = None
    confirm: tuple = ()
    last_move: int | None = None
    move_target: int | None = None


def _goals(screen, lane):
    query = screen.query.casefold()
    return [goal for goal in screen.view["items"] if goal["state"] == lane
            and (query in goal["title"].casefold() or query in f"#{goal['id']}")]


def _index(screen, lane, goals):
    selected = screen.selected[STATES.index(lane)]
    return next((i for i, goal in enumerate(goals) if goal["id"] == selected), 0)


def _focus(screen, lane, iid):
    selected = list(screen.selected)
    selected[STATES.index(lane)] = iid
    return replace(screen, lane=lane, selected=tuple(selected), dialogue_focus=False)


def _sheet_goal(state):
    if state.sheet is not None and state.sheet.screen == "r":
        return next((g for g in state.roadmap.view["items"]
                     if str(g["id"]) == state.sheet.ref), None)
    return None


def refresh(conn, state, settle=True):
    screen = state.roadmap
    project = state.project
    # Settling can resume a queued turn. Do it outside the read transaction.
    run = roadmap_run.state(conn, project, hint=state.repo_hint, reconcile_first=settle)
    with db.read_tx(conn):
        event = db.latest_event_id(conn, project)
        aged = screen is not None and any(
            goal["pm_ack"] and not goal["pm_waiting"] and
            roadmap.waiting_since({"ack": goal["pm_ack"]}, goal["approved_at"])
            for goal in screen.view["items"]
        )
        if screen is not None and event == screen.event and not aged:
            if run == screen.view["run"]:
                return state
            return replace(state, roadmap=replace(
                screen, view={**screen.view, "run": run}))
        view = roadmap.view(conn, project)
        sprints = {s["name"]: s["status"] for s in db.list_sprints(conn, project)}
    view["run"] = run
    updated = (Screen(event, view, sprints) if screen is None else
               replace(screen, event=event, view=view, sprints=sprints))
    return replace(state, roadmap=updated)


def _mode(screen, mode, **changes):
    return replace(screen, mode=mode, offset=0, notice="", **changes)


def _effect(fn, conn, state):
    screen = state.roadmap
    try:
        updated = fn(conn, state, screen)
    except (KeyError, ValueError, OperationalError) as err:
        updated = replace(screen, notice=str(err))
    return refresh(conn, replace(state, roadmap=updated))


def _goal_effect(key, shown, conn, state, screen):
    kind, perform, notice = GOAL_ACTIONS[key]
    with db.write_tx(conn):
        goal = roadmap.get_item(conn, state.project, shown["id"])
        if any(goal[k] != shown[k] for k in
               ("state", "title", "goal", "rationale", "sprint", "approved_at")):
            return replace(_mode(screen, "goals", confirm=()),
                           notice="The goal changed. Review it before trying again.")
        perform(conn, state.project, goal["id"], by=roadmap.YOU)
    lane = {"approve": "approved", "unapprove": "proposed",
            "restore": "proposed"}.get(kind, goal["state"])
    if key == "u" and goal["state"] == "proposed":
        notice = "This goal is already proposed."
    screen = _focus(screen, lane, goal["id"])
    return replace(_mode(screen, "goals", confirm=()), notice=notice)


def _move(iid, where, confirmed, conn, state, screen):
    with db.write_tx(conn):
        args = (conn, state.project, iid)
        preview = roadmap_order.move(*args, by=roadmap.YOU, dry_run=True, **where)
        if not preview["changed"]:
            return replace(_mode(screen, "goals", confirm=()),
                           notice="The goal is already there.")
        if preview["warnings"] and preview != confirmed:
            return _mode(screen, "confirm", confirm=("move", iid, where, preview))
        moved = roadmap_order.move(*args, by=roadmap.YOU, **where)
    return replace(_mode(screen, "goals", confirm=(), last_move=moved["event"]),
                   notice=f"Moved to position {moved['to']}.")


def _undo(conn, state, screen):
    move = roadmap_order.undo(conn, state.project, event=screen.last_move,
                              by=roadmap.YOU)
    goal = move["item"]
    return replace(_focus(screen, goal["state"], goal["id"]), last_move=move["event"],
                   notice="Put back the order from before the move.")


def _owner(conn, state, screen, **kwargs):
    if "body" in kwargs and not kwargs["body"].strip():
        raise ValueError("Write a message.")
    run = roadmap_run.run(conn, state.project, hint=state.repo_hint,
                          writer=text_mask.USER, **kwargs)
    notice = ("Your turn is queued." if run["queued"] else
              "Sent to the product owner." if kwargs else "")
    kept = "" if "body" in kwargs else screen.kept
    return replace(_mode(screen, "dialogue", draft="", cursor=0, kept=kept,
                         questions=None), notice=notice)


def _send_answers(conn, state, screen):
    form = screen.questions
    pending = roadmap.pending_questions(roadmap.list_messages(conn, state.project))
    if pending is None or pending["message"] != form.message:
        return replace(_mode(screen, "dialogue", questions=None),
                       notice="The questions changed. Open the current round with f.")
    return _owner(conn, state, screen, answers=list(form.choices))


def _vision_version(view):
    return view["vision"], view["vision_updated"]


def _save_vision(conn, state, screen):
    with db.write_tx(conn):
        if _vision_version(roadmap.view(conn, state.project)) != screen.vision_base:
            raise ValueError("The vision changed. Press Esc and open it again with e to review it.")
        roadmap.set_vision(conn, state.project, screen.draft, by=roadmap.YOU,
                           writer=text_mask.USER)
    return replace(_mode(screen, "goals", draft="", cursor=0, vision_draft=None),
                   notice="Vision saved.")


def _start_questions(screen):
    pending = screen.view["questions"]
    if pending is None:
        return replace(screen, notice="No questions are waiting for you.")
    questions = tuple(pending["questions"])
    return _mode(screen, "questions", questions=Questions(
        pending["message"], questions,
        tuple({"selected": [], "other": ""} for _ in questions)))


def _choice(screen, **changes):
    form = screen.questions
    choices = list(form.choices)
    choices[form.index] = {**choices[form.index], **changes}
    return replace(screen, questions=replace(form, choices=tuple(choices)), notice="")


def _input(screen, mode, text):
    return _mode(screen, mode, draft=text, cursor=len(text))


def _input_key(screen, key, act):
    mode = screen.mode
    draft, outcome = tui_keys.box_key(tui_keys.Draft(screen.draft, screen.cursor), key,
                                     multiline=mode in ("write", "vision_edit"),
                                     limit=LIMITS[mode])
    if not outcome:
        if (draft.text, draft.cursor) == (screen.draft, screen.cursor):
            return act(screen)
        return act(replace(screen, draft=draft.text, cursor=draft.cursor, notice=""))
    if mode == "other":
        question = screen.questions.questions[screen.questions.index]
        changes = {"other": draft.text}
        if draft.text.strip() and not question["multi_select"]:
            changes["selected"] = []
        return act(_input(_choice(screen, **changes), "questions", ""))
    if outcome == "close":
        kept = {"write": "kept", "vision_edit": "vision_draft"}.get(mode)
        changes = {kept: draft.text} if kept else {}
        return act(_mode(screen, "goals", draft="", cursor=0, **changes))
    if mode == "write":
        return act(screen, _owner, body=draft.text)
    if mode == "vision_edit":
        return act(screen, _save_vision)
    if mode == "filter":
        return act(_mode(screen, "goals", query=draft.text.strip(), draft="", cursor=0))
    if not draft.text.isascii() or not draft.text.isdecimal() or int(draft.text) < 1:
        return act(replace(screen, notice="Enter a positive whole number."))
    return act(screen, _move, screen.move_target, {"to": int(draft.text)}, None)


def _scroll_offset(offset, key, maximum, page):
    if key in ("home", "end"):
        return 0 if key == "home" else maximum
    step = {"pgup": -page, "pgdn": page}.get(key, -1 if key in UP else 1)
    return max(0, min(maximum, offset + step))


def _question_key(screen, key, act):
    form = screen.questions
    question = form.questions[form.index]
    choice = form.choices[form.index]
    if key == "o":
        return act(_input(screen, "other", choice["other"]))
    if key in ("1", "2", "3", "4") and int(key) <= len(question["options"]):
        label = question["options"][int(key) - 1]["label"]
        if not question["multi_select"]:
            return act(_choice(screen, selected=[label], other=""))
        picked = choice["selected"]
        return act(_choice(screen, selected=[x for x in picked if x != label]
                           if label in picked else [*picked, label]))
    if key == "left" and form.index:
        return act(_mode(screen, "questions", questions=replace(form, index=form.index - 1)))
    if key == "enter":
        if not choice["selected"] and not choice["other"].strip():
            return act(replace(screen, notice="Pick an option or enter Other."))
        if form.index + 1 == len(form.questions):
            return act(screen, _send_answers)
        return act(_mode(screen, "questions", questions=replace(form, index=form.index + 1)))
    return act(screen)


def _dialogue_offset(screen, key, width, height):
    room = height - 4 - _dialogue_footer_height(screen, width, height)
    page = max(1, room - len(_notice_rows(screen, width - 4, room + 2)))
    maximum = max(0, len(_dialogue_rows(screen, width - 4)) - page)
    # Offset from the newest message so opening always begins at the latest turn.
    start = maximum - min(maximum, screen.offset)
    return maximum - _scroll_offset(start, key, maximum, page)


def _move_key(screen, key, act):
    if key in MOVES:
        name, value = MOVES[key]
        return act(_mode(screen, "goals"), _move, screen.move_target, {name: value}, None)
    if key == "n":
        return act(_input(screen, "position", ""))
    if key == "esc":
        return act(_mode(screen, "goals"))
    return act(screen)


def handle_key(state, key, width=80, height=24):
    screen = state.roadmap
    if screen is None:
        return None

    def act(updated, effect=None, *args, sheet=state.sheet, **kwargs):
        changed = (replace(state, roadmap=updated, sheet=sheet)
                   if updated is not screen or sheet != state.sheet else state)
        action = (partial(_effect, partial(effect, *args, **kwargs)),) if effect else ()
        return changed, action

    mode = screen.mode
    if mode in LIMITS:
        return _input_key(screen, key, act)
    if mode == "confirm":
        if key in ("esc", "n"):
            return act(replace(_mode(screen, "goals", confirm=()), notice="Cancelled."))
        if key == "y":
            kind, *args = screen.confirm
            if kind == "move":
                return act(screen, _move, *args)
            return act(_mode(screen, "goals", confirm=()), _goal_effect, kind, *args)
    if mode == "move":
        return _move_key(screen, key, act)
    if mode == "questions" and key not in SCROLL:
        if key == "esc":
            return act(_mode(screen, "dialogue", questions=None))
        return _question_key(screen, key, act)

    sheet = state.sheet is not None and state.sheet.screen == "r"
    if sheet and key in SCROLL:
        _, _, w, h = frame.sheet_geometry(width, height)
        room = max(1, h - 2)
        maximum = max(0, len(_goal_detail(_sheet_goal(state), w - 4)) - room)
        offset = _scroll_offset(state.sheet.offset, key, maximum, room)
        return act(screen, sheet=replace(state.sheet, offset=offset))
    if mode in ("confirm", "questions", "vision") and key in SCROLL:
        room = _panel_room(screen, width, height - 2)
        maximum = max(0, len(_panel_rows(screen, width - 4)) - room)
        return act(replace(screen, offset=_scroll_offset(screen.offset, key, maximum, room)))
    if mode in ("confirm", "questions"):
        return act(screen)
    if key == "esc":
        if sheet or mode != "goals" or screen.dialogue_focus:
            return act(_mode(screen, "goals", dialogue_focus=False), sheet=None)
        if screen.query or screen.notice:
            return act(replace(screen, query="", notice=""))
    if key == "d":
        return act(_mode(screen, "goals" if mode == "dialogue" else "dialogue"), sheet=None)
    if key == "w":
        return act(_input(screen, "write", screen.kept), sheet=None)
    if key == "f":
        return act(_start_questions(screen), sheet=None)
    if key == "s":
        return act(_mode(screen, "dialogue"), _owner, sheet=None)
    if key == "v":
        return act(_mode(screen, "vision"), sheet=None)
    if key == "e":
        base = _vision_version(screen.view)
        text = screen.vision_draft if base == screen.vision_base else None
        return act(replace(_input(screen, "vision_edit", base[0] if text is None else text),
                           vision_base=base), sheet=None)

    if mode == "dialogue" and key in SCROLL:
        return act(replace(screen, offset=_dialogue_offset(screen, key, width, height)))
    if mode != "goals":
        return None
    if key == "/":
        return act(_input(screen, "filter", screen.query), sheet=None)
    if key == "h":
        return act(_mode(screen, "goals", lane="removed", dialogue_focus=False), sheet=None)
    if key == "z":
        return act(screen, _undo, sheet=None)
    if not sheet:
        if key in ("left", "right", "tab"):
            return act(_change_lane(screen, key))
        if screen.dialogue_focus:
            if key == "enter":
                return act(_mode(screen, "dialogue"))
            return None

    goals = _goals(screen, screen.lane)
    index = _index(screen, screen.lane, goals)
    goal = _sheet_goal(state) if sheet else goals[index] if goals else None
    if goal is None:
        return None
    if key in SCROLL:
        i = _scroll_offset(index, key, len(goals) - 1, 4)
        return act(_focus(replace(screen, notice=""), screen.lane, goals[i]["id"]))
    if key == "enter" and not sheet:
        return act(screen, sheet=frame.Sheet("r", "goal", str(goal["id"])))
    if key == "m" and goal["state"] != "removed":
        return act(_mode(screen, "move", move_target=goal["id"]), sheet=None)
    if key in GOAL_ACTIONS:
        if ((key == "p" and goal["state"] == "proposed") or
                (key == "x" and goal["state"] in ("proposed", "approved"))):
            return act(_mode(screen, "confirm", confirm=(key, goal)), sheet=None)
        if key == "p" and goal["state"] == "approved":
            return act(replace(screen, notice="This goal is already approved."), sheet=None)
        return act(screen, _goal_effect, key, goal, sheet=None)
    return None


def _change_lane(screen, key):
    lanes = (*STATES, "dialogue")
    index = len(STATES) if screen.dialogue_focus else STATES.index(screen.lane)
    step = -1 if key == "left" else 1
    if key == "tab":
        target = lanes[(index + step) % len(lanes)]
    else:
        target = STATES[max(0, min(len(STATES) - 1, index + step))]
    return _mode(screen, "goals", lane=screen.lane if target == "dialogue" else target,
                 dialogue_focus=target == "dialogue")


def _wrap_cells(cells, width):
    start = 0
    if not cells:
        yield ()
    while start < len(cells):
        end, columns, space = start, 0, start
        while end < len(cells) and columns + cells[end].width <= width:
            cell = cells[end]
            if cell.text == " ":
                space = end
            columns += cell.width
            end += 1
        if end < len(cells) and space > start and cells[end].text != " ":
            end = space
        yield frame.merge(cells[start:end])
        start = end + (end < len(cells) and cells[end].text == " ")


def _wrap(text, width, style="plain"):
    """Wrap at spaces or cell boundaries, keeping paragraphs and wide cells."""
    if width < 2:
        return
    for paragraph in frame.ESCAPE.sub("", text).split("\n"):
        yield from _wrap_cells(frame.line(paragraph, 2 * len(paragraph), style), width)


def _pm_goal(goal):
    if goal["state"] != "approved":
        return ""
    ack = goal["pm_ack"]
    if not ack:
        return "Not seen by the PM yet"
    words = "PM saw it"
    if goal["pm_waiting"]:
        words += ", not planned yet"
    return words + (f": {ack['note']}" if ack["note"] else "")


def _pm_order(screen):
    order = screen.view["pm_order"]
    if not order:
        return ""
    if order["state"] == "waiting":
        return "The PM hasn't seen the new order yet"
    ack = order["pm_ack"]
    if ack and screen.sprints.get(ack["next_sprint"]) != "closed":
        return "The PM saw the new order" + (f" ({ack['note']})" if ack["note"] else "")
    return ""


def _sprint(goal):
    sprint = goal["sprint"]
    return (f"{sprint_label(sprint)} ({goal['sprint_status'] or 'deleted'})"
            if sprint else "")


def _goal_card(goal, width, selected, compact, wide):
    title = f"#{goal['id']} {goal['title']}"
    prefix = frame.row(("›" if selected else " ", "bold"), " ")
    lines = [prefix + frame.fit(title, width - 2)]
    if wide and frame.width_of(title) > width - 2:
        first, *rest = _wrap(title, width - 4)
        lines = [prefix + first, frame.row("    ") + frame.fit(
            " ".join(run.text for row in rest for run in row), width - 4)]
    if selected:
        lines = [frame.restyle(frame.pad(value, width), *frame.SELECTED) for value in lines]
    if compact:
        return lines
    lines.extend(frame.row("    ", value)
                 for value in _wrap(goal["goal"], width - 4) if goal["goal"])
    meta = _pm_goal(goal) or _sprint(goal)
    if meta:
        tone = "done" if goal.get("pm_ack") else "dim"
        lines.append(frame.row("    ", frame.fit(meta, width - 4, tone)))
    keys = GOAL_KEYS[goal["state"]]
    if goal["state"] in ("proposed", "removed"):
        lines.append(frame.row("    ", (" · ".join(f"{k} {KEYS[k].bar}" for k in keys), "you")))
    return lines


def _lane_rows(screen, lane, width, room, compact=False, wide=False):
    goals = _goals(screen, lane)
    if not goals:
        return [frame.row(("No matching goals." if screen.query else "No goals.", "dim"))]
    index = _index(screen, lane, goals)
    focused = lane == screen.lane and not screen.dialogue_focus
    def card(i):
        return _goal_card(goals[i], width, focused and i == index, compact, wide)

    # If you reach a card past the bottom, scroll by whole cards until its
    # first row is visible. A long card's full text is in the goal sheet.
    rows = card(index)
    gap = [] if compact else [()]
    start = index
    while start and len(rows) < room:
        previous = card(start - 1)
        if len(previous) + len(gap) + len(rows) > room:
            break
        rows = previous + gap + rows
        start -= 1
    for i in range(index + 1, len(goals)):
        if len(rows) + len(gap) >= room:
            break
        rows.extend(gap + card(i))
    return rows[:room]


def _message_lines(message):
    data = message["data"] or {}
    if message["kind"] == "questions":
        return ["Asks: " + q["question"] + "  (" +
                " / ".join(option["label"] for option in q["options"]) + ")"
                for q in data["questions"]]
    if message["kind"] == "answers":
        return ["Answered: " + "; ".join(a["selected"] +
                (["Other: " + a["other"]] if a["other"] else []))
                for a in data["answers"]]
    return [message["body"]]


def _dialogue_rows(screen, width, latest=False):
    rows = []
    if screen.view["run"]["error"] and not latest:
        rows.extend(_wrap(screen.view["run"]["error"], width, "danger"))
        rows.append(())
    messages = screen.view["messages"]
    if not messages:
        return [*rows, frame.row(("No messages yet.", "dim"))]
    pending = screen.view["questions"]
    for message in messages[-1:] if latest else messages:
        if rows and rows[-1]:
            rows.append(())
        name = "You" if message["author"] == roadmap.YOU else "Product owner"
        style = "you bold" if pending and pending["message"] == message["id"] else "bold"
        rows.append(frame.row((name, style)))
        for text in _message_lines(message):
            rows.extend(frame.row("  ", value) for value in _wrap(text, width - 2))
    return rows


def _dialogue_title(screen):
    run = screen.view["run"]
    tone = {"idle": "dim", "running": "live", "failed": "danger"}[run["state"]]
    queued = " · your turn is queued" if run["queued"] else ""
    return frame.row(("Product owner", "bold"), " · ", (run["state"], tone), queued)


def _dialogue_footer_height(screen, width, height):
    if width >= frame.WIDE and height >= 20:
        return 5
    if width < frame.WIDE and height >= 20 and screen.mode != "dialogue":
        return 1
    return 0


def _dialogue(screen, width, height, window_width, window_height, preview=False):
    footer = []
    footer_height = _dialogue_footer_height(screen, window_width, window_height)
    if footer_height == 5:
        hint = frame.row(("Draft kept. Press w to continue." if screen.kept
                          else "Write to the product owner…", "dim"))
        footer = frame.box(width - 4, 5, [hint, "",
                           frame.row(("Enter", frame.KEY), " Send · ",
                                     ("Ctrl+O", frame.KEY), " New line")], title="Write")
    elif footer_height == 1:
        footer = [frame.row(("w", frame.KEY), " Write  ", ("f", frame.KEY), " Answer  ",
                            ("d", frame.KEY), " Open the dialogue")]
    focused = screen.dialogue_focus and preview
    room = height - 2 - len(footer)
    visible = _dialogue_rows(screen, width - 4, latest=preview and width == window_width)
    notice = [] if preview else _notice_rows(screen, width - 4, room + 2)
    offset = min(screen.offset if not preview else 0,
                 max(0, len(visible) - room + len(notice)))
    start = (0 if preview and width == window_width else
             max(0, len(visible) - room + len(notice) - offset))
    content = visible[start:start + room - len(notice)] + notice
    content += [()] * (room - len(content))
    return frame.box(width, height, [*content, *footer], title=_dialogue_title(screen),
                     note="d Open" if footer_height == 1 else "s Start or retry",
                     double=focused, style_name="bold" if focused else "plain")


def _summary(screen, width, room):
    vision = "Vision: " + (screen.view["vision"] or "No vision yet.")
    rows = list(_wrap(vision, width - 2))
    limit = 1 if width >= frame.WIDE or room < 18 else 2
    if len(rows) > limit:
        rows[limit - 1] = frame.row(rows[limit - 1], ("…", "dim"))
    out = [frame.row(" ", line) for line in rows[:limit]]
    if screen.query:
        out.append(frame.row(" Filter: ", screen.query, "  Esc Clear"))
    notices = [line for text in (screen.notice, _pm_order(screen)) if text
               for line in _wrap(text, width - 2, "bold")]
    out.extend(frame.row(" ", line) for line in notices[:max(1, min(4, room // 4))])
    return out


def _overview(screen, width, height):
    summary = _summary(screen, width, height)
    if width < frame.WIDE and height < 18 and screen.view["questions"]:
        # Below 20 rows the drawer goes; what waits in it stays one line.
        summary.append(frame.fit(frame.row(" ", ("◉ The product owner asks you", "you bold"),
                                           "  ", ("f", frame.KEY), " Answer"), width))
    room = height - len(summary)
    if width >= frame.WIDE:
        # Give the dialogue a little more room for wrapping than the columns.
        lane_width = width * 24 // 100
        dialogue_width = width - 3 * lane_width
        lanes = ("proposed", "approved", "removed" if screen.lane == "removed" else "planned")
        columns = []
        for lane in lanes:
            focused = lane == screen.lane and not screen.dialogue_focus
            count = len(_goals(screen, lane))
            cards = _lane_rows(screen, lane, lane_width - 2, room - 2, wide=True)
            columns.append(frame.box(lane_width, room, cards, pad_x=0,
                                     title=f"{lane.title()} {count}", double=focused,
                                     style_name="bold" if focused else "plain",
                                     title_style="bold"))
        columns.append(_dialogue(screen, dialogue_width, room, width, height + 2,
                                 preview=True))
        return [*summary, *(frame.row(*parts) for parts in zip(*columns))]
    tabs = [(lane.title(), len(_goals(screen, lane))) for lane in STATES]
    tab_width = min(39, width) if width < 60 else width
    tab_bar = frame.lane_tabs(tab_width, tabs, STATES.index(screen.lane))
    drawer = 6 if height >= 18 else 0
    room -= drawer + 1
    cards = _lane_rows(screen, screen.lane, width - 2, room, compact=width < 80)
    rows = [*summary, tab_bar, *(frame.row(" ", card) for card in cards)]
    rows += [()] * (room - len(cards))
    if drawer:
        rows.extend(_dialogue(screen, width, drawer, width, height + 2, preview=True))
    return rows


def _goal_detail(goal, width):
    if goal is None:
        return [frame.row("This goal is no longer available.")]
    details = [*_wrap(f"#{goal['id']} {goal['title']}", width, "bold"),
               frame.row((goal["state"].title(), "dim"))]
    for text in (_sprint(goal), _pm_goal(goal)):
        if text:
            details += list(_wrap(text, width, "dim"))
    for label, field in (("Goal", "goal"), ("Rationale", "rationale")):
        if goal[field]:
            details += [(), frame.rule(width, label), *_wrap(goal[field], width)]
    return details


def _confirm_content(screen):
    kind, *args = screen.confirm
    if kind == "move":
        preview = args[-1]
        return [
            *(f"Warning: {w['text']}" for w in preview["warnings"]),
            f'Move "{preview["item"]["title"]}" to position {preview["to"]}?',
            *(p["text"] for p in preview["pairs"]),
            *(["Next sprint " + sprint_label(preview["next_sprint"])]
              if preview["next_sprint"] and
              preview["next_sprint"] != preview["next_sprint_before"] else []),
        ]
    verb = GOAL_ACTIONS[kind][0].capitalize()
    text = ("The PM can now plan this goal." if kind == "p" else
            "It leaves the roadmap and is kept in Removed goals.")
    return [f'{verb} "{args[0]["title"]}"?', text]


def _question_content(screen):
    form = screen.questions
    question = form.questions[form.index]
    choice = form.choices[form.index]
    lines = [f"Question {form.index + 1} of {len(form.questions)} · {question['header']}",
             question["question"],
             "Pick any that apply." if question["multi_select"] else "Pick one."]
    for i, option in enumerate(question["options"], 1):
        checked = "x" if option["label"] in choice["selected"] else " "
        text = option["label"]
        if option["description"]:
            text += " — " + option["description"]
        lines.append(f"  [{checked}] {i} {text}")
    lines.append("  Other" + (" — " + choice["other"] if choice["other"] else ""))
    return lines


TITLES = {"confirm": "Confirm", "move": "Move goal", "questions": "Product owner asks",
          "vision": "Vision", "vision_edit": "Edit vision", "write": "Write to the product owner",
          "other": "Other answer", "position": "Move to position",
          "filter": "Filter goals by title or #id"}


def _panel_rows(screen, width):
    mode = screen.mode
    if mode == "confirm":
        content = _confirm_content(screen)
    elif mode == "questions":
        content = _question_content(screen)
    elif mode == "move":
        content = ["Move the selected goal", "u Up   d Down", "t Top   n Position"]
    else:
        content = [screen.view["vision"] or "No vision yet."]
    return [line for text in content for line in _wrap(text, width)]


def _notice_rows(screen, width, height):
    if not screen.notice:
        return []
    return list(_wrap(screen.notice, width, "bold"))[:max(1, (height - 2) // 2)]


def _panel_room(screen, width, height):
    return max(1, height - 2 - len(_notice_rows(screen, width - 4, height)))


def _draft_rows(screen, width, room):
    before = screen.draft[:screen.cursor].split("\n")
    after = screen.draft[screen.cursor:].split("\n")
    left, right = before.pop(), after.pop(0)
    caret = frame.line(left, 2 * len(left)) + frame.row(("│", "cursor"))
    caret += frame.line(right, 2 * len(right))
    rows = [value for line in before for value in _wrap(line, width)]
    rows.extend(_wrap_cells(caret, width))
    cursor_row = next(i for i, value in enumerate(rows)
                      if any(run.style == "cursor" for run in value))
    rows.extend(value for line in after for value in _wrap(line, width))
    start = min(cursor_row, max(0, len(rows) - room))
    return rows[start:start + room]


def render(state, width, height, theme=None):
    screen = state.roadmap
    if screen is None:
        return None
    if screen.mode == "goals":
        return _overview(screen, width, height)
    if screen.mode == "dialogue":
        return _dialogue(screen, width, height, width, height + 2)
    room = _panel_room(screen, width, height)
    notice = _notice_rows(screen, width - 4, height)
    if screen.mode in LIMITS:
        rows = _draft_rows(screen, width - 4, room)
    else:
        content = _panel_rows(screen, width - 4)
        start = min(screen.offset, max(0, len(content) - room))
        rows = content[start:start + room]
    return frame.box(width, height, [*rows, *notice], title=TITLES[screen.mode],
                     double=True, style_name="bold")


def render_sheet(state, width, height, theme):
    content = _goal_detail(_sheet_goal(state), width - 4)
    room = height - 2
    start = min(state.sheet.offset, max(0, len(content) - room))
    note = f"Lines {start + 1}-{start + room} of {len(content)}" if len(content) > room else ""
    return frame.box(width, height, content[start:start + room], title="Goal",
                     note=note, double=True, style_name="bold")


def key_bar(state, width):
    screen = state.roadmap
    if screen is None:
        return ()
    mode = screen.mode
    if mode in LIMITS:
        send = {"vision_edit": "Save", "position": "Move", "other": "Keep answer",
                "filter": "Filter"}.get(mode, "Send")
        # Esc keeps a message or the vision being written, keeps an Other
        # answer, and drops a filter or a position (as Ask's filter does).
        keep = {"write": "Keep the draft", "vision_edit": "Keep the draft",
                "other": "Back"}.get(mode, "Cancel")
        keys = [_key("Enter", send), _key("Esc", keep)]
        if mode in ("write", "vision_edit"):
            keys.insert(1, _key("Ctrl+O", rank=3))
        return keys
    if mode == "confirm":
        kind = screen.confirm[0]
        verb = "Move anyway" if kind == "move" else GOAL_ACTIONS[kind][0].capitalize()
        return [_key("y", verb), _key("Esc", "Cancel"), _key("↑↓", "Scroll")]
    if mode == "questions":
        form = screen.questions
        count = len(form.questions[form.index]["options"])
        choose = (f"1-{count}" if count > 1 else "1", KEYS["1-4"].bar)  # as Ask shows it
        return [choose, _key("o"), _key("Enter", "Next or send"),
                _key("Esc", rank=0), _key("←"), _key("↑↓", "Scroll")]
    if mode == "move":
        return [_key("u d"), _key("t"), _key("n", "Position"), _key("Esc", "Cancel", 0)]
    if mode == "dialogue":
        return [_key("↑↓", "Scroll"), *map(_key, DIALOGUE_KEYS), _key("Esc", rank=0)]
    if screen.dialogue_focus:
        return [_key("Tab"), _key("Enter"), *map(_key, DIALOGUE_KEYS), _key("d")]
    if mode == "vision":
        return [_key("↑↓", "Scroll"), _key("e"), _key("Esc", rank=0)]
    if state.sheet is not None and state.sheet.screen == "r":
        goal = _sheet_goal(state)
        actions = GOAL_KEYS[goal["state"]] if goal else ()
        return [_key("↑↓", "Scroll"), *map(_key, actions), _key("Esc", "Close", 0)]
    if width >= frame.WIDE:
        names = ["←→", "↑↓", "Enter", "p", "u", "x", "m", "z", "w", "f", "e", "h"]
        if screen.lane == "removed":
            names[3:7] = ["R"]  # a removed goal is restored, not moved
        return [_key("←→", "Column"), *map(_key, names[1:])]
    actions = list(GOAL_KEYS[screen.lane])
    move = [] if screen.lane == "removed" else ["m"]
    return [*map(_key, ["←→", "↑↓", *actions, *move, "w", "d"]),
            _key("Enter", rank=6 if screen.lane != "proposed" else 10)]


def badge(state):
    if state.roadmap is None:
        return 0
    view = state.roadmap.view
    return view["counts"]["proposed"] + bool(view["questions"])


HELP = frame.help_rows(KEYS)


def modal(state):
    return state.roadmap is not None and (
        state.roadmap.mode in LIMITS or state.roadmap.mode in ("confirm", "questions", "move"))


def _refresh(conn, state):
    # Off the Roadmap the poll only follows the store, for the tab's badge;
    # settling the product owner's run waits until the Roadmap is on show.
    return refresh(conn, state, settle=state.screen == "r")


SCREEN = frame.Screen(
    key="r", name="Roadmap", render=render,
    handle_key=handle_key, refresh=_refresh, modal=modal, key_bar=key_bar,
    badge=badge, help=HELP, render_sheet=render_sheet)
