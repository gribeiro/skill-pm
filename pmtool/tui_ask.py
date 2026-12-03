"""The terminal request list, conversation and editors."""

from dataclasses import dataclass, replace
from functools import partial

from pmtool import assistant, db, request_goal, request_waiting, text_mask
from pmtool import tui_frame, tui_keys
from pmtool.storage import MAX_BODY
from pmtool.tui_frame import ESCAPE, Key, Run, box, clip, fit, line, restyle, row, width_of
from pmtool.tui_keys import Draft, Paste


# The one key table: the key bar and the keys page are both drawn from it.
KEYS = tui_frame.key_table(
    Key("n", "Write", "New request"),
    Key("1-4", "Choose", group=("1-4 o", "Choose, other")),
    Key("o", "Other", group=("1-4 o", "Choose, other")),
    Key("Enter", "Send", "Send"),
    Key("Ctrl+O", "New line", "New line"),
    Key("R", "Retry", "Retry failed one"),
    Key("z", "Drop tasks", "Drop its new tasks"),
    Key("[ ]", "Request", "Previous, next request"),
    Key("↑↓", "Scroll", "Scroll; request when wide"),
    Key("PgUp PgDn", "Page", "A page of the thread"),
    Key("←→", "Question", "Previous, next question"),
    Key("/", "Filter", "Filter requests"),
    Key("Tab", "Next pane", "Next pane"),
    Key("Esc", "Keep the draft", "Back; keep a draft"),
    Key("y", "Drop"),  # the drop prompt's own key
)


def _key(keys, label=None, rank=None):
    return tui_frame.bar_entry(KEYS, keys, rank, label)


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
class Request:
    id: int
    body: str
    phase: str
    status: str

    @property
    def style(self):
        return {"waiting": "you", "failed": "danger", "running": "focus",
                "done": "done"}.get(self.phase, "dim")

    @property
    def title(self):
        return f"#{self.id} {self.body}"


@dataclass(frozen=True)
class AskState:
    rows: tuple = ()
    selected: int | None = None
    detail: dict | None = None
    draft: Draft | None = None
    form: AnswerForm | None = None
    offset: int | None = None
    notice: str = ""
    kept: Draft | None = None
    event_id: int | None = None
    ages: tuple = ()
    focus: str = "requests"
    query: str = ""
    search: Draft | None = None
    confirm: int | None = None

    @property
    def opened(self):
        # The shell polls immediately when the open request changes.
        return self.selected


def _age(minutes):
    return f"{minutes} min" if minutes else "<1 min"


def _visible(ask):
    query = ask.query.casefold()
    return tuple(r for r in ask.rows if query in r.title.casefold())


def _selected(ask):
    return next((r for r in ask.rows if r.id == ask.selected), None)


def _select(ask, rid):
    if rid == ask.selected:
        return ask
    return replace(ask, selected=rid, detail=None, ages=(), form=None, offset=None,
                   notice="", confirm=None)


def refresh(conn, state):
    ask = state.ask
    active = state.screen == "a"
    snapshot = state.snapshot
    changed = ask.event_id != snapshot.event_id
    if not active and not changed:
        return state

    views = {}
    if active:
        # A wrapper can finish independently while the terminal is open.
        for req in snapshot.requests:
            if req["status"] == "working":
                try:
                    views[req["id"]] = assistant.view(conn, state.project, req["id"],
                                                      hint=state.repo_hint)
                except KeyError:  # deleted since the snapshot
                    continue
    phases = {r.id: r.phase for r in ask.rows}
    now = db.now()
    with db.read_tx(conn):
        waiting = request_waiting.waiting_ids(conn, state.project)
        checked = request_waiting.last_pm_check(conn, state.project)
        rows = []
        for req in snapshot.requests:
            rid = req["id"]
            if changed and rid not in views:
                try:
                    views[rid] = assistant.view(conn, state.project, rid,
                                                reconcile_first=False)
                except KeyError:
                    continue
            phase = views[rid]["phase"] if rid in views else phases.get(rid, "sent")
            status = _status(req, phase, waiting, checked, now)
            rows.append(Request(rid, req["body"], phase, status))
        updated = replace(ask, rows=tuple(rows), event_id=snapshot.event_id)
        visible = _visible(updated)
        ids = {r.id for r in visible}
        if ask.selected not in ids:
            updated = _select(updated, visible[0].id if visible else None)
        if active and updated.selected is not None:
            try:
                detail = views.get(updated.selected) or assistant.view(
                    conn, state.project, updated.selected, reconcile_first=False)
            except KeyError:
                detail = None
            updated = replace(updated, detail=detail, ages=_ages(detail, now))
    if updated.form and (not updated.detail or updated.detail["questions"] != updated.form.pending):
        updated = replace(updated, form=None, notice="The pending questions changed.")
    return state if updated == ask else replace(state, ask=updated)


