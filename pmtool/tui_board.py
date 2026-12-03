"""The sprint board's queries, keyboard interactions and terminal layout."""

from dataclasses import dataclass, field, replace
from functools import lru_cache
import os
import re

from pmtool import archive, comments, db, needs_ask, ranking, runs, text_mask
from pmtool import tui_frame, tui_keys


LANES = ("backlog", "in_progress", "review", "done")
STRIPS = ("needs", "running", "blocked")
LABELS = dict(zip(LANES + STRIPS, (
    "Backlog", "In progress", "Review", "Done", "Needs you", "Running now",
    "Blocked")))
WIDE = 112
_DISCARD = re.compile(r"\b(?:discard|drop|delete|throw away)\b", re.I)
_NEGATED = re.compile(r"\b(?:don['’]t|do not|never|without)\b", re.I)


@dataclass(frozen=True)
class Row:
    slug: str
    text: str
    run: int | None = None


@dataclass(frozen=True)
class Answer:
    item: dict
    question: int = 0
    choices: tuple = ()
    words: tuple = ()
    editing: bool = False
    confirm: str = ""


@dataclass(frozen=True)
class Board:
    project: str
    event: int = -1
    global_event: int = -1
    projects: tuple = ()
    sprints: tuple = ()
    sprint: str | None = None  # None follows the active sprint
    scope: str | None = None
    url: str = ""
    rows: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    questions: dict = field(default_factory=dict)
    lane: str = "backlog"
    focus: str = ""
    cursors: dict = field(default_factory=dict)
    picker: str = ""
    pick: int = 0
    detail: str = ""
    detail_lines: tuple = ()
    answer: Answer | None = None
    offset: int = 0
    notice: str = ""


def _address():
    # The same recorded URL as serve --status, without its HTTP probes.
    from pmtool import server

    record = server.read_state() or {}
    url = record.get("url")
    if isinstance(url, str) and server._pid_alive(record.get("pid")):
        return url
    return ""


def _rows(conn, project, sprint):
    tasks, archived = archive.unarchived(conn, project)
    scoped = [t for t in tasks if sprint is None or t["sprint"] == sprint]
    ordered = ranking.order_for(conn, project, scoped)
    rows = {key: [] for key in LANES + STRIPS}
    for task in ordered:
        rows[task["status"]].append(Row(task["slug"], task["title"]))
    questions, _, _ = needs_ask.task_items(conn, project, hint=os.getcwd())
    ids = {task["id"] for task in scoped}
    questions = {item["task"]["slug"]: item for item in questions
                 if item["task"]["id"] in ids}
    for slug, item in questions.items():
        rows["needs"].append(Row(slug, f"{item['task']['title']} | {item['question']}"))
    by_task = runs.runs_by_task(conn, project)
    for task in (*tasks, *archived):
        for run in by_task.get(task["id"], ()):
            if run["finished"] is None:
                title = task.get("title", task["slug"])
                text = f"#{run['run']} since {run['started']} | {title}"
                rows["running"].append(Row(task["slug"], text, run["run"]))
    return rows, db.count_tasks(scoped), questions


def _detail(conn, project, slug):
    task = db.get_task(conn, project, slug)
    if task is None:
        return ("Task no longer exists.",)
    thread = comments.list_comments(conn, project, slug)
    return (task["title"], slug + " | " + LABELS[task["status"]],
            "", "Detail", task["detail"] or "No detail.",
            "", "Notes", task["notes"] or "No notes.", "", "Thread",
            *((f"{c['author']} | {c['created']}\n{c['body']}" for c in thread)
              if thread else ("No comments.",)))


def _index(board, key):
    return min(board.cursors.get(key, 0), max(0, len(board.rows[key]) - 1))


def _at(rows, index):
    return rows[index] if rows else None


def _reselect(board, rows):
    cursors = {}
    for key, old in board.rows.items():
        before = _index(board, key)
        selected = _at(old, before)
        if selected is not None:
            cursors[key] = next((i for i, row in enumerate(rows[key])
                                 if (row.slug, row.run) == (selected.slug, selected.run)),
                                before)
    return cursors


