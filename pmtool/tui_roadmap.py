"""Read, act on and render the terminal Roadmap."""

from dataclasses import dataclass, replace
from functools import partial
from sqlite3 import OperationalError

from pmtool import db, roadmap, roadmap_cli, roadmap_order
from pmtool import roadmap_run, text_mask, tui_frame, tui_keys
from pmtool.sprint_label import sprint_label


UP = ("up", "k")
DOWN = ("down", "j")
ENTER = ("enter",)
KEY_LEFT = "left"
KEY_RIGHT = "right"
KEY_HOME = "home"
ESC = "esc"
LIMITS = {"write": 16000, "position": 8, "other": 1000}
MOVES = {"u": ("by_step", -1), "d": ("by_step", 1), "t": ("top", True)}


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
    selected: int | None = None
    mode: str = "goals"
    offset: int = 0
    message: int | None = None  # None follows the newest message
    notice: str = ""
    draft: str = ""
    kept: str = ""  # the message to the product owner, while out of its box
    questions: Questions | None = None
    confirm: tuple = ()
    last_move: int | None = None
    move_target: int | None = None


def _goals(screen):
    return [item for item in screen.view["items"] if item["state"] != "removed"]


def _index(screen, goals):
    return next((i for i, goal in enumerate(goals)
                 if goal["id"] == screen.selected), 0)


def _selected(screen):
    goals = _goals(screen)
    return goals[_index(screen, goals)] if goals else None


def refresh(conn, state):
    screen = state.roadmap
    project = state.project
    # Settling can resume a queued turn. Like the board, do it outside
    # the read transaction and only when the user is looking at Roadmap.
    run = roadmap_run.state(conn, project, hint=state.repo_hint)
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
    if (screen and screen.mode == "dialogue" and screen.message is None
            and view["messages"] != screen.view["messages"]):
        screen = replace(screen, offset=0)
    updated = (Screen(event, view, sprints) if screen is None else
               replace(screen, event=event, view=view, sprints=sprints))
    goals = _goals(updated)
    if not any(goal["id"] == updated.selected for goal in goals):
        index = _index(screen, _goals(screen)) if screen else 0
        selected = goals[min(index, len(goals) - 1)]["id"] if goals else None
        updated = replace(updated, selected=selected)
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


def _goal_effect(kind, shown, conn, state, screen):
    with db.write_tx(conn):
        goal = roadmap.get_item(conn, state.project, shown["id"])
        if any(goal[k] != shown[k] for k in ("state", "title", "goal", "rationale", "approved_at")):
            return replace(
                _mode(screen, "goals", confirm=()),
                notice="The goal changed. Review it before trying again.")
        if kind == "approve":
            roadmap.approve(conn, state.project, [goal["id"]], by=roadmap.YOU)
            notice = "Approved. The PM can now plan this goal."
        else:
            roadmap.remove_item(conn, state.project, goal["id"], by=roadmap.YOU)
            notice = "Removed from the roadmap."
    return replace(_mode(screen, "goals", confirm=()), notice=notice)


def _move(iid, where, confirmed, conn, state, screen):
    with db.write_tx(conn):
        args = (conn, state.project, iid)
        preview = roadmap_order.move(*args, by=roadmap.YOU, dry_run=True, **where)
        if not preview["changed"]:
            return replace(_mode(screen, "goals", confirm=()),
                           notice="The goal is already there.")
        # A changed order or changed dependencies require a fresh review.
        if preview["warnings"] and preview != confirmed:
            return _mode(screen, "confirm", confirm=("move", iid, where, preview))
        moved = roadmap_order.move(*args, by=roadmap.YOU, **where)
    return replace(_mode(screen, "goals", confirm=(), last_move=moved["event"]),
                   notice=f"Moved to position {moved['to']}.")


def _undo(conn, state, screen):
    move = roadmap_order.undo(conn, state.project, event=screen.last_move,
                              by=roadmap.YOU)
    return replace(screen, selected=move["item"]["id"], last_move=move["event"],
                   notice="Put back the order from before the move.")


def _owner(conn, state, screen, **kwargs):
    run = roadmap_run.run(conn, state.project, hint=state.repo_hint,
                          writer=text_mask.USER, **kwargs)
    notice = ("Your turn is queued." if run["queued"] else
              "Sent to the product owner." if kwargs else "")
    return replace(_mode(screen, "dialogue", draft="", questions=None,
                         message=None), notice=notice)


