"""The terminal request list, conversation and editors."""

from dataclasses import dataclass, replace
from functools import partial

from pmtool import assistant, db, request_waiting, text_mask, tui_frame, tui_keys
from pmtool.tui_frame import ESCAPE as _ESCAPE, Run as Cell, line as _line
from pmtool.tui_keys import Draft, Paste


@dataclass(frozen=True)
class AnswerForm:
    pending: dict
    answers: tuple
    index: int = 0
    other: Draft | None = None

    @property
    def question(self):
        return self.pending["questions"][self.index]

    @property
    def answer(self):
        return self.answers[self.index]

    def set_answer(self, selected, other):
        answers = list(self.answers)
        answers[self.index] = {"selected": selected, "other": other}
        return replace(self, answers=tuple(answers), other=None)


@dataclass(frozen=True)
class AskState:
    rows: tuple = ()
    selected: int | None = None
    detail: dict | None = None
    opened: bool = False
    draft: Draft | None = None
    form: AnswerForm | None = None
    offset: int = 0
    notice: str = ""
    kept: Draft | None = None  # the request draft, while you are out of its box


def _age(minutes):
    return f"{minutes} min" if minutes else "<1 min"


def refresh(conn, state, hint):
    if state.screen != "a":
        return state
    ask = state.ask
    now = db.now()
    # Reconcile working requests even if the DB has no new event. The
    # wrapper can finish independently while the terminal is open.
    working = {}
    for row in state.snapshot.requests:
        if row["status"] == "working":
            try:
                working[row["id"]] = assistant.view(conn, state.project, row["id"],
                                                     hint=hint)
            except KeyError:  # deleted since the shell's snapshot
                continue
    with db.read_tx(conn):
        waiting = request_waiting.waiting_ids(conn, state.project)
        checked = request_waiting.last_pm_check(conn, state.project)
        rows = tuple((r["id"], r["body"], _status(r, waiting, checked, now,
                                                  working.get(r["id"])))
                     for r in state.snapshot.requests)
        ids = [rid for rid, _, _ in rows]
        selected = ask.selected if ask.selected in ids else (ids or [None])[0]
        opened = ask.opened and selected == ask.selected and selected is not None
        detail = None
        if opened:
            try:
                detail = working.get(selected) or assistant.view(
                    conn, state.project, selected, hint=hint, reconcile_first=False)
            except KeyError:  # deleted since the shell's snapshot
                opened = False
    form = ask.form
    notice = ask.notice
    if form is not None and (detail is None or detail["questions"] != form.pending):
        form = None
        notice = "The pending questions changed."
    updated = replace(ask, rows=rows, selected=selected, opened=opened,
                      detail=detail, form=form, notice=notice)
    return state if updated == ask else replace(state, ask=updated)


def _status(row, waiting, checked, now, view):
    since = waiting.get(row["id"])
    if since:
        age = _age(request_waiting.minutes_since(since, now))
        seen = "PM checked since" if checked and checked > since else "No PM check yet"
        return f"Waiting {age} | {seen}"
    if view and view["questions"]:
        return "Waiting on your answer"
    if row["status"] == "working":
        return "With the assistant"
    if row["reply"]:
        return "PM replied"
    if row["status"] == "declined":
        return "Closed"
    return "PM seen"


def composing(ask):
    return ask.draft is not None or ask.form is not None


def handle_key(state, key, width, height):
    """Return None to let the shell handle a key."""
    ask = state.ask
    viewport = (width, height)
    if key in ("ctrl+b", "ctrl+r"):
        screen = "b" if key == "ctrl+b" else "r"
        return replace(state, screen=screen), ()
    if composing(ask):
        updated, actions = _compose(ask, key, viewport)
    elif isinstance(key, Paste):
        return state, ()
    elif key == "n":
        updated, actions = replace(ask, draft=ask.kept or Draft(), kept=None, notice=""), ()
    elif ask.opened:
        updated, actions = _detail_key(ask, key, viewport), ()
    elif key in ("up", "down") and ask.rows:
        ids = [rid for rid, _, _ in ask.rows]
        index = ids.index(ask.selected)
        index = max(0, min(len(ids) - 1, index + (1 if key == "down" else -1)))
        updated, actions = replace(ask, selected=ids[index], notice=""), ()
    elif key == "enter" and ask.selected is not None:
        updated, actions = replace(ask, opened=True, offset=0, notice=""), ()
    else:
        return None
    if updated is None:
        return None
    return (state if updated == ask else replace(state, ask=updated)), actions


