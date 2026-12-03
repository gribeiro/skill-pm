"""The Board screen of pm tui (design B, "Lanes"): its data and its keys.

`tui_board_view` draws it. The state the task sheet builds on:

- `Board.cards[lane]`: the cards of each lane (`LANES`), as `Card`s in
  the board's own order; `Board.lane` is the lane on show (at 80 columns
  the current lane tab, when wide the focused column or the Blocked line).
- `Board.cursors[lane]`: the selected card's index in each lane, and
  `Board.scrolls[lane]`: the first card drawn in it. Each lane keeps its
  own; `selected(board)` is the Card under the selection, and
  `select(state, slug, width, height)` moves the selection to a card (in
  whatever lane it now is) and scrolls it into view.
- `Board.questions`: what waits on you, in the web board's order; `ask`
  the key of the one on show in the strip and `part` its sub-question;
  `drafts` the answers being written, by question key.

Enter on a card opens it as a sheet over the lanes, and the keys acting
on a card (`<` `>`, `S` `P` `A`, `c`, `z`, `/`) are `tui_board_sheet`'s.
`Board.loaded` holds every card read; `cards` those the filter keeps.
"""

from dataclasses import dataclass, field, replace
from functools import lru_cache
import os
import re

from pmtool import archive, db, needs_ask, ranking, runs, text_mask
from pmtool import tui_board_sheet as sheet
from pmtool import tui_board_view as view
from pmtool import tui_frame, tui_keys


LANES = view.LANES
LABELS = view.LABELS
_RANK = {"blocked": 0, "review": 1, "in_progress": 2, "backlog": 3}  # needs.js
_DISCARD = re.compile(r"\b(?:discard|drop|delete|throw away)\b", re.I)
_NEGATED = re.compile(r"\b(?:don['’]t|do not|never|without)\b", re.I)


@dataclass(frozen=True)
class Card:
    slug: str
    title: str
    status: str
    priority: str = ""
    owner: str = ""
    squad: str = ""
    run: int | None = None  # the open run's number
    since: str = ""  # when that run started
    needs: bool = False  # a question about it waits on you
    updated: str = ""  # the task's `updated` when read: a write checks it


@dataclass(frozen=True)
class Answer:
    """An answer being written to one question (all its parts)."""

    item: dict  # the question as it was when you started answering
    choices: tuple = ()
    words: tuple = ()
    cursor: int = 0  # in the words of the part on show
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
    cards: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    questions: tuple = ()
    running: int = 0
    slots: int = 0
    lane: str = "in_progress"
    cursors: dict = field(default_factory=dict)
    scrolls: dict = field(default_factory=dict)
    ask: str = ""
    part: int = 0
    drafts: dict = field(default_factory=dict)
    picker: str = ""
    pick: int = 0
    loaded: dict = field(default_factory=dict)  # every card read, unfiltered
    answered: tuple = ()  # your answers that can still be taken back
    opened: dict | None = None  # the open sheet's task, comments and runs
    menu: str = ""  # the status, priority or owner menu on show
    menu_pick: int = 0
    menu_task: tuple = ()  # (slug, updated, title, value) it acts on
    query: tui_keys.Draft = tui_keys.Draft()  # the filter's words
    filtering: bool = False
    query_before: tui_keys.Draft = tui_keys.Draft()  # the filter when `/` was pressed
    comments: dict = field(default_factory=dict)  # comment drafts kept, by slug
    notice: str = ""
    size: tuple = (80, 24)  # the window at the last key, for the key bar


# Reading -----------------------------------------------------------------

def _needs_rank(item):
    task = item["task"]
    return (_RANK.get(task["status"], 9), task["priority"] or "", task["slug"])


