"""The opened task, as a sheet over the Board's lanes, and the actions on
a card (design B, "Lanes"). Drawing is pure; the writes are actions run
with a connection, as every screen's are.

Enter opens the selected card as a `tui_frame.Sheet` ("task", its slug)
over the dimmed board: the question waiting on you about it, if any, its
detail, notes, comment thread, runs and labels. It scrolls; Esc closes it
and the selection stays on the card. The actions, each calling what the
web board's route calls, as the user:

- `<` `>`: the previous or next lane; `S` `P` `A`: a menu of status,
  priority or owner. `routes.tasks.check_edit` and `apply_edit` (its
  `board_edit` event), as `POST /api/tasks/<project>/<slug>`, then
  `kb_spike.after_board_move`, as that route does after a move;
- `c`: a comment box (Enter posts, Ctrl+O starts a new line, Esc keeps
  the draft). `comments.add_comment(author="you")`, as `POST
  /api/comments/<project>/<slug>`;
- `z`: take back an answer its reader has not read. `needs_ask.undo`, as
  `POST /api/needs/<project>/undo`, without waking a squad's lead (as
  `pm task answer --undo`: starting an agent is not the terminal's);
- `/`: filter the cards by title and slug, in the cards already loaded
  (Enter keeps the filter, Esc puts back the one you had).

Text you type is stored as yours (`writer=text_mask.USER`). Each write
reads the task again inside its write transaction and refuses when the
task changed since it was drawn, or went.
"""

from dataclasses import replace
import os
import sys

from pmtool import comments, db, needs_ask, runs, text_mask, tui_keys
from pmtool import tui_board_view as view
from pmtool import tui_frame as F


STATUSES = ("backlog", "in_progress", "review", "blocked", "done")  # the web menu's order
MENUS = {"status": ("Status", STATUSES), "priority": ("Priority", ("P0", "P1", "P2")),
         "owner": ("Owner", ("pm", "worker", "you"))}
MENU_KEYS = {"S": "status", "P": "priority", "A": "owner"}
STALE = "Task changed. Look at it again."
GONE = "Task no longer exists."
BOX_ROWS = 6  # the comment box: its border, three lines of text and its keys
MENU_WIDTH = 26


def _b():
    return sys.modules["pmtool.tui_board"]


def _update(state, **fields):
    return replace(state, board=replace(state.board, **fields))


def is_open(state):
    sheet = state.sheet
    return sheet is not None and sheet.screen == "b" and sheet.kind == "task"


# Reading -----------------------------------------------------------------------

def load(conn, project, slug):
    """What the sheet shows of `slug`: {task, comments, runs}."""
    task = db.get_task(conn, project, slug)
    if task is None:
        return {"task": None, "comments": (), "runs": ()}
    return {"task": task, "comments": tuple(comments.list_comments(conn, project, slug)),
            "runs": tuple(runs.list_runs(conn, project, slug))}


def question(board, slug):
    """The question waiting on you about `slug`, or None."""
    return next((i for i in board.questions if i["task"]["slug"] == slug), None)


def filtered(cards, text):
    """The cards whose title or slug has every word of `text`."""
    words = text.lower().split()
    if not words:
        return cards
    return {lane: tuple(c for c in rows
                        if all(w in (c.title + " " + c.slug).lower() for w in words))
            for lane, rows in cards.items()}


def undoable(board, slug=None):
    """The slug whose answer `z` takes back: `slug`'s if it can be, else
    the latest that can (None when there is none)."""
    if slug and any(r["task"]["slug"] == slug for r in board.answered):
        return slug
    latest = max(board.answered, key=lambda r: (r["time"] or "", r["answer_id"]), default=None)
    return latest["task"]["slug"] if latest else None


# Drawing -----------------------------------------------------------------------

def _when(stamp):
    return (stamp or "")[:16].replace("T", " ")


