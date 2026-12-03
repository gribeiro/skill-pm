"""How the Board screen draws (design B, "Lanes"); pure, no curses.

Layout, top to bottom, inside the shell's tab bar and key bar:

- the sprint band: name, progress bar and facts;
- the Needs-you strip, a double box you answer in (question, choices,
  "[ ] Question 1 of 12"); when wide it lists three questions;
- at 80 columns lane tabs and the cards of one lane; from `WIDE` the four
  lanes side by side, each a box, with Blocked as one line above them.

How it falls back ("How B falls back" in docs/spikes/tui-design-mockups.md):
from 60 to 79 columns cards are one line and the strip one line, its
choices on the key bar; below 60 the lane tabs become "◂ In progress 5 ▸";
below 20 rows the strip folds into "◉ 12" in the band.

A card's title wraps once, at a space, when it does not fit; its second
line is cut with "…". One-line cards (below 80 columns) cut the title.
"""

from datetime import datetime, timezone
from functools import lru_cache
import sys

from pmtool import tui_frame as F


LANES = ("backlog", "in_progress", "review", "done", "blocked")
COLUMNS = LANES[:4]  # side by side when wide; Blocked is the line above
LABELS = {"backlog": "Backlog", "in_progress": "In progress", "review": "Review",
          "done": "Done", "blocked": "Blocked"}
EMPTY = {"backlog": "Nothing in the backlog.", "in_progress": "Nothing in progress.",
         "review": "Nothing waits for review.", "done": "Nothing done yet.",
         "blocked": "Nothing is blocked."}
WIDE = F.WIDE
CARDS = 80  # from here a card has its meta line
TALL = 20  # from here the strip is a box


def _b():
    return sys.modules["pmtool.tui_board"]


# Geometry, shared with the keys ------------------------------------------

def can_answer(board, width, height):
    """The strip is on show, so the answer keys work."""
    return bool(board.questions) and height >= TALL


def has_answer(form):
    return bool(form) and (any(form.choices) or any(w.strip() for w in form.words))


def _strip_rows(board, width, height):
    if not board.questions:
        return 1 if height >= TALL else 0  # "✓ Nothing waits on you."
    if not can_answer(board, width, height):
        return 0
    if width >= WIDE:
        return min(3, len(board.questions)) + 4
    return 4 if width >= CARDS else 3


def _parts(board, width, height):
    """(strip rows, lanes top, lanes rows) inside the body."""
    body = height - 2
    strip = _strip_rows(board, width, height)
    top = 1 + strip + 1  # band, strip, then lane tabs or the Blocked line
    return strip, top, max(0, body - top)


def lane_room(board, width, height):
    """Rows the cards of one lane have."""
    rows = _parts(board, width, height)[2]
    return max(0, rows - 2) if width >= WIDE else rows


def _card_width(width, lane):
    if width < WIDE:
        return width
    return _column_widths(width)[COLUMNS.index(lane)] - 2


def _column_widths(width):
    base, extra = divmod(width, len(COLUMNS))
    return [base + (i >= len(COLUMNS) - extra) for i in range(len(COLUMNS))]


@lru_cache(maxsize=32)
def _heights(cards, width, full):
    """Rows of each card, its gap after it included."""
    if not full:
        return (1,) * len(cards)
    room = width - 7
    # The title's lines, the meta line and the gap after the card.
    return tuple(len(F.card(width, c.title, c.status, c.priority, wrap=True)) + 2
                 if F.width_of(c.title) > room else 3 for c in cards)


def _window(heights, start, cursor, room):
    """The first card drawn so `cursor` stays in view."""
    start = max(0, min(start, cursor))
    while start < cursor and sum(heights[start:cursor + 1]) - 1 > room:
        start += 1
    # Pull earlier cards back in when the lane was scrolled further than
    # it needs to be (after a resize or when cards went).
    while start > 0 and sum(heights[start - 1:]) - 1 <= room:
        start -= 1
    return start


def scroll_for(board, lane, cursor, width, height):
    """The lane's scroll position that keeps card `cursor` in view."""
    cards = board.cards.get(lane, ())
    if lane == "blocked" and width >= WIDE:
        return 0
    heights = _heights(cards, _card_width(width, lane), width >= CARDS)
    return _window(heights, board.scrolls.get(lane, 0), cursor,
                   lane_room(board, width, height))