def _load(conn, project, scope):
    tasks, archived = archive.unarchived(conn, project)
    scoped = [t for t in tasks if scope is None or t["sprint"] == scope]
    ordered = ranking.order_for(conn, project, scoped)
    items, answered, _ = needs_ask.task_items(conn, project, hint=os.getcwd())
    ids = {t["id"] for t in scoped}
    items = sorted((i for i in items if i["task"]["id"] in ids), key=_needs_rank)
    answered = tuple(a for a in answered if a["task"]["id"] in ids and a["can_undo"])
    needs = {i["task"]["slug"] for i in items}
    by_task = runs.runs_by_task(conn, project)
    open_runs, running = {}, 0
    for task in (*tasks, *archived):
        for run in by_task.get(task["id"], ()):
            if run["finished"] is None:
                running += 1
                open_runs[task["slug"]] = run
    cards = {lane: [] for lane in LANES}
    for t in ordered:
        run = open_runs.get(t["slug"])
        cards.setdefault(t["status"], []).append(Card(
            t["slug"], t["title"], t["status"], t["priority"] or "",
            t["owner"] or "", t.get("squad") or "",
            run["run"] if run else None, run["started"] if run else "",
            t["slug"] in needs, t["updated"]))
    cards = {lane: tuple(rows) for lane, rows in cards.items()}
    return cards, db.count_tasks(scoped), tuple(items), running, answered


def _index(board, lane):
    return min(board.cursors.get(lane, 0), max(0, len(board.cards.get(lane, ())) - 1))


def selected(board):
    """The Card under the selection, or None in an empty lane."""
    rows = board.cards.get(board.lane, ())
    return rows[_index(board, board.lane)] if rows else None


def _reselect(board, cards):
    cursors = {}
    for lane, old in board.cards.items():
        before = _index(board, lane)
        if old:
            slug = old[before].slug
            cursors[lane] = next((i for i, c in enumerate(cards.get(lane, ()))
                                  if c.slug == slug), before)
    return cursors


def question_index(board):
    """The index in `questions` of the one on show."""
    keys = [item["key"] for item in board.questions]
    return keys.index(board.ask) if board.ask in keys else 0


def current(board):
    """(item, part) on show in the strip, or (None, 0)."""
    if not board.questions:
        return None, 0
    item = board.questions[question_index(board)]
    return item, min(board.part, len(item["questions"]) - 1)


def refresh(conn, state):
    """Poll the project; keep the selection, the question and the drafts.

    It runs on every screen, so the Board's tab shows what waits on you
    wherever you are; it reads only when the project's events moved.
    """
    board = state.board
    if board is None or board.project != state.project:
        board = Board(state.project)
    project = board.project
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
            loaded, counts, questions, running, answered = _load(conn, project, scope)
            cards = sheet.filtered(loaded, board.query.text)
            same = board.scope == scope and board.event != -1
            cursors = _reselect(board, cards) if same else {}
            lane = board.lane
            if not same and not cards.get(lane):
                lane = next((key for key in LANES if cards.get(key)), lane)
            keys = [item["key"] for item in questions]
            ask = board.ask
            if ask not in keys:
                at = question_index(board) if board.questions else 0
                ask = keys[min(at, len(keys) - 1)] if keys else ""
            part = board.part if ask == board.ask else 0
            drafts = {k: v for k, v in board.drafts.items() if k in keys}
            opened = (sheet.load(conn, project, state.sheet.ref)
                      if sheet.is_open(state) else None)
            slots = (db.get_project(conn, project) or {}).get("max_workers") or 0
            board = replace(board, event=event, scope=scope,
                            sprints=tuple(s["name"] for s in sprints),
                            cards=cards, loaded=loaded, answered=answered,
                            counts=counts, questions=questions,
                            running=running, slots=slots, lane=lane,
                            cursors=cursors, scrolls=board.scrolls if same else {},
                            ask=ask, part=part, drafts=drafts, opened=opened)
    return replace(state, board=board) if board is not state.board else state


# Keys ----------------------------------------------------------------------