def _question(board, item, width):
    part = min(board.part, len(item["questions"]) - 1) if board.ask == item["key"] else 0
    q = item["questions"][part]
    form = board.drafts.get(item["key"])
    age = view.ago(item["since"])
    asker = item["asker"]["label"] + " asks" + (f", {age}" if age else "") + ": "
    text = q["question"]
    if len(item["questions"]) > 1:
        text += f" (part {part + 1} of {len(item['questions'])})"
    said = _b().wrap((asker + text,), max(2, width - 2))
    rows = [F.row(("◉", "you"), " ", said[0])] + [F.row("  ", more) for more in said[1:]]
    options = _b()._options(q)[:9]
    picked = form.choices[part] if form else ()
    room = max((F.width_of(o["label"]) for o in options), default=0) + 2
    for i, option in enumerate(options, 1):
        on = option["label"] in picked
        if q.get("multi_select"):
            mark = "[x]" if on else "[ ]"
        else:
            mark = "(•)" if on else "( )"
        label = F.pad(F.row((option["label"], "reverse" if on else "plain")), room)
        rows.append(F.fit(F.row(" ", (str(i), "bold"), " ", (mark, "bold" if on else "plain"),
                                " ", label, (option.get("description") or "", "dim")), width))
    if form and form.confirm:
        rows += view.confirm_rows(form, width, 4)
    elif form and form.editing:
        rows.append(view._words_row(form, part, width))
    elif form and form.words[part].strip():
        rows.append(F.fit(F.row(" ", ("e", "bold"), (" “" + form.words[part] + "”",
                                                     "reverse")), width))
    return rows


def _run_row(record, width):
    out = F.row(f"Run {record['run']}")
    if record.get("model"):
        out += F.row((" · ", "dim"), record["model"])
    if record.get("finished") is None:
        out += F.row((" · ", "dim"), ("● running", "done"))
        age = view.since(record.get("started"))
    else:
        outcome = record.get("outcome") or "finished"
        out += F.row((" · ", "dim"), (outcome, "danger" if outcome in ("failed", "abandoned")
                                      else "plain"))
        seconds = record.get("seconds")
        age = f"{max(1, round(seconds / 60))} min" if seconds else ""
    if age:
        out += F.row((" · ", "dim"), (age, "dim"))
    return F.fit(out, width)


def content(board, slug, width):
    """The sheet's lines, each a row of at most `width` columns."""
    wrap = _b().wrap
    data = board.opened
    if data is None:
        return [F.row(("Loading…", "dim"))]
    task = data["task"]
    if task is None:
        return [F.row((GONE, "dim"))]
    out = [F.row((text, "bold")) for text in wrap((task["title"],), width)]
    facts = [slug, view.LABELS.get(task["status"], task["status"])]
    facts += [v for v in (task["priority"], task["owner"], task["sprint"], task.get("squad"))
              if v]
    out += [F.fit(" · ".join(facts), width, "dim"), ()]
    item = question(board, slug)
    if item is not None:
        out += _question(board, item, width) + [()]

    def section(title, paragraphs, empty):
        out.append(F.rule(width, title))
        lines = wrap(tuple(paragraphs), width) if paragraphs else ()
        out.extend(F.row(text) for text in lines) if lines else out.append(
            F.row((empty, "dim")))
        out.append(())

    section("Detail", [task["detail"]] if task["detail"] else [], "No detail.")
    section("Notes", [task["notes"]] if task["notes"] else [], "No notes.")
    thread = data["comments"]
    out.append(F.rule(width, f"Thread {len(thread)}" if thread else "Thread"))
    for c in thread:
        out.append(F.row((f"{c['author']} · {_when(c['created'])}", "dim")))
        out.extend(F.row(text) for text in wrap((c["body"],), width))
        out.append(())
    if not thread:
        out += [F.row(("No comments.", "dim")), ()]
    out.append(F.rule(width, "Runs"))
    out += [_run_row(r, width) for r in data["runs"]] or [F.row(("No runs yet.", "dim"))]
    out.append(())
    if task.get("labels"):
        section("Labels", [" · ".join(task["labels"])], "")
    return out


def _comment_box(draft, width):
    room = width - 4
    lines = draft.text.split("\n")
    before = draft.text[:draft.cursor]
    at = before.count("\n")
    column = len(before) - before.rfind("\n") - 1
    rows = []
    for i in range(max(0, at - 2), min(max(0, at - 2) + 3, len(lines))):
        if i != at:
            rows.append(F.row(lines[i]))
            continue
        head, tail = lines[i][:column], lines[i][column:]
        kept, used = [], 0
        for ch, columns in reversed(F.cells(head)):  # keep the cursor in view
            if used + columns > room - 1:
                break
            kept.append(ch)
            used += columns
        rows.append(F.row("".join(reversed(kept)), ("│", "cursor"), F.clip(tail, room)))
    rows += [()] * (3 - len(rows))
    rows.append(F.row(("Enter", "bold"), " Post   ", ("Ctrl+O", "bold"), " New line   ",
                      ("Esc", "bold"), " Keep the draft"))
    return F.box(width, BOX_ROWS, rows, title="Comment as you")