def _detail_key(ask, key, viewport):
    if key == "esc":
        return replace(ask, opened=False, detail=None, offset=0, notice="")
    if key == "e" and ask.detail and ask.detail["questions"]:
        pending = ask.detail["questions"]
        answers = tuple({"selected": [], "other": ""} for _ in pending["questions"])
        return replace(ask, form=AnswerForm(pending, answers), offset=0, notice="")
    if key in ("up", "down"):
        width, height = viewport
        room = height - 3 - len(_reading_help(ask)) - bool(ask.notice)
        if width < 40 or room < 1:
            return ask
        end = max(0, len(_reading_rows(ask, width - 1)) - room)
        offset = min(ask.offset, end) + (1 if key == "down" else -1)
        return replace(ask, offset=max(0, min(end, offset)))
    return None


def _compose(ask, key, viewport):
    if isinstance(key, Paste) and key.text is None:
        return replace(ask, notice="Paste is too long."), ()
    if ask.draft is not None:
        draft, outcome = tui_keys.box_key(ask.draft, key, multiline=True)
        if outcome == "close":
            return replace(ask, draft=None, kept=draft,
                           notice="Draft kept. Press n to go back to it."), ()
        if outcome == "send":
            return ask, (partial(_apply_action, "ask-send"),)
        return replace(ask, draft=draft), ()

    form = ask.form
    if form.other is not None:
        other, outcome = tui_keys.box_key(form.other, key, multiline=False)
        if outcome or key == "tab":
            selected = form.answer["selected"] if form.question["multi_select"] else []
            form = form.set_answer(selected, other.text)
        else:
            form = replace(form, other=other)
        return replace(ask, form=form), ()
    if key == "esc":
        return replace(ask, form=None, offset=0, notice="Answers canceled."), ()
    if key == "enter":
        return ask, (partial(_apply_action, "ask-answer"),)
    if key in ("left", "right"):
        index = form.index + (1 if key == "right" else -1)
        index = max(0, min(len(form.answers) - 1, index))
        return replace(ask, form=replace(form, index=index), offset=0, notice=""), ()
    if key in ("up", "down"):
        return _detail_key(ask, key, viewport), ()
    if key == "o":
        text = form.answer["other"]
        return replace(ask, form=replace(form, other=Draft(text, len(text))), notice=""), ()
    if key in ("1", "2", "3", "4") and int(key) <= len(form.question["options"]):
        label = form.question["options"][int(key) - 1]["label"]
        selected, other = form.answer["selected"], form.answer["other"]
        if form.question["multi_select"]:
            if label in selected:
                selected = [v for v in selected if v != label]
            else:
                selected = [*selected, label]
        else:
            selected, other = ([label] if label not in selected else []), ""
        return replace(ask, form=form.set_answer(selected, other), notice=""), ()
    return ask, ()


def _apply_action(action, conn, state):
    ask = state.ask
    hint = state.repo_hint
    try:
        if action == "ask-send":
            if not ask.draft.text.strip():
                raise ValueError("Write what you'd like the PM to do.")
            view = assistant.submit(conn, state.project, ask.draft.text,
                                    hint=hint, writer=text_mask.USER)
            rid = view["request"]["id"]
            ask = replace(ask, draft=None, selected=rid, opened=False,
                          detail=None, notice=f"Request #{rid} sent.")
        else:
            view = assistant.view(conn, state.project, ask.selected,
                                  hint=hint, reconcile_first=False)
            if view["questions"] != ask.form.pending:
                raise ValueError("The pending questions changed.")
            assistant.answer(conn, state.project, ask.selected,
                             list(ask.form.answers), hint=hint)
            ask = replace(ask, form=None, offset=0, notice="Answers sent.")
    except (ValueError, KeyError) as exc:
        ask = replace(ask, notice=str(exc))
    return replace(state, ask=ask)


def _compose_help(ask):
    if ask.draft is not None:
        return ("Enter Send   Ctrl+O New line",
                "Esc Keep the draft   Ctrl+B/R Switch screen")
    if ask.form.other is not None:
        return ("Enter Keep answer   Esc Back", "Ctrl+B/R Switch screen")
    return ("←/→ Question   1–4 Choose   o Other",
            "Enter Send answers   Esc Cancel", "↑/↓ Scroll   Ctrl+B/R Switch screen")


def _draft_rows(draft, width, room):
    before, after = draft.text[:draft.cursor], draft.text[draft.cursor:]
    # Carry a marker through wrapping without searching the user's words for it.
    paragraphs = before.split("\n")
    rows = [row for p in paragraphs[:-1] for row in _wrap(p, width)]
    prefix, *tail = after.split("\n")
    left = _line(paragraphs[-1], 2 * len(paragraphs[-1]))
    right = _line(prefix, 2 * len(prefix))
    marker = Cell("│", 1, "cursor")
    focus_rows = list(_wrap_cells((*left, marker, *right), width))
    focus = len(rows) + next(i for i, row in enumerate(focus_rows) if marker in row)
    rows.extend(focus_rows)
    rows.extend(row for p in tail for row in _wrap(p, width))
    start = max(0, focus - room + 1)
    return rows[start:start + room]