Key = tui_frame.Key
_CARD = ("S P A", "Status, priority, owner")
_ANSWER = ("1-9 e", "Answer, your words")
# The Board's one key table: its key bar (tui_board_view, tui_board_sheet)
# and its section of the keys page are both drawn from it. Arrows move;
# letters act, so h j k l are not keys here (h is the Roadmap's Removed).
KEYS = tui_frame.key_table(
    Key("←→", "Lane", group=("←→ ↑↓", "Lane, card")),
    Key("↑↓", "Card", group=("←→ ↑↓", "Lane, card")),
    Key("Enter", "Open", "Open the card, send an answer"),
    Key("< >", "Move card", "Move the card a lane"),
    Key("S P A", _CARD[1], group=_CARD),
    Key("S", "Status", group=_CARD), Key("P", "Priority", group=_CARD),
    Key("A", "Owner", group=_CARD),
    Key("1-9", "Answer", group=_ANSWER),
    Key("e", "Your words", group=_ANSWER),
    Key("[ ]", "Question", "Previous, next question"),
    Key("c", "Comment", group=("c z /", "Comment, take back, filter")),
    Key("z", "Take back", group=("c z /", "Comment, take back, filter")),
    Key("/", "Filter", group=("c z /", "Comment, take back, filter")),
    Key("PgUp PgDn", "Page", "A page of cards"),
    Key("Home End", "", "First, last card"),
    Key("Esc", "Back", "Back; clear answer, filter"),
    Key("s", "Sprint", group=("s p", "Sprint, project")),
    Key("p", "Project", group=("s p", "Sprint, project")),
    # Keys only a prompt or a box shows (its key bar says what they do).
    Key("y", "Send anyway"), Key("Ctrl+O", "New line"), Key("Ctrl+U", "Clear"),
)


def bar_key(keys, label=None, rank=None):
    """A key bar entry from the Board's key table."""
    return tui_frame.bar_entry(KEYS, keys, rank, label)


def _update(state, **fields):
    return replace(state, board=replace(state.board, **fields)), ()


def _options(question):
    return tuple(o for o in question["options"] if not o.get("open"))


def _draft(board):
    item, _ = current(board)
    return board.drafts.get(item["key"]) if item else None


def _with_draft(state, form, **fields):
    board = state.board
    drafts = dict(board.drafts)
    if form is None:
        drafts.pop(board.ask, None)
    else:
        drafts[form.item["key"]] = form
    return _update(state, drafts=drafts, **fields)


def _new_draft(board):
    item, _ = current(board)
    size = len(item["questions"])
    return Answer(item, choices=((),) * size, words=("",) * size)


def _submit(state):
    board = state.board
    form = _draft(board)
    item = form.item
    data = [{"selected": list(selected), "other": words}
            for selected, words in zip(form.choices, form.words)]
    seen = {"ask_id": item["ask_id"], "updated": item["task"]["updated"]}
    warning = _warning(item, data)
    if warning and not form.confirm:
        return _with_draft(state, replace(form, confirm=warning, editing=False),
                           notice="")

    def write(conn, state):
        try:
            with db.write_tx(conn):
                now = db.get_task(conn, state.project, item["task"]["slug"])
                if now is None or any(now[name] != item["task"][name] for name in
                                      ("branch", "status", "owner", "sprint")):
                    raise needs_ask.Stale("Task changed.")
                result = needs_ask.answer(
                    conn, state.project, item["key"], data, writer=text_mask.USER,
                    confirm=bool(form.confirm), seen=seen, hint=os.getcwd())
        except needs_ask.NeedsConfirm as exc:
            return _with_draft(state, replace(form, confirm=exc.text), notice="")[0]
        except (needs_ask.Stale, KeyError):
            state = _with_draft(state, None,
                                notice="Question changed. Read it again.")[0]
        except ValueError as exc:
            return _with_draft(state, replace(form, confirm=""), notice=str(exc))[0]
        else:
            state = _with_draft(state, None,
                                notice=f"Answer saved. {result['said']}".strip())[0]
        return refresh(conn, state)

    return state, (write,)


def _warning(item, data):
    picked = [option for question, answer in zip(item["questions"], data)
              for option in _options(question)
              if option["label"] in answer["selected"]]
    for option in picked:
        if option.get("confirm"):
            return option["confirm"]
    if any(needs_ask.says_merge(option["label"]) for option in picked):
        return "This answer asks for the work to be merged."
    # Structured questions have no effect metadata. Their labels may still
    # ask the reader to discard work, just as they may ask for a merge.
    for option in picked:
        label = option["label"]
        if _DISCARD.search(label) and not _NEGATED.search(label):
            return "This answer asks for work to be thrown away."
    return ""