def _send_answers(conn, state, screen):
    form = screen.questions
    pending = roadmap.pending_questions(roadmap.list_messages(conn, state.project))
    if pending is None or pending["message"] != form.message:
        return replace(_mode(screen, "dialogue", questions=None, message=None),
                       notice="The questions changed. Open the current round with f.")
    return _owner(conn, state, screen, answers=list(form.choices))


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


def _scroll(screen, key):
    if key in UP or key in DOWN:
        return replace(screen, offset=max(0, screen.offset + (-1 if key in UP else 1)))
    if key == KEY_HOME:
        return replace(screen, offset=0)
    return screen


def _edit(screen, key):
    typed = tui_keys.Draft(screen.draft, len(screen.draft))
    draft = typed.edit(key, multiline=screen.mode == "write", limit=LIMITS[screen.mode])
    if draft.text == typed.text:
        return screen
    return replace(screen, draft=draft.text, notice="")


def _input_key(screen, key, act):
    if key == ESC:
        if screen.mode == "write":  # leave the box, keep the draft
            return act(_mode(screen, "goals", draft="", kept=screen.draft))
        if screen.mode == "other":  # keep your words, as Enter does
            return _input_key(screen, "enter", act)
        return act(_mode(screen, "goals", draft=""))
    if key not in ENTER:
        return act(_edit(screen, key))
    if screen.mode == "write":
        return act(screen, _owner, body=screen.draft)
    if screen.mode == "position":
        if not screen.draft.isascii() or not screen.draft.isdecimal() or int(screen.draft) < 1:
            return act(replace(screen, notice="Enter a positive whole number."))
        return act(screen, _move, screen.move_target, {"to": int(screen.draft)}, None)
    question = screen.questions.questions[screen.questions.index]
    changes = {"other": screen.draft}
    if screen.draft.strip() and not question["multi_select"]:
        changes["selected"] = []
    return act(_mode(_choice(screen, **changes), "questions", draft=""))


def _question_key(screen, key, act):
    form = screen.questions
    question = form.questions[form.index]
    choice = form.choices[form.index]
    if key == "o":
        return act(_mode(screen, "other", draft=choice["other"]))
    if key in ("1", "2", "3", "4") and int(key) <= len(question["options"]):
        label = question["options"][int(key) - 1]["label"]
        if not question["multi_select"]:
            return act(_choice(screen, selected=[label], other=""))
        picked = choice["selected"]
        return act(_choice(screen, selected=[x for x in picked if x != label]
                           if label in picked else [*picked, label]))
    if key == KEY_LEFT and form.index:
        return act(_mode(screen, "questions", questions=replace(form, index=form.index - 1)))
    if key in ENTER:
        if not choice["selected"] and not choice["other"].strip():
            return act(replace(screen, notice="Pick an option or enter Other."))
        if form.index + 1 == len(form.questions):
            return act(screen, _send_answers)
        return act(_mode(screen, "questions", questions=replace(form, index=form.index + 1)))
    return act(_scroll(screen, key))