def _status(req, phase, waiting, checked, now):
    if phase == "waiting":
        return "Waiting on your answer"
    if phase == "running":
        return "With the assistant"
    if phase == "failed":
        return "✖ Assistant failed"
    since = waiting.get(req["id"])
    if since:
        age = _age(request_waiting.minutes_since(since, now))
        seen = "PM checked since" if checked and checked > since else "No PM check yet"
        return f"Waiting {age} | {seen}"
    if req["reply"]:
        return "PM replied"
    if req["status"] == "declined":
        return "Closed"
    if phase == "done":
        return "Assistant replied"
    return "PM seen"


def _ages(view, now):
    if not view:
        return ()
    created = {view["request"]["created"], *(m["created"] for m in view["messages"])}
    return tuple((date, _age(request_waiting.minutes_since(date, now)))
                 for date in sorted(created))


def _modal(ask):
    return (ask.draft is not None or ask.search is not None
            or ask.confirm is not None or bool(ask.form and ask.form.other is not None))


def _pending(ask):
    return ask.detail["questions"] if ask.detail else None


def _can_retry(view):
    return bool(view and view["phase"] == "failed" and view["can_retry"])


def _can_drop(view):
    return bool(view and view["can_undo"]
                and any(task.get("undoable") for task in view["tasks"])
                and not request_goal.can_withdraw(view["request"], view["goal"],
                                                  view["plan"], view["messages"]))


def handle_key(state, key, width, height):
    """Return None to let the shell handle a key."""
    ask = state.ask
    if _modal(ask):
        updated, actions = _edit(ask, key)
    elif isinstance(key, Paste):
        return state, ()
    else:
        updated, actions = _browse(ask, key, width, height)
    if updated is None:
        return None
    return (state if updated == ask else replace(state, ask=updated)), actions


def _edit(ask, key):
    if ask.confirm is not None:
        if key == "y":
            return ask, (_action("drop"),)
        if key in ("n", "esc"):
            return replace(ask, confirm=None), ()
        return ask, ()
    if isinstance(key, Paste) and key.text is None:
        return replace(ask, notice="Paste is too long."), ()
    if ask.search is not None:
        search, outcome = tui_keys.box_key(ask.search, key, multiline=False)
        if outcome == "send":
            updated = replace(ask, query=search.text.strip(), search=None)
            visible = _visible(updated)
            if not any(r.id == ask.selected for r in visible):
                updated = _select(updated, visible[0].id if visible else None)
            return updated, ()
        return replace(ask, search=None if outcome else search), ()
    if ask.draft is not None:
        draft, outcome = tui_keys.box_key(ask.draft, key)
        if outcome == "close":
            if not draft.text.strip():  # nothing written: nothing to keep
                return replace(ask, draft=None, kept=None, focus="thread", notice=""), ()
            return replace(ask, draft=None, kept=draft, focus="thread",
                           notice="Draft kept. Press n to go back to it."), ()
        if outcome == "send":
            return ask, (_action("send"),)
        if key == "tab":
            return replace(ask, draft=None, kept=ask.draft, focus="requests"), ()
        return replace(ask, draft=draft), ()

    form = ask.form
    other, outcome = tui_keys.box_key(form.other, key)
    if outcome or key == "tab":
        selected = form.answer["selected"] if form.question["multi_select"] else []
        form = form.set_answer(selected, other.text)
    else:
        form = replace(form, other=other)
    return replace(ask, form=form, offset=None), ()


def compose(state):
    """Open the compose box with the kept draft, from any screen (`n`)."""
    ask = state.ask
    if ask.draft is None:
        ask = _compose(ask)
    return replace(state, screen="a", ask=ask)


def _compose(ask):
    return replace(ask, draft=ask.kept or Draft(), kept=None, notice="")