def _pick(state, number):
    board = state.board
    item, part = current(board)
    question = item["questions"][part]
    options = _options(question)
    if not 1 <= number <= len(options):
        return state, ()
    form = _draft(board) or _new_draft(board)
    label = options[number - 1]["label"]
    chosen = form.choices[part]
    if question.get("multi_select"):
        chosen = (tuple(o for o in chosen if o != label) if label in chosen
                  else (*chosen, label))
    else:
        chosen = () if chosen == (label,) else (label,)
    choices = (*form.choices[:part], chosen, *form.choices[part + 1:])
    words = form.words
    if _single(item, question) and chosen:
        words = (*words[:part], "", *words[part + 1:])
    return _with_draft(state, replace(form, choices=choices, words=words),
                       notice="")


def _single(item, question):
    # A structured question takes a choice or your words, not both.
    return item["kind"] == "ask" and not question.get("multi_select")


def _words_key(state, key):
    board = state.board
    form = _draft(board)
    item, part = current(board)
    typed = form.words[part]
    draft = tui_keys.Draft(typed, min(form.cursor, len(typed)))
    draft, outcome = tui_keys.box_key(draft, key, multiline=False, limit=1000)
    if outcome == "close":
        return _with_draft(state, replace(form, editing=False))
    words = (*form.words[:part], draft.text, *form.words[part + 1:])
    choices = form.choices
    if _single(item, item["questions"][part]) and draft.text:
        choices = (*choices[:part], (), *choices[part + 1:])
    form = replace(form, words=words, choices=choices, cursor=draft.cursor)
    if outcome == "send":
        state = _with_draft(state, replace(form, editing=False))[0]
        return _submit(state)
    return _with_draft(state, form)


def _step_question(state, step):
    board = state.board
    places = [(item["key"], p) for item in board.questions
              for p in range(len(item["questions"]))]
    if not places:
        return state, ()
    item, part = current(board)
    at = places.index((item["key"], part)) + step
    at = max(0, min(at, len(places) - 1))
    return _update(state, ask=places[at][0], part=places[at][1], notice="")


def _picker_items(board):
    return board.projects if board.picker == "project" else (None, *board.sprints)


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
                             cursors={}, scrolls={}, notice="")
        return changed, (refresh,)
    return None


def _move_card(state, target, width, height):
    board = state.board
    rows = board.cards.get(board.lane, ())
    if not rows:
        return state, ()
    target = max(0, min(target, len(rows) - 1))
    return _update(state, cursors={**board.cursors, board.lane: target},
                   scrolls={**board.scrolls, board.lane: view.scroll_for(
                       board, board.lane, target, width, height)}, notice="")


def select(state, slug, width, height):
    """Select the card `slug` in the lane it is in, scrolled into view."""
    board = state.board
    for lane, rows in board.cards.items():
        for i, card in enumerate(rows):
            if card.slug == slug:
                state = _update(state, lane=lane)[0]
                return _move_card(state, i, width, height)[0]
    return state