def _room(height, sheet):
    return max(1, height - 2 - (BOX_ROWS if sheet.draft is not None else 0))


def render_sheet(state, width, height, theme=None):
    """The task sheet: `height` rows of `width` columns."""
    board = state.board
    if board is None or not is_open(state):
        return []
    sheet = state.sheet
    inner = width - 4
    lines = content(board, sheet.ref, inner)
    room = _room(height, sheet)
    offset = min(sheet.offset, max(0, len(lines) - room))
    shown = lines[offset:offset + room]
    note = (f"Lines {offset + 1}-{offset + len(shown)} of {len(lines)}"
            if len(lines) > room else "")
    if sheet.draft is not None:
        shown = shown + [()] * (room - len(shown)) + _comment_box(sheet.draft, inner)
    rows = F.box(width, height, shown, title="Task", note=note, double=True,
                 style_name="bold")
    if board.menu:
        rows = overlay(rows, _menu_box(board), 2, 3)
    return rows


def _menu_box(board):
    title, values = MENUS[board.menu]
    current = board.menu_task[3] if board.menu_task else None
    rows = []
    for i, value in enumerate(values):
        if board.menu == "status":
            glyph, colour = F.MARKS[value]
            body = F.row((glyph, colour), " " + view.LABELS[value])
        elif board.menu == "priority":
            body = F.row((value, F.PRIORITY_STYLES[value]))
        else:
            body = F.row(value)
        here = i == board.menu_pick
        line = F.row(("›" if here else " ", "bold"), " ", (str(i + 1), "bold"), " ") + body
        if value == current:
            line += F.row(("  now", "dim"))
        line = F.fit(line, MENU_WIDTH - 4)
        rows.append(F.restyle(line, "reverse") if here else line)
    return F.box(MENU_WIDTH, len(rows) + 2, rows, title=title, style_name="bold")


def overlay(rows, piece, x, y):
    """`rows` with the rows of `piece` drawn over them from column x, row y."""
    rows = list(rows)
    for dy, value in enumerate(piece):
        if 0 <= y + dy < len(rows):
            rows[y + dy] = _splice(rows[y + dy], x, value)
    return rows


def _splice(value, x, piece):
    end = x + F.width_of(piece)
    tail, column = [], 0
    for r in value:
        for ch, columns in F.cells(r.text):
            if column >= end:
                tail.append(F.Run(ch, columns, r.style))
            elif column + columns > end:  # the tail of a wide character
                tail.append(F.Run(" " * (column + columns - end), column + columns - end,
                                  r.style))
            column += columns
    head = F.pad(F.clip(value, x), x) if x else ()
    return F.merge(head + tuple(piece) + tuple(tail))


def render(state, width, height, theme=None):
    """The Board's body, with a menu over the selected card when one is open."""
    rows = view.render(state, width, height, theme)
    board = state.board
    if board is None or not board.menu or is_open(state):
        return rows
    piece = _menu_box(board)
    x, y = view.card_place(board, width, height)
    below = y + 1
    if below + len(piece) > height:
        below = max(0, y - len(piece))
    return overlay(rows, piece, max(0, min(x + 4, width - MENU_WIDTH)), below)