def handle_key(state, key, width=80, height=24):
    """Handle Roadmap keys, or return None to let the shell handle the key."""
    screen = state.roadmap
    if screen is None:
        return None

    def act(updated, effect=None, *args, **kwargs):
        changed = replace(state, roadmap=updated) if updated is not screen else state
        action = (partial(_effect, partial(effect, *args, **kwargs)),) if effect else ()
        return changed, action

    # Text fields and decision prompts own all their keys until dismissed.
    if screen.mode in ("write", "position", "other"):
        return _input_key(screen, key, act)
    if screen.mode == "confirm":
        if key == ESC or key == "n":
            return act(replace(_mode(screen, "goals", confirm=()), notice="Cancelled."))
        if key == "y":
            kind, *args = screen.confirm
            if kind == "move":
                return act(screen, _move, *args)
            return act(_mode(screen, "goals", confirm=()), _goal_effect, kind, *args)
        return act(_scroll(screen, key))
    if screen.mode == "questions":
        if key == ESC:
            return act(_mode(screen, "goals", questions=None))
        return _question_key(screen, key, act)
    if screen.mode == "move":
        if key in MOVES:
            name, value = MOVES[key]
            return act(_mode(screen, "goals"), _move, screen.move_target, {name: value}, None)
        if key == "n":
            return act(_mode(screen, "position", draft=""))
        if key == ESC:
            return act(_mode(screen, "goals"))
        return act(screen)
    if screen.mode != "goals" and key == ESC:
        return act(_mode(screen, "goals"))
    if key == "v":
        return act(_mode(screen, "vision"))
    if key == "d":
        return act(_mode(screen, "dialogue", message=None))
    if key == "w":
        return act(_mode(screen, "write", draft=screen.kept, kept=""))
    if key == "f":
        return act(_start_questions(screen))
    if key == "s":
        return act(screen, _owner)
    if screen.mode == "dialogue" and key in (KEY_LEFT, KEY_RIGHT):
        messages = screen.view["messages"]
        if messages:
            i = next((i for i, m in enumerate(messages) if m["id"] == screen.message),
                     len(messages) - 1)
            i = max(0, min(len(messages) - 1, i + (-1 if key == KEY_LEFT else 1)))
            return act(_mode(screen, "dialogue",
                             message=messages[i]["id"] if i < len(messages) - 1 else None))
    if screen.mode != "goals":
        if key in (*UP, *DOWN, KEY_HOME):
            return act(_scroll(screen, key))
        return None
    if key == "z":
        return act(screen, _undo)
    if key == "h":
        return act(_mode(screen, "removed"))
    goals = _goals(screen)
    if not goals:
        return None
    index = _index(screen, goals)
    goal = goals[index]
    if key in (*UP, *DOWN):
        i = max(0, min(len(goals) - 1, index + (-1 if key in UP else 1)))
        return act(replace(screen, selected=goals[i]["id"], notice=""))
    if key in ENTER:
        return act(_mode(screen, "goal"))
    if key == "m":
        return act(_mode(screen, "move", move_target=goal["id"]))
    if key == "p" and goal["state"] == "proposed":
        return act(_mode(screen, "confirm", confirm=("approve", goal)))
    if key == "x" and goal["state"] in ("proposed", "approved"):
        return act(_mode(screen, "confirm", confirm=("remove", goal)))
    if key in ("p", "x"):
        return act(replace(screen, notice="Only proposed goals can be approved." if key == "p"
                           else "Only proposed or approved goals can be removed."))
    return None


def _pm_goal(goal):
    if goal["state"] != "approved":
        return ""
    ack = goal["pm_ack"]
    if not ack:
        return "Not seen by the PM yet"
    words = ("Seen by the PM, not planned yet" if goal["pm_waiting"]
             else "Seen by the PM")
    return words + (f" ({ack['note']})" if ack["note"] else "")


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


def _goal_row(goal):
    sprint = goal["sprint"]
    scheduled = (f" | {sprint_label(sprint)} ({goal['sprint_status'] or 'deleted'})"
                 if sprint else "")
    return f"{goal['position']}. #{goal['id']} [{goal['state']}] {goal['title']}{scheduled}"


def _confirm_content(screen):
    kind, *args = screen.confirm
    if kind == "move":
        preview = args[-1]
        return [
            *(f"Warning: {w['text']}" for w in preview["warnings"]),
            f"Move “{preview['item']['title']}” to position {preview['to']}?",
            *(p["text"] for p in preview["pairs"]),
            *(["Next sprint " + sprint_label(preview["next_sprint"])]
              if preview["next_sprint"] and
              preview["next_sprint"] != preview["next_sprint_before"] else []),
        ], ("n Cancel   y Move anyway",)
    goal = args[0]
    text = ("The PM can now plan this goal." if kind == "approve" else
            "It leaves the roadmap and is kept in Removed goals.")
    verb = kind.capitalize()
    return [f"{verb} “{goal['title']}”?", text], (f"n Cancel   y {verb}",)


def _dialogue_content(screen):
    messages = screen.view["messages"]
    index = next((i for i, m in enumerate(messages) if m["id"] == screen.message),
                 len(messages) - 1)
    run = screen.view["run"]
    status = {"idle": "Product owner", "running": "Product owner is working",
              "failed": "Product owner failed"}[run["state"]]
    if run["queued"]:
        status += " (your turn is queued)"
    lines = [status]
    if run["error"]:
        lines.append(run["error"])
    if messages:
        lines += [f"Message {index + 1} of {len(messages)}",
                  *roadmap_cli.fmt_message(messages[index])]
    else:
        lines.append("No messages yet.")
    if screen.view["questions"]:
        lines.append("The product owner has questions for you.")
    return lines