def _browse(ask, key, width, height):
    if key == "tab" and ask.focus == "thread":
        return _compose(ask), ()
    if key == "tab":
        return replace(ask, focus="thread"), ()
    if key == "/":
        return replace(ask, search=Draft(ask.query, len(ask.query)), notice=""), ()
    if key in ("[", "]") or (
            key in ("up", "down") and width >= tui_frame.WIDE and ask.focus == "requests"):
        visible = [r.id for r in _visible(ask)]
        if not visible:
            return ask, ()
        index = visible.index(ask.selected) if ask.selected in visible else 0
        index += 1 if key in ("]", "down") else -1
        return _select(ask, visible[max(0, min(len(visible) - 1, index))]), ()
    if key in ("up", "down", "pgup", "pgdn"):
        layout = _layout(ask, width, max(0, height - 2))
        window, offset = _thread_window(ask, layout)
        step = max(1, layout.thread_height) if key in ("pgup", "pgdn") else 1
        direction = -1 if key in ("up", "pgup") else 1
        end = max(0, len(window) - layout.thread_height)
        return replace(ask, offset=max(0, min(end, offset + direction * step))), ()
    if key == "R" and _can_retry(ask.detail):
        return ask, (_action("retry"),)
    if key == "z" and _can_drop(ask.detail):
        return replace(ask, confirm=ask.selected, notice=""), ()
    if key == "esc":
        return replace(ask, form=None, offset=None, notice=""), ()
    if _pending(ask) and key in ("1", "2", "3", "4", "o", "enter", "left", "right"):
        return _answer_key(ask, key)
    if key == "enter":
        return replace(ask, focus="thread"), ()
    return None, ()


def _form(ask):
    pending = _pending(ask)
    if ask.form or not pending:
        return ask.form
    answers = tuple({"selected": [], "other": ""} for _ in pending["questions"])
    return AnswerForm(pending, answers)


def _answer_key(ask, key):
    form = _form(ask)
    if key == "enter":
        return replace(ask, form=form, notice=""), (_action("answer"),)
    if key in ("left", "right"):
        index = form.index + (1 if key == "right" else -1)
        index = max(0, min(len(form.answers) - 1, index))
        form = replace(form, index=index)
    elif key == "o":
        value = form.answer["other"]
        form = replace(form, other=Draft(value, len(value)))
    elif int(key) <= len(form.question["options"]):
        label = form.question["options"][int(key) - 1]["label"]
        selected, other = form.answer["selected"], form.answer["other"]
        if form.question["multi_select"]:
            selected = [v for v in selected if v != label] if label in selected else [
                *selected, label]
        else:
            selected, other = ([label] if label not in selected else []), ""
        form = form.set_answer(selected, other)
    return replace(ask, form=form, offset=None, notice=""), ()


def _action(action):
    return partial(_apply_action, action)


def _apply_action(action, conn, state):
    ask = state.ask
    project, hint, rid = state.project, state.repo_hint, ask.selected
    try:
        if action == "send":
            if not ask.draft.text.strip():
                raise ValueError("Write what you'd like the PM to do.")
            view = assistant.submit(conn, project, ask.draft.text,
                                    hint=hint, writer=text_mask.USER)
            rid = view["request"]["id"]
            ask = replace(ask, draft=None, selected=rid, detail=view, query="",
                          form=None, offset=None, notice=f"Request #{rid} sent.")
        elif action == "answer":
            view = assistant.view(conn, project, rid, hint=hint, reconcile_first=False)
            if view["questions"] != ask.form.pending:
                raise ValueError("The pending questions changed.")
            assistant.answer(conn, project, rid, list(ask.form.answers), hint=hint)
            ask = replace(ask, form=None, offset=None, notice="Answers sent.")
        elif action == "retry":
            view = assistant.view(conn, project, rid, hint=hint, reconcile_first=False)
            if not _can_retry(view):
                raise ValueError("only a failed request can be retried")
            assistant.retry(conn, project, rid, hint=hint)
            ask = replace(ask, notice=f"Request #{rid} retried.")
        else:
            ask = replace(ask, confirm=None)
            view = assistant.view(conn, project, rid, hint=hint, reconcile_first=False)
            if not _can_drop(view):
                raise ValueError("No untouched tasks to drop.")
            result = assistant.undo(conn, project, rid)
            removed, kept = len(result["removed"]), len(result["kept"])
            ask = replace(ask, notice=f"Dropped {removed}. Kept {kept}.")
    except (ValueError, KeyError) as exc:
        ask = replace(ask, notice=str(exc))
    return replace(state, ask=ask)