def handle_key(state, key, width, height):
    """Handle a Board key, or return None to pass it to the shell."""
    board = state.board
    if board is None:
        return None
    if board.size != (width, height):
        state = _update(state, size=(width, height))[0]
        board = state.board
    if key == "resize":
        return state, ()
    dx = {"left": -1, "right": 1}.get(key, 0)
    dy = {"up": -1, "down": 1}.get(key, 0)
    if board.picker:
        return _picker_key(state, key, dy)
    if board.menu:
        return sheet.menu_key(state, key, dy)
    if board.filtering:
        return sheet.filter_key(state, key)
    if sheet.is_open(state):
        return sheet.sheet_key(state, key, dy, width, height)
    form = _draft(board)
    if form is not None and form.editing:
        return _words_key(state, key)
    if form is not None and form.confirm:
        return confirm_key(state, form, key)
    answering = view.can_answer(board, width, height)
    if answering and isinstance(key, str) and key in "123456789" and len(key) == 1:
        return _pick(state, int(key))
    if answering and key == "e":
        form = form or _new_draft(board)
        _, part = current(board)
        return _with_draft(state, replace(form, editing=True,
                                          cursor=len(form.words[part])), notice="")
    if answering and key == "enter" and view.has_answer(form):
        return _submit(state)
    if form is not None and key == "esc":
        return _with_draft(state, None, notice="")
    if key in ("[", "]"):
        return _step_question(state, -1 if key == "[" else 1)
    acted = sheet.board_key(state, key)
    if acted is not None:
        return acted
    if dx:
        at = LANES.index(board.lane) if board.lane in LANES else 0
        return _update(state, lane=LANES[max(0, min(at + dx, len(LANES) - 1))],
                       notice="")
    page = max(1, view.lane_room(board, width, height) // 3)
    moves = {"up": -1, "down": 1, "pgup": -page, "pgdn": page}
    cursor = _index(board, board.lane)
    if key in moves:
        return _move_card(state, cursor + moves[key], width, height)
    if key in ("home", "end"):
        return _move_card(state, 0 if key == "home" else 1 << 30, width, height)
    if key == "p":
        def load_projects(conn, state):
            state = refresh(conn, state)
            projects = state.board.projects
            return _update(state, pick=projects.index(state.project)
                           if state.project in projects else 0)[0]

        return _update(state, picker="project", pick=0, notice="")[0], (load_projects,)
    if key == "s":
        return _update(state, picker="sprint", notice="", pick=(
            board.sprints.index(board.sprint) + 1 if board.sprint in board.sprints else 0))
    card = selected(board)
    if card is not None and key == "enter":
        return sheet.open_sheet(state, card.slug)
    return None


def confirm_key(state, form, key):
    """Keys while "y Send anyway  Esc Cancel" asks: it takes every key, and
    `n` cancels as Esc does, as every screen's confirm does."""
    if key == "y":
        return _submit(state)
    if key in ("esc", "n"):
        return _with_draft(state, replace(form, confirm=""))
    return state, ()


def active_form(state):
    """The answer the keys act on: the open sheet's question's, else the
    strip's."""
    board = state.board
    if sheet.is_open(state):
        item = sheet.question(board, state.sheet.ref)
        return board.drafts.get(item["key"]) if item else None
    return _draft(board)


def modal(state):
    """True while a text box, a menu or a confirm takes every key."""
    board = state.board
    if board is None or board.picker:
        return False
    if board.menu or board.filtering or (sheet.is_open(state) and state.sheet.draft is not None):
        return True
    form = active_form(state)
    return bool(form and (form.editing or form.confirm))


def badge(state):
    """What waits on you: the questions in the Needs-you strip."""
    return len(state.board.questions) if state.board is not None else 0


@lru_cache(maxsize=12)
def wrap(paragraphs, width):
    """Paragraphs cut into lines of `width` display columns."""
    wrapped = []
    width = max(2, width)
    for paragraph in paragraphs:
        for text in tui_frame.ESCAPE.sub("", paragraph).split("\n"):
            row, used = [], 0
            for ch, columns in tui_frame.cells(text):
                if used + columns > width:
                    # Break after the last space when there is one.
                    space = max((i for i, c in enumerate(row) if c == " "), default=-1)
                    if 0 < space:
                        wrapped.append("".join(row[:space]))
                        row = row[space + 1:]
                    else:
                        wrapped.append("".join(row))
                        row = []
                    used = sum(tui_frame.width_of(c) for c in row)
                if ch == " " and not row and wrapped:
                    continue  # no space at the start of a wrapped line
                row.append(ch)
                used += columns
            wrapped.append("".join(row))
    return tuple(wrapped)


HELP = tui_frame.help_rows(KEYS)

SCREEN = tui_frame.Screen(
    key="b", name="Board", render=sheet.render, handle_key=handle_key,
    refresh=refresh, modal=modal, key_bar=sheet.key_bar, badge=badge, help=HELP,
    render_sheet=sheet.render_sheet)