def refresh(conn, state):
    """Poll the selected project and preserve focus on the same task."""
    if state.screen != "b":
        return state
    board = state.board
    if board is None or board.project != state.project:
        board = Board(state.project)
    project = board.project
    url = _address()
    with db.read_tx(conn):
        event = db.latest_event_id(conn, project)
        if board.picker == "project":
            latest = db.latest_event_id(conn)
            if latest != board.global_event:
                projects = tuple(p["name"] for p in db.list_projects(conn)
                                 if not p["hidden"])
                board = replace(board, global_event=latest, projects=projects)
        if event != board.event:
            sprints = db.list_sprints(conn, project)
            scope = board.sprint or next((s["name"] for s in sprints
                                          if s["status"] == "active"), None)
            rows, counts, questions = _rows(conn, project, scope)
            cursors = (_reselect(board, rows) if board.scope == scope else {})
            focus = board.focus
            if not focus:
                focus = next((key for key in STRIPS if rows[key]), board.lane)
            elif focus in STRIPS and not rows[focus]:
                focus = board.lane
            detail = _detail(conn, project, board.detail) if board.detail else ()
            board = replace(board, event=event, scope=scope,
                            sprints=tuple(s["name"] for s in sprints), rows=rows,
                            counts=counts, questions=questions, cursors=cursors,
                            focus=focus, detail_lines=detail)
    if url != board.url:
        board = replace(board, url=url)
    return replace(state, board=board) if board is not state.board else state


def _update(state, **fields):
    return replace(state, board=replace(state.board, **fields)), ()


def _options(question):
    return tuple(o for o in question["options"] if not o.get("open"))


def _open_detail(state, slug):
    def load(conn, state):
        with db.read_tx(conn):
            lines = _detail(conn, state.project, slug)
        return _update(state, detail_lines=lines)[0]
    return _update(state, detail=slug, offset=0, notice="")[0], (load,)


def _submit(state):
    form = state.board.answer
    item = form.item
    data = [{"selected": list(selected), "other": words}
            for selected, words in zip(form.choices, form.words)]
    seen = {"ask_id": item["ask_id"], "updated": item["task"]["updated"]}
    warning = _warning(item, data)
    if warning and not form.confirm:
        return _update(state, answer=replace(form, confirm=warning),
                       offset=0, notice="")

    def write(conn, state):
        try:
            with db.write_tx(conn):
                current = db.get_task(conn, state.project, item["task"]["slug"])
                if current is None or any(
                    current[field] != item["task"][field]
                    for field in ("branch", "status", "owner", "sprint")
                ):
                    raise needs_ask.Stale("Task changed.")
                result = needs_ask.answer(
                    conn, state.project, item["key"], data, writer=text_mask.USER,
                    confirm=bool(form.confirm), seen=seen, hint=os.getcwd())
        except needs_ask.NeedsConfirm as exc:
            return _update(state, answer=replace(form, confirm=exc.text),
                           offset=0, notice="")[0]
        except (needs_ask.Stale, KeyError):
            state = _update(state, answer=None, offset=0,
                            notice="Question changed. Open it again.")[0]
        except ValueError as exc:
            return _update(state, notice=str(exc),
                           answer=replace(form, confirm=""))[0]
        else:
            state = _update(state, answer=None, offset=0,
                            notice=f"Answer saved. {result['said']}")[0]
        return refresh(conn, state)

    return state, (write,)


def _warning(item, data):
    selected = [option for question, answer in zip(item["questions"], data)
                for option in _options(question)
                if option["label"] in answer["selected"]]
    for option in selected:
        if option.get("confirm"):
            return option["confirm"]
    if any(needs_ask.says_merge(option["label"]) for option in selected):
        return "This answer asks for the work to be merged."
    # Structured questions have no effect metadata. Their labels may still
    # ask the reader to discard work, just as they may ask for a merge.
    for option in selected:
        label = option["label"]
        if _DISCARD.search(label) and not _NEGATED.search(label):
            return "This answer asks for work to be thrown away."
    return ""