def key_bar(state, width):
    board = state.board
    if board is None:
        return []
    B = _b()
    key = B.bar_key
    if F.width_of(board.notice) > width - 3:  # a long notice must not empty the bar
        cut = F.clip(board.notice, width - 3, ellipsis=True)
        state = _update(state, notice="".join(r.text for r in cut).rstrip())
        board = state.board
    notice = [("", board.notice, 0)] if board.notice else []
    if board.menu:
        count = len(MENUS[board.menu][1])
        return [("1-" + str(count), "Pick"), key("↑↓", "Move"), key("Enter", "Pick"),
                key("Esc", "Cancel")]
    if board.filtering:
        return [("/", board.query.text[:board.query.cursor] + "│"
                 + board.query.text[board.query.cursor:], 0), key("Enter", "Filter"),
                key("Esc", "Cancel"), key("Ctrl+U")]
    if not is_open(state):
        filter_ = []
        if board.query.text:
            filter_ = [("/", f'"{board.query.text}"', 0)]
            if B._draft(board) is None:  # else Esc clears the answer first
                filter_.append(key("Esc", "Clear", 1))
        rest = view.key_bar(state, width)  # it starts with the notice
        return rest[:len(notice)] + filter_ + rest[len(notice):]
    sheet = state.sheet
    if sheet.draft is not None:
        return notice + [key("Enter", "Post"), key("Ctrl+O"), key("Esc", "Keep the draft")]
    item = question(board, sheet.ref)
    form = board.drafts.get(item["key"]) if item else None
    if form and form.editing:
        return view.words_bar()
    if form and form.confirm:
        return view.confirm_bar(form, notice, True)
    keys = notice + [key("↑↓", "Scroll", 1)]
    if item:
        part = min(board.part, len(item["questions"]) - 1) if board.ask == item["key"] else 0
        count = min(9, len(_b()._options(item["questions"][part])))
        if count:
            keys.append((f"1-{count}" if count > 1 else "1", "Choose", 2))
        keys.append(key("e", rank=9))
        if view.has_answer(form):
            keys.append(key("Enter", "Send", 1))
    if board.opened and board.opened["task"]:
        keys += [key("S", rank=3), key("P", rank=4), key("A", rank=8),
                 key("c", "Your draft" if sheet.ref in board.comments else None, 5)]
        if any(r["task"]["slug"] == sheet.ref for r in board.answered):
            keys.append(key("z", rank=7))
    keys.append(key("Esc", "Close the sheet" if width >= F.WIDE else "Close", 1))
    return keys


# Keys ----------------------------------------------------------------------------

def open_sheet(state, slug, compose=False):
    """Open `slug` as a sheet; with `compose` its comment box is open."""
    board = state.board
    draft = board.comments.get(slug, tui_keys.Draft()) if compose else None
    state = replace(_update(state, notice="", opened=None),
                    sheet=F.Sheet("b", "task", slug, draft=draft))

    def fetch(conn, state):
        with db.read_tx(conn):
            data = load(conn, state.project, slug)
        return _update(state, opened=data) if is_open(state) else state
    return state, (fetch,)


def _close(state, width, height):
    slug = state.sheet.ref
    state = _update(replace(state, sheet=None), opened=None)
    return _b().select(state, slug, width, height), ()


def _scroll(state, step, width, height):
    sheet = state.sheet
    _, _, w, h = F.sheet_geometry(width, height)
    limit = max(0, len(content(state.board, sheet.ref, w - 4)) - _room(h, sheet))
    offset = max(0, min(limit, min(sheet.offset, limit) + step))
    return replace(state, sheet=replace(sheet, offset=offset)), ()


SEEN = ("title", "status", "priority", "owner", "updated")  # what a write checks


def _target(state):
    """(slug, the fields as drawn, title, task fields) of the card acted on."""
    board = state.board
    if is_open(state):
        task = board.opened["task"] if board.opened else None
        if task is None:
            return None
        return task["slug"], {k: task[k] or "" for k in SEEN}, task["title"], task
    card = _b().selected(board)
    if card is None:
        return None
    fields = {k: getattr(card, k) for k in SEEN}
    return card.slug, fields, card.title, fields


def _shown(field, value):
    return view.LABELS.get(value, value) if field == "status" else value