def _wrap_cells(cells, width):
    value, used = [], 0
    for cell in cells:
        if used + cell.width > width:
            yield tuple(value)
            value, used = [], 0
        value.append(cell)
        used += cell.width
    yield tuple(value)


def _wrap(text, width, style="plain"):
    """Wrap at words where possible, including lines from pasted text."""
    for paragraph in ESCAPE.sub("", text).split("\n"):
        cells = line(paragraph, 2 * len(paragraph), style)
        while width_of(cells) > width:
            first = next(_wrap_cells(cells, width))
            cut = len(first)
            if cells[cut].text == " ":
                yield first
                cells = cells[cut + 1:]
                continue
            space = next((i for i in range(cut - 1, 0, -1) if cells[i].text == " "), 0)
            if space:
                yield first[:space]
                cells = cells[space + 1:]
            else:
                yield first
                cells = cells[cut:]
        yield cells


def _draft_rows(draft, width, room):
    before, after = draft.text[:draft.cursor], draft.text[draft.cursor:]
    paragraphs = before.split("\n")
    rows = [value for p in paragraphs[:-1] for value in _wrap(p, width)]
    prefix, *tail = after.split("\n")
    left = line(paragraphs[-1], 2 * len(paragraphs[-1]))
    right = line(prefix, 2 * len(prefix))
    marker = Run("│", 1, "cursor")
    focus_rows = list(_wrap_cells((*left, marker, *right), width))
    focus = len(rows) + next(i for i, value in enumerate(focus_rows) if marker in value)
    rows.extend(focus_rows)
    rows.extend(value for p in tail for value in _wrap(p, width))
    start = max(0, focus - room + 1)
    return rows[start:start + room]


@dataclass(frozen=True)
class Layout:
    wide: bool
    list_width: int
    thread_width: int
    thread_height: int
    compose_height: int


SHORT = 18  # body rows below which (a window under 20 rows) the box folds


def _layout(ask, width, height):
    wide = width >= tui_frame.WIDE
    list_width = width * 11 // 40 if wide else 0
    thread_width = width - list_width - (4 if wide else 0)
    compose_height = min(8 if wide else 5, max(3, height - 5))
    if not wide and height < SHORT and ask.draft is None:
        compose_height = 1  # below 20 rows the box folds to one line
    thread_height = max(0, height - compose_height - (2 if wide else 1)
                        - bool(ask.notice))
    return Layout(wide, list_width, thread_width, thread_height, compose_height)


def _question_keys(form):
    return f"1-{len(form.question['options'])}"