def _start_answer(state, row):
    item = state.board.questions[row.slug]
    size = len(item["questions"])
    return _update(state, answer=Answer(item, choices=((),) * size, words=("",) * size),
                   offset=0, notice="")


def _answer_key(state, key):
    board, form = state.board, state.board.answer
    index = form.question
    question = form.item["questions"][index]
    enter = key == "enter"
    single = form.item["kind"] == "ask" and not question.get("multi_select")
    if form.editing:
        typed = form.words[index]
        draft, outcome = tui_keys.box_key(tui_keys.Draft(typed, len(typed)), key,
                                          multiline=False, limit=1000)
        if outcome:
            return _update(state, answer=replace(form, editing=False))
        text = draft.text
        words = (*form.words[:index], text, *form.words[index + 1:])
        choices = form.choices
        if single and text:
            choices = (*choices[:index], (), *choices[index + 1:])
        return _update(state, answer=replace(form, words=words, choices=choices))
    if form.confirm:
        if key == "y":
            return _submit(state)
        if key == "esc":
            return _update(state, answer=replace(form, confirm=""), offset=0)
        return None
    if key == "esc":
        return _update(state, answer=None, offset=0, notice="")
    if key == "e":
        return _update(state, answer=replace(form, editing=True))
    if key in ("left", "h", "right", "l"):
        index += -1 if key in ("left", "h") else 1
        index = max(0, min(index, len(form.choices) - 1))
        return _update(state, answer=replace(form, question=index), offset=0)
    options = _options(question)
    if key in [str(i) for i in range(1, len(options) + 1)]:
        label = options[int(key) - 1]["label"]
        selected = form.choices[index]
        if question.get("multi_select"):
            picked = tuple(o for o in selected if o != label) if label in selected else (*selected, label)
        else:
            picked = (label,)
        choices = (*form.choices[:index], picked, *form.choices[index + 1:])
        words = form.words
        if single:
            words = (*words[:index], "", *words[index + 1:])
        return _update(state, answer=replace(form, choices=choices, words=words),
                       notice="")
    if enter:
        return _submit(state)
    return None


def _picker_items(board):
    return (board.projects if board.picker == "project" else (None, *board.sprints))


def _picker_key(state, key, dy):
    board = state.board
    items = _picker_items(board)
    pick = min(board.pick, max(0, len(items) - 1))
    if key == "esc":
        return _update(state, picker="")
    if dy:
        return _update(state, pick=max(0, min(pick + dy, len(items) - 1)))
    if key == "enter" and items:
        option = items[pick]
        if board.picker == "project":
            if option == state.project:
                return _update(state, picker="")
            from pmtool.tui_model import refresh as refresh_screens

            changed = replace(state, project=option, snapshot=None, board=None)
            return changed, (refresh_screens,)
        changed, _ = _update(state, picker="", sprint=option, event=-1,
                             focus="", cursors={}, notice="")
        return changed, (refresh,)
    return None


def _move(state, dx, dy):
    board = state.board
    lane, focus = board.lane, board.focus
    if dx:
        col = max(0, min(LANES.index(lane) + dx, len(LANES) - 1))
        return _update(state, lane=LANES[col], focus=LANES[col])
    groups = [key for key in STRIPS if board.rows[key]] + [lane]
    index = _index(board, focus)
    target = index + dy
    if 0 <= target < len(board.rows[focus]):
        return _update(state, cursors={**board.cursors, focus: target})
    next_group = groups.index(focus) + dy
    if 0 <= next_group < len(groups):
        group = groups[next_group]
        target = 0 if dy > 0 else max(0, len(board.rows[group]) - 1)
        return _update(state, focus=group, cursors={**board.cursors, group: target})
    return state, ()