def card_place(board, width, height):
    """(x, y) in the body of the selected card's first line."""
    strip, top, _ = _parts(board, width, height + 2)
    lane = board.lane
    if width >= WIDE and lane == "blocked":
        return 2, top - 1
    cards = board.cards.get(lane, ())
    cursor = _b()._index(board, lane)
    full = width >= CARDS and lane_room(board, width, height + 2) >= 2
    heights = _heights(cards, _card_width(width, lane), full)
    start = scroll_for(board, lane, cursor, width, height + 2)
    y = top + sum(heights[start:cursor])
    if width < WIDE:
        return 0, y
    return sum(_column_widths(width)[:COLUMNS.index(lane)]) + 1, y + 1


def lane_count(board, lane):
    """A lane's count: its cards in view while the filter is on."""
    return len(board.cards.get(lane, ())) if board.query.text else board.counts.get(lane, 0)


# Small pieces ----------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


def _minutes(stamp):
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    return max(0, int((_now() - then).total_seconds() // 60))


def since(stamp):
    """"6 min", "2 h", "3 d" since an ISO time."""
    minutes = _minutes(stamp)
    if minutes is None:
        return ""
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 24 * 60 else f"{minutes // 1440} d"


def ago(stamp):
    """"12m ago", "1h ago", "2d ago": the strip's short form."""
    minutes = _minutes(stamp)
    if minutes is None:
        return ""
    if minutes < 1:
        return "now"
    if minutes < 60:
        return f"{minutes}m ago"
    return f"{minutes // 60}h ago" if minutes < 24 * 60 else f"{minutes // 1440}d ago"


def _meta(card):
    bits = [card.owner] if card.owner else []
    if card.squad:
        bits.append(card.squad)
    if card.run is not None:
        bits.append((f"● run {card.run}", "done"))
        age = since(card.since)
        if age:
            bits.append(age)
    if card.needs:
        bits.append(("◉ needs you", "you"))
    return bits


def _card(card, width, full, chosen):
    if full:
        return F.card(width, card.title, card.status, card.priority, _meta(card),
                      selected=chosen, wrap=True)
    return F.card(width, card.title, card.status, card.priority, selected=chosen)


def _quiet(text, width):
    return F.fit(F.row("  ", (text, "dim")), width)


# The band and the strip ------------------------------------------------------

def _band(board, width, height):
    counts = board.counts
    done, total = counts.get("done", 0), counts.get("total", 0)
    blocked, review = counts.get("blocked", 0), counts.get("review", 0)
    title = board.scope or "All tasks"
    running = (f"{board.running} running", "done" if board.running else "dim")
    stuck = (f"{blocked} blocked", "danger" if blocked else "dim")
    folded = bool(board.questions) and not can_answer(board, width, height)
    lead = [(f"◉ {len(board.questions)}", "you bold")] if folded else []
    quiet = [] if board.questions or height >= TALL else [("nothing waits on you", "dim")]
    if not total:
        facts = lead + [("no tasks yet", "dim")]
    elif width >= WIDE:
        slots = F.row(running, (f" ({board.slots} slots)", "dim")) if board.slots else running
        facts = lead + [f"{done} of {total} done", slots, stuck,
                        (f"{review} in review", "you" if review else "dim"), *quiet]
    else:
        facts = lead + [f"{done}/{total} done", running, stuck, *quiet]
    if width >= WIDE:
        keys = F.row(("s", "bold"), " Sprint  ", ("p", "bold"), " Project")
        prefix = "Sprint " if board.scope else ""
        return F.sprint_band(width, prefix + title, done, total, [*facts, keys],
                             bar=40, gap="  ", sep="  ·  ")
    return F.sprint_band(width, title, done, total, facts)


def _choice_row(question, form, part, width):
    """"1 Panes   2 Columns   e Your words   Enter Send", tightened to fit."""
    picked = form.choices[part] if form else ()
    words = form.words[part] if form else ""
    options = _b()._options(question)
    for gap, words_label, send in (("   ", "Your words", True), ("  ", "Your words", True),
                                   ("  ", "Your words", False), ("  ", "Words", False)):
        out = ()
        for i, option in enumerate(options[:9], 1):
            look = "reverse" if option["label"] in picked else "plain"
            out += F.row(gap, (str(i), F.style("bold", look)), (" " + option["label"], look))
        if words.strip():
            out += F.row(gap, ("e", "bold reverse"), (" “" + words + "”", "reverse"))
        else:
            out += F.row(gap, ("e", "bold"), " " + words_label)
        if send:
            out += F.row(gap, ("Enter", "bold"), " Send")
        if F.width_of(out) <= width:
            break
    return F.fit(out, width)


def _words_row(form, part, width):
    text = form.words[part]
    cursor = min(form.cursor, len(text))
    head = F.row("   ", ("Your words", "bold"), "  ")
    before, after = text[:cursor], text[cursor:]
    room = width - F.width_of(head) - 1
    shown = before
    while F.width_of(shown) > room:  # keep the cursor in view
        shown = shown[1:]
    return F.fit(head + F.row(shown, ("│", "cursor"), after), width)


def confirm_rows(form, width, rows):
    """The warning and "y Send anyway  Esc Cancel" in at most `rows` rows:
    the warning wraps; when it is longer still its end is cut, never the
    keys."""
    keys = F.row("   ", ("y", "bold"), " " + _b().KEYS["y"].bar + "  ", ("Esc", "bold"),
                 " Cancel")
    words = list(_b().wrap((form.confirm,), max(2, width - 3)))
    out = [F.row("   ", (text, "warn bold")) for text in words]
    if F.width_of(out[-1] + keys) <= width and len(out) <= rows:
        out[-1] += keys
    elif len(out) < rows:
        out.append(keys)
    else:
        out = out[:rows]
        room = width - F.width_of(keys)
        out[-1] = F.clip(out[-1] + F.row((" " + " ".join(words[rows:]), "warn bold")),
                         room, ellipsis=True) + keys
    return [F.fit(value, width) for value in out]


def _action_row(board, width):
    item, part = _b().current(board)
    form = board.drafts.get(item["key"])
    if form and form.confirm:
        return confirm_rows(form, width, 1)[0]
    if form and form.editing:
        return _words_row(form, part, width)
    return _choice_row(item["questions"][part], form, part, width)


def _question_text(item, part):
    question = item["questions"][part]["question"] if item["questions"] else item["question"]
    return f"{item['task']['title']} — {question}"


def _strip(board, width, height):
    rows = _strip_rows(board, width, height)
    item, part = _b().current(board)
    index = _b().question_index(board)
    total = len(board.questions)
    note = f"[ ] Question {index + 1} of {total}"
    if len(item["questions"]) > 1:
        note += f", part {part + 1} of {len(item['questions'])}"
    inner = width - 4
    if width >= WIDE:
        shown = rows - 4
        start = max(0, min(index - shown // 2, total - shown))
        content = []
        for i in range(start, start + shown):
            other = board.questions[i]
            here = i == index
            age = ago(other["since"])
            text = _question_text(other, part if here else 0)
            left = F.row(("› " if here else "  ", "bold"),
                         (text, "bold" if here else "plain"))
            room = inner - F.width_of(age) - 2
            content.append(F.fit(F.fit(left, room) + F.row("  ", (age, "dim")), inner))
        content += [(), _action_row(board, inner)]
    elif width >= CARDS:
        form = board.drafts.get(item["key"])
        content = (confirm_rows(form, inner, 2) if form and form.confirm
                   else [_question_text(item, part), _action_row(board, inner)])
    else:
        form = board.drafts.get(item["key"])
        content = [_action_row(board, inner) if form and (form.confirm or form.editing)
                   else _question_text(item, part)]
    return F.box(width, rows, content, title=f"◉ Needs you {total}", note=note,
                 double=True, style_name="you bold")


# Lanes ---------------------------------------------------------------------

def _lane_rows(board, lane, width, room, focused, full):
    """The cards of one lane in `room` rows, and a note on what is out of
    view ("↑ 2 · ↓ 5 more")."""
    cards = board.cards.get(lane, ())
    if not cards and board.query.text:
        return [_quiet(f'No card here matches "{board.query.text}".', width)], ""
    if not cards:
        whole = not board.counts.get("total")
        text = "No tasks in this sprint yet." if whole else EMPTY[lane]
        if whole and width >= 60:
            return [F.fit(F.row("  ", (text, "dim"), " ", ("s", "bold"),
                                (" picks another sprint.", "dim")), width)], ""
        return [_quiet(text, width)], ""
    full = full and room >= 2
    heights = _heights(cards, width, full)
    cursor = _b()._index(board, lane)
    start = _window(heights, board.scrolls.get(lane, 0), cursor, room)
    rows, end = [], start
    for i in range(start, len(cards)):
        piece = _card(cards[i], width, full, focused and i == cursor)
        if len(rows) + len(piece) > room:
            break
        rows += piece
        end = i + 1
        if full:
            rows.append(F.fit("", width))
    above, below = start, len(cards) - end
    bits = ([f"↑ {above}"] if above else []) + ([f"↓ {below} more"] if below else [])
    return rows[:room], " · ".join(bits)


def _lane_tabs(board, width, hint):
    lanes = [(LABELS[lane], lane_count(board, lane)) for lane in LANES]
    at = LANES.index(board.lane) if board.lane in LANES else 0
    natural = 1 + sum(F.width_of(f"{name} {count}") + 2 for name, count in lanes) + len(lanes) - 1
    if width < 60 or natural > width:
        name, count = lanes[at]
        tabs = F.row(" ", ("◂ " if at else "  ", "dim"), (f"{name} {count}", "reverse bold"),
                     (" ▸" if at < len(lanes) - 1 else "", "dim"))
        natural = F.width_of(tabs)
    else:
        tabs = F.lane_tabs(natural, lanes, at)
    tail = F.row((hint, "dim"), " ") if hint else ()
    if natural + F.width_of(tail) + 1 > width:
        tail = ()
    return F.fit(F.pad(tabs, width - F.width_of(tail)) + tail, width)


def _narrow_lanes(board, width, room):
    rows, hint = _lane_rows(board, board.lane, width, room, True, width >= CARDS)
    return _lane_tabs(board, width, hint), rows


def _blocked_line(board, width):
    cards = board.cards.get("blocked", ())
    focused = board.lane == "blocked"
    head = F.row(" ", (f"Blocked {lane_count(board, 'blocked')}",
                       "reverse bold" if focused else "bold"), " ", ("▸", "dim"), " ")
    if not cards:
        return F.fit(head + F.row((EMPTY["blocked"], "dim")), width)
    cursor = _b()._index(board, "blocked")
    pieces = []
    for i, card in enumerate(cards):
        look = "reverse" if focused and i == cursor else "plain"
        pieces.append(F.row(("✖", F.style("danger", look)), (" " + card.title, look)))
    start, room = 0, width - F.width_of(head)
    while start < cursor and sum(F.width_of(p) + 2 for p in pieces[start:cursor + 1]) + 3 > room:
        start += 1
    out = head + (F.row(("… ", "dim")) if start else ())
    for i, piece in enumerate(pieces[start:]):
        out += (F.row("  ") if i else ()) + piece
    return F.fit(out, width)


def _columns(board, width, rows):
    widths = _column_widths(width)
    out = [()] * rows
    for lane, span in zip(COLUMNS, widths):
        focused = lane == board.lane
        mark, colour = F.MARKS[lane]
        cards, hint = _lane_rows(board, lane, span - 2, max(0, rows - 2), focused, True)
        title = F.row((mark, colour), (f" {LABELS[lane]} {lane_count(board, lane)}",
                                       "bold" if focused else "plain"))
        box = F.box(span, rows, cards, title=title, note=(hint, "dim") if hint else "",
                    double=focused, style_name="bold" if focused else "plain", pad_x=0)
        out = [a + b for a, b in zip(out, box)]
    return out


# Other bodies ------------------------------------------------------------------

def _picker(board, width, room):
    items = _b()._picker_items(board)
    pick = min(board.pick, max(0, len(items) - 1))
    size = max(1, room - 2)
    start = max(0, min(pick - size + 1, len(items) - size)) if len(items) > size else 0
    rows = []
    for i, name in enumerate(items[start:start + size], start):
        label = name or "Follow the active sprint"
        rows.append(F.restyle(F.fit(F.row("› " + label), width - 4), "reverse")
                    if i == pick else F.row("  " + label))
    if not items:
        rows = [F.row(("Loading…", "dim"))]
    return F.box(width, min(room, max(len(rows), 1) + 2), rows,
                 title=f"Pick a {board.picker}", double=True, style_name="bold")


def render(state, width, height, theme=None):
    """The Board's body: `height` rows of exactly `width` columns."""
    board = state.board
    blank = F.fit("", width)
    if board is None:
        return [_quiet("Loading the board…", width)] + [blank] * (height - 1)
    window = height + 2
    rows = [_band(board, width, window)]
    if board.picker:
        rows += _picker(board, width, height - 1)
    else:
        strip, _, lanes = _parts(board, width, window)
        if strip and not board.questions:
            rows.append(F.fit(F.row("  ", ("✓", "done"), (" Nothing waits on you.", "dim")),
                              width))
        elif strip:
            rows += _strip(board, width, window)
        if width >= WIDE:
            rows.append(_blocked_line(board, width))
            rows += _columns(board, width, lanes)
        else:
            tabs, cards = _narrow_lanes(board, width, lanes)
            rows.append(tabs)
            rows += cards
    rows = [F.fit(value, width, ellipsis=False) for value in rows[:height]]
    return rows + [blank] * (height - len(rows))


# The key bar ---------------------------------------------------------------------

def confirm_bar(form, notice, shown):
    """The key bar while an answer asks to be confirmed: "y Send anyway
    Esc Cancel", as every screen's confirm reads; the warning too when
    it is not on show above."""
    key = _b().bar_key
    words = [] if shown else [("", form.confirm, 2)]
    return notice + words + [key("y", rank=0), key("Esc", "Cancel", 1)]


def words_bar():
    """The key bar while "Your words" is being written."""
    key = _b().bar_key
    return [key("Enter", "Send"), key("Esc", "Keep the draft"), key("Ctrl+U")]


def key_bar(state, width):
    board = state.board
    if board is None:
        return []
    data = _b()
    key = data.bar_key
    notice = [("", board.notice, 0)] if board.notice else []
    if board.picker:
        return notice + [key("↑↓", "Move"), key("Enter", "Pick"), key("Esc", "Cancel")]
    item, part = data.current(board)
    form = board.drafts.get(item["key"]) if item else None
    answering = item is not None and can_answer(board, width, board.size[1])
    if form and form.editing:
        return words_bar()
    if form and form.confirm:
        return confirm_bar(form, notice, answering)
    places = sum(len(i["questions"]) for i in board.questions)
    lane = board.cards.get(board.lane, ())
    moves = [key("←→", rank=3)] + ([key("↑↓", rank=3)] if len(lane) > 1 else [])
    sending = has_answer(form)
    open_ = [key("Enter", rank=4)] if lane and not sending else []
    if lane:  # the actions on a card (tui_board_sheet)
        open_ += [key("< >", "Move card to the next lane" if width >= WIDE else None, 5),
                  key("S P A", rank=6)]
    later = [key("/", rank=7)] + ([key("z", rank=4)] if board.answered else [])
    step = [key("[ ]", rank=2)] if places > 1 else []
    if not answering:
        taller = [("", "A taller window shows the questions", 4)] if item else []
        return notice + moves + open_ + taller + later
    options = data._options(item["questions"][part])
    send = [key("Enter", "Send", 1), key("Esc", "Clear", 2)] if sending else []
    if width < CARDS:
        choices = [(str(i), o["label"], 1) for i, o in enumerate(options[:9], 1)]
        choices += [key("e", "Words", 1)]
        return notice + choices + send + step + moves + open_ + later
    count = min(9, len(options))
    answer = [(f"1-{count}" if count > 1 else "1", data.KEYS["1-9"].bar, 2)] if count else []
    return notice + moves + open_ + answer + send + step + later