def _question_card(form, width, wide):
    question = form.question
    pending = form.pending
    title = f"The assistant asks · round {pending['round']} of {assistant.MAX_ROUNDS}"
    if len(form.answers) > 1:
        title += f" · question {form.index + 1} of {len(form.answers)}"
    note = row((_question_keys(form), tui_frame.KEY), " Choose  ", ("Enter", tui_frame.KEY), " Send")
    values = list(_wrap(question["question"], width - 4))
    labels = [opt["label"] for opt in question["options"]]
    label_width = min(max(map(width_of, labels)), (width - 10) // 2)
    for i, opt in enumerate(question["options"], 1):
        label = opt["label"]
        mark = "x" if label in form.answer["selected"] else " "
        choice = row(" ", (str(i), tui_frame.KEY), f" ({mark}) ")
        description = opt["description"]
        if wide and description:
            choice += fit(label, label_width) + row("  ", (description, "dim"))
            values.append(fit(choice, width - 4))
        else:
            for j, value in enumerate(_wrap(label, width - 4 - width_of(choice))):
                values.append(row(choice if j == 0 else " " * width_of(choice), value))
    other = form.answer["other"]
    if form.other is not None:
        values.append(row(" ", ("o", tui_frame.KEY), "     Other"))
        values.extend(_draft_rows(form.other, width - 4, 2))
    elif other:
        values.extend(_wrap(f" o     Other: {other}", width - 4))
    else:
        values.append(row(" ", ("o", tui_frame.KEY), "     Other…"))
    if not wide:
        values.append(())
    return box(width, len(values) + 2, values, title=title, note=note,
               style_name="you", title_style="you bold")


def _message(message):
    kind, data = message["kind"], message["data"]
    if kind == "questions":
        return "The assistant asked", "\n".join(
            f"{i}. {q['question']}" for i, q in enumerate(data["questions"], 1))
    if kind == "answers":
        return "Your answers", "\n".join(
            f"{i}. " + ", ".join(filter(None, (*a["selected"], a["other"])))
            for i, a in enumerate(data["answers"], 1))
    if kind == "result":
        body = data.get("answer") or data.get("understood") or ""
        return "Assistant reply", body
    if kind == "failed":
        return "✖ Assistant failed", (data.get("text") or assistant.FAILURES.get(
            data.get("reason"), "It failed."))
    if request_waiting.is_reply(message):
        return "PM reply", message["body"]
    return "", ""


def _thread_rows(ask, width, wide):
    selected = _selected(ask)
    if not selected:
        yield row(" ", "No matching requests." if ask.query else "No requests.")
        return
    view = ask.detail
    status = row(" ", (selected.status, selected.style))
    if not view:
        yield status
        yield row(" ", ("Loading request…", "dim"))
        return
    req = view["request"]
    ages = dict(ask.ages)

    def message(name, text, stamp):
        age = ages.get(stamp)
        yield row(" ", (name, "bold"), (f" · {age} ago", "dim") if age else ())
        yield from (row("   ", value) for value in _wrap(text, width - 3))

    if wide and req["created"] in ages:
        status += row((f" · asked {ages[req['created']]} ago", "dim"))
    yield fit(status, width)
    if wide:
        yield ()
    yield from message("You", req["body"], req["created"])
    yield ()
    form = _form(ask)
    for item in view["messages"]:
        if form and item["kind"] == "questions" and item["data"]["round"] == form.pending["round"]:
            continue
        name, body = _message(item)
        if name:
            yield from message(name, body, item["created"])
            yield ()
    if req["reply"] and not view["pm_replies"]:
        yield from message("PM reply", req["reply"], None)
        yield ()
    if form:
        for value in _question_card(form, width - 2, wide):
            yield row(" ", value)


def _thread_window(ask, layout):
    if layout.thread_width < 12:
        return [], 0
    rows = list(_thread_rows(ask, layout.thread_width, layout.wide))
    end = max(0, len(rows) - layout.thread_height)
    if ask.offset is not None:
        return rows, min(end, ask.offset)
    if not _pending(ask):
        return rows, 0
    # Open at the question; when it is taller than the room, at its top.
    card = next((i for i, value in enumerate(rows)
                 if any("The assistant asks" in r.text for r in value)), end)
    return rows, min(end, card)


def _requests(ask, layout, height):
    width = layout.list_width
    visible = _visible(ask)
    index = next((i for i, r in enumerate(visible) if r.id == ask.selected), 0)
    room = height - 2
    count = max(1, (room + 1) // 3)
    start = max(0, index - count + 1)
    rows = []
    for item in visible[start:start + count]:
        selected = item.id == ask.selected
        marker = "› " if selected else "  "
        title = row(item.title)
        title_room = width - 6
        if width_of(title) > title_room:
            title = fit(title, title_room - 1, ellipsis=False) + row("…")
        title = row(marker, title)
        title = fit(title, width - 2)
        rows.extend((restyle(title, *tui_frame.SELECTED) if selected else title,
                     row("    ", (item.status, item.style)), ()))
    if not visible:
        rows.append(row(" ", "No matching requests." if ask.query else "No requests."))
    title = f"Requests {len(visible)}"
    if ask.query:
        title += f" / {ask.query}"
    return box(width, height, rows, title=title, note="[ ] Request", pad_x=0,
               title_style="bold")


def _pager(ask, width):
    visible = _visible(ask)
    item = _selected(ask)
    if not item or item not in visible:
        return row(" / ", (ask.query, "dim")) if ask.query else ()
    index = visible.index(item) + 1
    head = row((" ‹ [  ", "dim"))
    tail = row(f"   {index} of {len(visible)}", ("  ] ›", "dim"))
    return head + clip(item.title, width - width_of(head + tail), ellipsis=True) + tail


def _compose_box(ask, layout):
    width, height = layout.thread_width, layout.compose_height
    draft = ask.draft if ask.draft is not None else ask.kept
    active = ask.draft is not None
    if height == 1:
        if draft and draft.text:
            text = row(" ", ("n", tui_frame.KEY), " Draft kept: ", (draft.text, "dim"))
        else:
            text = row(" ", ("n", tui_frame.KEY), (" Ask the PM something new…", "dim"))
        return [fit(text, width)]
    note = ""
    if active and layout.wide:
        note = f"{len(draft.text)} of {MAX_BODY}"
    help_text = ("Enter Send   Ctrl+O New line   Esc Keep the draft" if active and layout.wide
                 else "Enter Send · Ctrl+O New line")
    room = max(1, height - 3 - (1 if layout.wide and height >= 5 else 0))
    values = []
    if active:
        values = _draft_rows(draft, width - 4, room)
    elif draft and draft.text:
        values = list(_wrap(draft.text, width - 4, "dim"))[:room]
    else:
        values = [row(("Ask the PM something new…", "dim"))]
    if height >= 4:
        values.extend([()] * (room - len(values)))
        values.append(row((help_text, "dim")))
    return box(width, height, values, title="Ask the PM", note=note,
               double=active, style_name="bold" if active else "plain",
               title_style="bold")


def render(state, width, height, theme):
    """A narrow chat or a request list alongside the chat at wide sizes."""
    ask = state.ask
    layout = _layout(ask, width, height)
    rows, offset = _thread_window(ask, layout)
    thread = [fit(value, layout.thread_width)
              for value in rows[offset:offset + layout.thread_height]]
    thread.extend([()] * (layout.thread_height - len(thread)))
    if ask.notice:
        thread.append(row(" ", (ask.notice, "bold")))
    thread.extend(_compose_box(ask, layout))
    if not layout.wide:
        return [_pager(ask, width), *thread]
    item = _selected(ask)
    title = f"#{item.id} · {item.body}" if item else "Conversation"
    conversation = box(width - layout.list_width, height, thread, title=title,
                       title_style="bold")
    return [a + b for a, b in zip(_requests(ask, layout, height), conversation)]


def key_bar(state, width):
    ask = state.ask
    wide = width >= tui_frame.WIDE
    keys_name = "All keys" if wide else "Keys"
    form = _form(ask)
    if ask.confirm is not None:
        prompt = f"Drop untouched tasks from #{ask.confirm}?"
        if width < len(prompt) + 22:
            prompt = f"Drop from #{ask.confirm}?"
        return (("", prompt), _key("y"), _key("Esc", "Cancel"))
    if ask.search is not None:
        value = _draft_rows(ask.search, max(1, width - 32), 1)[0]
        return (("/", "".join(r.text for r in value)), _key("Enter", "Filter"),
                _key("Esc", "Cancel"))
    if form and form.other is not None:
        return (_key("Enter", "Keep answer"), _key("Ctrl+O"), _key("Esc", "Back"))
    choices = ()
    if form:
        # "1-2" for a question of two options: the keys "1-4" stands for.
        choices = ((_question_keys(form), KEYS["1-4"].bar), _key("o"))
    retry = (_key("R"),) if _can_retry(ask.detail) else ()
    if ask.draft is not None:
        if wide:
            return ((row("Typing: ", ("Enter", tui_frame.KEY)), KEYS["Enter"].bar), _key("Ctrl+O"),
                    _key("Esc", "Leave the box (draft kept)"), ("", "·"),
                    (row("outside: ", ("[ ]", tui_frame.KEY)), KEYS["[ ]"].bar), *choices,
                    _key("n"), *retry, ("?", keys_name))
        return (_key("Enter"), _key("Ctrl+O"), _key("Esc"))
    send = (_key("Enter"),) if form else ()
    more = (_key("←→"),) if form and len(form.answers) > 1 else ()
    drop = (_key("z"),) if _can_drop(ask.detail) else ()
    arrows = _key("↑↓", "Request" if wide and ask.focus == "requests" else None)
    return (_key("[ ]"), *choices, *send, _key("n"), arrows,
            *retry, *drop, *more, ("?", keys_name, 0))


SCREEN = tui_frame.Screen(
    key="a", name="Ask the PM", render=render,
    handle_key=handle_key, refresh=refresh, after_snapshot=True,
    modal=lambda state: _modal(state.ask), key_bar=key_bar,
    badge=lambda state: sum(r.phase in ("waiting", "failed") for r in state.ask.rows),
    help=tui_frame.help_rows(KEYS), shared=(("n", "Ask the PM", compose),))