def handle_key(state, key, width, height):
    """Handle a Board key, or return None to pass it to the shell."""
    board = state.board
    if board is None:
        return None
    dx = {"left": -1, "h": -1, "right": 1, "l": 1}.get(key, 0)
    dy = {"up": -1, "k": -1, "down": 1, "j": 1}.get(key, 0)
    if board.picker:
        return _picker_key(state, key, dy)
    if board.answer:
        result = _answer_key(state, key)
        if result is not None:
            return result
    if board.detail or board.answer:
        if key == "esc":
            return _update(state, detail="", detail_lines=(), offset=0)
        if dy:
            content = _modal_lines(board, width - 1)
            limit = max(0, len(content) - _modal_room(board, height - 3))
            offset = min(board.offset, limit) + dy
            return _update(state, offset=max(0, min(limit, offset)))
        return None
    if key == "p":
        def load_projects(conn, state):
            state = refresh(conn, state)
            projects = state.board.projects
            return _update(state, pick=projects.index(state.project)
                           if state.project in projects else 0)[0]

        return _update(state, picker="project", pick=0)[0], (load_projects,)
    if key == "s":
        return _update(state, picker="sprint", pick=(board.sprints.index(board.sprint) + 1
                       if board.sprint in board.sprints else 0))
    if dx or dy:
        return _move(state, dx, dy)
    row = _at(board.rows[board.focus], _index(board, board.focus))
    if row and key in ("enter", "v"):
        if board.focus == "needs" and key != "v":
            return _start_answer(state, row)
        return _open_detail(state, row.slug)
    return None


@lru_cache(maxsize=12)
def _wrap(paragraphs, width):
    from pmtool.tui_frame import ESCAPE as _ESCAPE, line as _line

    wrapped = []
    width = max(2, width)
    for paragraph in paragraphs:
        for line in _ESCAPE.sub("", paragraph).split("\n"):
            cells = _line(line, 2 * len(line))
            # Preserve every display cell, including spaces and wide glyphs.
            row, used = [], 0
            for cell in cells:
                if used + cell.width > width:
                    wrapped.append("".join(row))
                    row, used = [], 0
                row.append(cell.text)
                used += cell.width
            wrapped.append("".join(row))
    return tuple(wrapped)


def _modal_lines(board, width):
    form = board.answer
    if not form:
        return _wrap(board.detail_lines, width)
    if form.confirm:
        return _wrap(("Confirm answer", form.confirm), width)
    question = form.item["questions"][form.question]
    options = [
        f"{i} [{'x' if o['label'] in form.choices[form.question] else ' '}] "
        f"{o['label']} | {o['description']}"
        for i, o in enumerate(_options(question), 1)]
    return _wrap((form.item["task"]["title"],
                  f"Question {form.question + 1}/{len(form.choices)}",
                  question["question"], form.item.get("context") or "",
                  *options, "", "Your words", form.words[form.question]), width)


def _modal_room(board, room):
    return max(1, room - 2 - bool(board.notice))


def _modal(board, width, room, line):
    content = _modal_lines(board, width)
    size = _modal_room(board, room)
    offset = (max(0, len(content) - size)
              if board.answer and board.answer.editing
              else min(board.offset, max(0, len(content) - size)))
    form = board.answer
    if form is None:
        hint = "↑↓ Scroll   Esc Back"
    elif form.editing:
        hint = "Type your answer   Enter Finish   Backspace Delete"
    elif form.confirm:
        hint = "y Confirm   Esc Back   ↑↓ Scroll"
    else:
        hint = "Number Choose  e Your words  ←→ Question  Enter Send  Esc Back"
    end = min(offset + size, len(content))
    return [line(text, width) for text in (
        *content[offset:end], f"Lines {offset + 1}–{end} of {len(content)}",
        *((board.notice,) if board.notice else ()), hint)]


def _start(index, size):
    return max(0, index - size + 1)