def edit(state, field, value):
    """Set one field of the card acted on, as the web board's edit does."""
    target = _target(state)
    if target is None:
        return state, ()
    slug, seen, title, _ = target

    def write(conn, state):
        from pmtool import kb_spike
        from pmtool.routes import HTTPError
        from pmtool.routes import tasks as task_routes
        name, after = title, None
        try:
            with db.write_tx(conn):
                now = db.get_task(conn, state.project, slug)
                if now is None:
                    raise LookupError(GONE)
                name, was = now["title"] or slug, now["status"]
                # `updated` has whole seconds: the fields drawn are compared too.
                if any((now[k] or "") != v for k, v in seen.items()):
                    raise LookupError(STALE)
                if now[field] == value:
                    notice = f"{name} already has {field} {_shown(field, value)}"
                else:
                    after = task_routes.apply_edit(conn, state.project, slug,
                                                   task_routes.check_edit({field: value}))
        except LookupError as exc:
            notice = str(exc)
        except (HTTPError, ValueError, KeyError) as exc:
            reason = getattr(exc, "message", None) or str(exc.args[0] if exc.args else exc)
            notice = (f"Couldn't move {name}: {reason}" if field == "status"
                      else f"Couldn't change {field} of {name}: {reason}")
        if after is not None:
            notice = (f"Moved {name} to {_shown(field, value)}" if field == "status" else
                      f"Assigned {name} to {value}" if field == "owner" else
                      f"Changed {field} of {name} to {value}")
            if field == "status":
                spike = kb_spike.after_board_move(conn, state.project, after, was,
                                                  state.repo_hint or os.getcwd())
                if spike and spike.get("text"):
                    notice += ". " + spike["text"]
        return _settle(conn, _update(state, notice=notice), slug)

    return state, (write,)


def _settle(conn, state, slug):
    """The board after a write: read again, the selection on `slug`."""
    state = _b().refresh(conn, state)
    if is_open(state):
        with db.read_tx(conn):
            state = _update(state, opened=load(conn, state.project, state.sheet.ref))
    notice = state.board.notice
    state = _b().select(state, slug, *state.board.size)
    return _update(state, notice=notice)  # selecting clears it


def move(state, step):
    target = _target(state)
    if target is None:
        return state, ()
    _, _, title, task = target
    lanes = view.LANES
    at = lanes.index(task["status"]) if task["status"] in lanes else 0
    if not 0 <= at + step < len(lanes):
        where = "first" if step < 0 else "last"
        return _update(state, notice=f"{title} is in the {where} lane already."), ()
    return edit(state, "status", lanes[at + step])


def post(state, slug, text):
    """Post `text` as your comment on `slug`."""
    if not text.strip():
        return _update(state, notice="Write a comment first."), ()

    def write(conn, state):
        try:
            with db.write_tx(conn):
                if db.get_task(conn, state.project, slug) is None:
                    raise LookupError(GONE)
                comments.add_comment(conn, state.project, slug, text, author="you",
                                     writer=text_mask.USER)
        except LookupError as exc:
            return _update(state, notice=str(exc))
        except ValueError as exc:
            return _update(state, notice=str(exc))
        kept = {k: v for k, v in state.board.comments.items() if k != slug}
        state = _update(state, comments=kept, notice="Comment posted.")
        if is_open(state) and state.sheet.ref == slug:
            state = replace(state, sheet=replace(state.sheet, draft=None, offset=1 << 30))
        return _settle(conn, state, slug)

    return state, (write,)


def take_back(state, slug):
    """Take back your answer on `slug` (`needs_ask.undo`)."""
    def write(conn, state):
        task = db.get_task(conn, state.project, slug)
        name = task["title"] if task else slug
        try:
            with db.write_tx(conn):
                needs_ask.undo(conn, state.project, slug, writer=text_mask.USER)
        except KeyError:
            notice = GONE
        except ValueError as exc:
            notice = f"Couldn't take it back: {exc}"
        else:
            notice = f"Took back your answer on {name}. It waits on you again."
        return _settle(conn, _update(state, notice=notice), slug)

    return state, (write,)


def _open_menu(state, field):
    target = _target(state)
    if target is None:
        return state, ()
    slug, seen, title, task = target
    values = MENUS[field][1]
    pick = values.index(task[field]) if task[field] in values else 0
    return _update(state, menu=field, menu_pick=pick, notice="",
                   menu_task=(slug, seen, title, task[field])), ()


def menu_key(state, key, dy):
    """Keys while a status, priority or owner menu is open."""
    board = state.board
    values = MENUS[board.menu][1]
    if key == "esc":
        return _update(state, menu="", menu_task=()), ()
    if dy:
        return _update(state, menu_pick=max(0, min(len(values) - 1, board.menu_pick + dy))), ()
    choice = None
    if key == "enter":
        choice = board.menu_pick
    elif isinstance(key, str) and len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(values):
        choice = int(key) - 1
    if choice is None:
        return state, ()
    field = board.menu
    state = _update(state, menu="", menu_task=())
    return edit(state, field, values[choice])