def _question_content(screen):
    form = screen.questions
    question = form.questions[form.index]
    choice = form.choices[form.index]
    lines = [f"Question {form.index + 1} of {len(form.questions)} | {question['header']}",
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


def _wrap(text, width, line, escape):
    # Strip whole control strings before splitting on newlines. Measure
    # through the shell's cell function, also used for clipping list rows.
    for paragraph in escape.sub("", text).split("\n"):
        cells = line(paragraph, 2 * len(paragraph))
        start = 0
        if not cells:
            yield ()
        while start < len(cells):
            end, columns, space = start, 0, start
            while end < len(cells) and columns + cells[end].width <= width:
                columns += cells[end].width
                if cells[end].text == " ":
                    space = end
                end += 1
            if end < len(cells) and space > start and cells[end].text != " ":
                yield cells[start:space]
                start = space + 1
            else:
                yield cells[start:end]
                start = end + (end < len(cells) and cells[end].text == " ")


def captures_shell_keys(screen):
    return screen.mode in ("write", "other", "position", "confirm", "questions", "move")


def render(state, width, room, theme=None):
    """The Roadmap's rows, or None before its first poll."""
    if state.roadmap is None:
        return None
    return render_screen(state.roadmap, width, room, tui_frame.line, tui_frame.ESCAPE)


def render_screen(screen, width, room, line, escape):
    """Return terminal rows without accessing the store or terminal."""
    mode = screen.mode
    notice = (list(_wrap(screen.notice, width, line, escape))[:2]
              if screen.notice else [])
    if mode == "goals":
        footer = ("↑↓ Select   Enter Goal   v Vision",
                  "p Approve   x Remove   m Move   z Undo",
                  "d Dialogue  w Write  f Answer  h Removed")
        if width < len(footer[-1]):
            footer = (*footer[:2], "d Thread  w Write  f Answer  h Removed")
        goals = _goals(screen)
        index = _index(screen, goals)
        pm = _pm_order(screen)
        above = [line(pm, width)] if pm else []
        goal = _selected(screen)
        mark = _pm_goal(goal) if goal else ""
        if mark:
            notice = notice[:1] + [line(mark, width)]
        slots = max(1, room - len(footer) - len(notice) - len(above))
        start = max(0, index - slots + 1)
        rows = [line(("> " if i == index else "  ") + _goal_row(g), width)
                for i, g in enumerate(goals[start:start + slots], start)]
        body = above + (rows or [line("No goals.", width)])
    else:
        if mode == "confirm":
            content, footer = _confirm_content(screen)
        elif mode == "move":
            content = ["Move the selected goal", "u Up   d Down", "t Top   n Position"]
            footer = ("Esc Cancel",)
        elif mode in ("position", "write", "other"):
            title = {"position": "Move to position", "write": "Write to the product owner",
                     "other": "Write your own answer"}[mode]
            verb = {"position": "Move", "write": "Send", "other": "Keep answer"}[mode]
            content = [title, "> " + screen.draft]
            footer = (f"Esc Cancel   Enter {verb}",)
            if mode == "write":
                footer = ("Ctrl+O New line", *footer)
        elif mode == "questions":
            content = _question_content(screen)
            footer = ("↑↓ Read   ← Previous   o Other",
                      "Esc Cancel   Enter Next or send")
        elif mode == "dialogue":
            content = _dialogue_content(screen)
            footer = ("↑↓ Read  ←→ Messages  Esc Goals",
                      "w Write   f Answer   s Start or retry")
        elif mode == "vision":
            content = ["Vision", screen.view["vision"] or "No vision yet."]
            footer = ("↑↓ Read   Home Top   Esc Goals",)
        elif mode == "removed":
            content = ["Removed goals", *(
                f"#{g['id']} [removed] {g['title']}" for g in screen.view["items"]
                if g["state"] == "removed")]
            if len(content) == 1:
                content.append("No removed goals.")
            footer = ("↑↓ Read   Home Top   Esc Goals",)
        else:
            goal = _selected(screen)
            content = ([_goal_row(goal), _pm_goal(goal), goal["goal"], goal["rationale"]]
                       if goal else ["No goals."])
            footer = ("↑↓ Read   Home Top   Esc Goals",)
        slots = room - len(notice) - len(footer)
        rows = [row for text in content if text for row in _wrap(text, width, line, escape)]
        if mode in ("position", "write", "other"):
            body = [rows[0], *rows[1:][-max(1, slots - 1):]]
        else:
            start = min(screen.offset, max(0, len(rows) - slots))
            body = rows[start:start + slots]
            if len(rows) > slots and mode == "confirm":
                footer = ("↑↓ Read   " + footer[0],)
    return (body + notice + [line(text, width) for text in footer])[:room]


def _refresh(conn, state):
    # Like the board, settle and read only while the user looks at it.
    return refresh(conn, state) if state.screen == "r" else state


SCREEN = tui_frame.Screen(
    key="r", name="Roadmap", empty="No goals.", render=render,
    handle_key=handle_key, refresh=_refresh,
    modal=lambda state: state.roadmap is not None and captures_shell_keys(state.roadmap))