def _strip(board, key, width, line):
    rows = board.rows[key]
    total = board.counts["blocked"] if key == "blocked" else len(rows)
    title = f"{LABELS[key]} ({total})"
    if not rows:
        return [line(title, width)]
    index = _index(board, key) if key == board.focus else 0
    marker = ">" if key == board.focus else " "
    return [line(f"{title} [{index + 1}/{len(rows)}]", width),
            line(f"{marker} {rows[index].text}", width)]


def _lanes(board, width, room, line):
    wide = width + 1 >= WIDE
    keys = LANES if wide else (board.lane,)
    if wide:
        col, extra = divmod(width - 3 * (len(keys) - 1), len(keys))
        widths = [col + (i < extra) for i in range(len(keys))]
    else:
        widths = [width]
    size = max(0, room - 1)
    columns = []
    for key, span in zip(keys, widths):
        rows = board.rows[key]
        index = _index(board, key)
        start = _start(index, size)
        active = key == board.focus
        name = f"{LABELS[key]} ({board.counts[key]})"
        if active:
            name = "> " + name
        if rows:
            name += f" [{index + 1}/{len(rows)}]"
        entries = [name, *(f"{'> ' if active and i == index else '  '}{row.text}"
                           for i, row in enumerate(rows[start:start + size], start))]
        if not rows and size:
            entries.append("No tasks.")
        columns.append([line(entry, span) for entry in entries])
    if not wide:
        return columns[0]
    result = []
    gap = line(" | ", 3)
    space = line(" ", 1)
    for y in range(max(map(len, columns))):
        cells = ()
        for i, (column, span) in enumerate(zip(columns, widths)):
            piece = column[y] if y < len(column) else ()
            if i < len(columns) - 1:
                padding = span - sum(c.width for c in piece)
                piece += space * padding + gap
            cells += piece
        result.append(cells)
    return result


def render_rows(state, width, room, line):
    board = state.board
    if board.picker:
        items = _picker_items(board)
        pick = min(board.pick, max(0, len(items) - 1))
        size = room - 2
        start = _start(pick, size)
        content = [f"Pick a {board.picker}"]
        content.extend(f"{'>' if i == pick else ' '} {name or 'Follow active sprint'}"
                       for i, name in enumerate(items[start:start + size], start))
        content.append("↑↓ Move   Enter Pick   Esc Back")
        return [line(text, width) for text in content]
    if board.detail or board.answer:
        return _modal(board, width, room, line)
    scope = f"Sprint: {board.scope}" if board.scope else "All tasks | No active sprint"
    content = [line(scope, width)]
    for key in STRIPS:
        content.extend(_strip(board, key, width, line))
    if width + 1 < WIDE:
        counts = "  ".join(f"{LABELS[key]} {board.counts[key]}" for key in LANES
                           if key != board.lane)
        content.append(line(counts, width))
    foot = [board.notice] if board.notice else []
    foot.append("↑↓ Move   ←→ Lanes   Enter Open   s Sprint   p Project   v Task")
    foot.append("Squads, Insights, Knowledge, Settings  " +
                (board.url or "pm serve --status"))
    footer = _wrap(tuple(foot), width)
    # Reserve a lane heading on short terminals, then prioritize focused content.
    lane_room = max(1, room - len(footer) - len(content))
    if len(content) + lane_room + len(footer) > room:
        if board.focus in STRIPS:
            content = content[:1] + _strip(board, board.focus, width, line)
        else:
            content = content[:1]
        footer = footer[-max(1, room - len(content) - 2):]
        lane_room = max(1, room - len(footer) - len(content))
    content.extend(_lanes(board, width, lane_room, line))
    content.extend(line(text, width) for text in footer)
    return content[:room]


def render(state, width, height, theme=None):
    """The Board's rows, or None before its first poll."""
    if state.board is None:
        return None
    return render_rows(state, width, height, tui_frame.line)


SCREEN = tui_frame.Screen(
    key="b", name="Board", empty="No tasks.", render=render,
    handle_key=handle_key, refresh=refresh)