def filter_key(state, key):
    """Keys while the filter box is open: it narrows the lanes as you type."""
    board = state.board
    draft, outcome = tui_keys.box_key(board.query, key, multiline=False, limit=200)
    if outcome == "close":  # Esc puts back the filter you had, as on every screen
        return refilter(_update(state, filtering=False), board.query_before), ()
    if outcome:
        return _update(state, filtering=False), ()
    return refilter(state, draft), ()


def refilter(state, draft):
    """The lanes narrowed to `draft`; when the lane on show has no card
    left, the first lane that has one."""
    board = state.board
    cards = filtered(board.loaded, draft.text)
    lane = board.lane
    if not cards.get(lane):
        lane = next((key for key in view.LANES if cards.get(key)), lane)
    return _update(state, query=draft, cards=cards, cursors=_b()._reselect(board, cards),
                   scrolls={}, lane=lane)


def _compose_key(state, key):
    sheet = state.sheet
    # No limit here: a comment too long is refused with the store's words.
    draft, outcome = tui_keys.box_key(sheet.draft, key, multiline=True)
    if outcome == "close":
        comments_ = {**state.board.comments, sheet.ref: draft}
        return replace(_update(state, comments=comments_), sheet=replace(sheet, draft=None)), ()
    state = replace(state, sheet=replace(sheet, draft=draft))
    if outcome == "send":
        return post(state, sheet.ref, draft.text)
    return state, ()


def sheet_key(state, key, dy, width, height):
    """Keys while the task sheet is open; None for a key it does nothing with."""
    B = _b()
    board, sheet = state.board, state.sheet
    if sheet.draft is not None:
        return _compose_key(state, key)
    item = question(board, sheet.ref)
    form = board.drafts.get(item["key"]) if item else None
    if item is not None and board.ask != item["key"]:
        # The strip keeps its question until you act on this one here.
        if form is not None or key in ("e", "enter", "[", "]") or (
                isinstance(key, str) and len(key) == 1 and key in "123456789"):
            state = _update(state, ask=item["key"], part=0)
            board = state.board
    if form is not None and form.editing:
        return B._words_key(state, key)
    if form is not None and form.confirm:
        return B.confirm_key(state, form, key)
    page = max(1, height // 2)
    steps = {"pgup": -page, "pgdn": page, "home": -(1 << 30), "end": 1 << 30}
    if dy or key in steps:
        return _scroll(state, dy or steps[key], width, height)
    if key == "esc":
        return _close(state, width, height)
    if item is not None and isinstance(key, str) and len(key) == 1 and key in "123456789":
        return B._pick(state, int(key))
    if item is not None and key == "e":
        form = form or B._new_draft(state.board)
        part = min(state.board.part, len(item["questions"]) - 1)
        return B._with_draft(state, replace(form, editing=True,
                                            cursor=len(form.words[part])), notice="")
    if item is not None and key == "enter" and view.has_answer(form):
        return B._submit(state)
    if key in ("[", "]") and item is not None and len(item["questions"]) > 1:
        part = max(0, min(len(item["questions"]) - 1, board.part + (1 if key == "]" else -1)))
        return _update(state, part=part), ()
    # Keys the sheet does nothing with go to the shell: b a r n ? q work
    # here as on the lanes, and the rest do nothing.
    return _card_key(state, key)


def _card_key(state, key):
    """The actions on a card, in the sheet and on the board."""
    if key in ("<", ">"):
        return move(state, -1 if key == "<" else 1)
    if key in MENU_KEYS:
        return _open_menu(state, MENU_KEYS[key])
    target = _target(state)
    if key == "c" and target is not None:
        if is_open(state):
            draft = state.board.comments.get(target[0], tui_keys.Draft())
            return replace(state, sheet=replace(state.sheet, draft=draft)), ()
        return open_sheet(state, target[0], compose=True)
    if key == "z":
        # The sheet's own task; on the board the selected card's answer,
        # else the latest one that can still be taken back.
        here = target[0] if target else None
        slug = here if is_open(state) else undoable(state.board, here) or here
        return take_back(state, slug) if slug else (state, ())
    return None


def board_key(state, key):
    """The card actions and the filter on the board; None for other keys."""
    board = state.board
    if key == "/":
        return _update(state, filtering=True, query_before=board.query, notice=""), ()
    if key == "esc" and board.query.text:
        return refilter(_update(state, notice=""), tui_keys.Draft()), ()
    return _card_key(state, key)