def _wrap_cells(cells, width):
    row, used = [], 0
    for cell in cells:
        if used + cell.width > width:
            yield tuple(row)
            row, used = [], 0
        row.append(cell)
        used += cell.width
    yield tuple(row)


def _wrap(text, width):
    for line in _ESCAPE.sub("", text).split("\n"):
        yield from _wrap_cells(_line(line, 2 * len(line)), width)


def _question_text(form):
    q = form.question
    yield f"Question {form.index + 1} of {len(form.answers)} | " + (
        "Choose any" if q["multi_select"] else "Choose one")
    yield q["question"]
    for i, option in enumerate(q["options"], 1):
        mark = "x" if option["label"] in form.answer["selected"] else " "
        text = f"{i} [{mark}] {option['label']}"
        if option["description"]:
            text += f" — {option['description']}"
        yield text
    yield "Other: " + form.answer["other"] if form.answer["other"] else "Other"


def _conversation(ask):
    view = ask.detail
    if view is None:
        yield "Loading request…"
        return
    req = view["request"]
    yield f"#{req['id']}  {view['label']}"
    if view["pm_waiting"]:
        yield next((status for rid, _, status in ask.rows if rid == req["id"]), "")
    yield "You asked"
    yield req["body"]
    for reply in view["pm_replies"]:
        yield "PM reply"
        yield reply["body"]
    if req["reply"] and not view["pm_replies"]:
        yield "PM reply"
        yield req["reply"]
    for message in view["messages"]:
        if message["kind"] == "questions":
            yield "Assistant questions"
            for i, q in enumerate(message["data"]["questions"], 1):
                yield f"{i}. {q['question']}"
        elif message["kind"] == "answers":
            yield "Your answers"
            for i, answer in enumerate(message["data"]["answers"], 1):
                yield f"{i}. " + ", ".join(filter(None, (*answer["selected"], answer["other"])))
    if view["result"] and view["result"].get("answer"):
        yield "Assistant reply"
        yield view["result"]["answer"]


def _reading_rows(ask, width):
    content = _question_text(ask.form) if ask.form else _conversation(ask)
    return [row for text in content for row in _wrap(text, width)]


def _reading_help(ask):
    if ask.form:
        return _compose_help(ask)
    hint = "↑/↓ Scroll   Esc Requests"
    if ask.detail and ask.detail["questions"]:
        hint += "   e Answer"
    return (hint,)


def render(state, width, room, theme=None):
    """Render the Ask screen's content rows within the shell's frame."""
    ask = state.ask
    notice = [_line(ask.notice, width)] if ask.notice else []
    if ask.draft is not None or (ask.form and ask.form.other is not None):
        help_rows = [_line(text, width) for text in _compose_help(ask)]
        title = "New request" if ask.draft is not None else "Other answer"
        draft = ask.draft if ask.draft is not None else ask.form.other
        available = room - len(help_rows) - len(notice) - 1
        return [*help_rows, *notice, _line(title, width),
                *_draft_rows(draft, width, available)]
    if ask.form or ask.opened:
        help_rows = [_line(hint, width) for hint in _reading_help(ask)]
        rows = _reading_rows(ask, width)
        available = room - len(help_rows) - len(notice)
        offset = min(ask.offset, max(0, len(rows) - available))
        return [*help_rows, *notice, *rows[offset:offset + available]]

    lines = [_line("n New request   Enter Open", width),
             _line("↑/↓ Select request", width), *notice]
    if not ask.rows:
        return [*lines, _line("No requests.", width)]
    count = (room - len(lines)) // 2
    ids = [rid for rid, _, _ in ask.rows]
    index = ids.index(ask.selected) if ask.selected in ids else 0
    start = max(0, index - count + 1)
    for rid, body, status in ask.rows[start:start + count]:
        mark = ">" if rid == ask.selected else " "
        lines.append(_line(f"{mark} #{rid}  {body}", width))
        lines.append(_line(f"  {status}", width))
    return lines


def _refresh(conn, state):
    return refresh(conn, state, state.repo_hint)


SCREEN = tui_frame.Screen(
    key="a", name="Ask the PM", empty="No requests.", render=render,
    handle_key=handle_key, refresh=_refresh, after_snapshot=True,
    modal=lambda state: composing(state.ask))
