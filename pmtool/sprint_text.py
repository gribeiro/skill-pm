"""A sprint's name and goal as one line a terminal shows safely
(multiline-sprint-goals-and-names).

A goal is one line of ``pm sprint list`` / ``show`` and ``pm status``
(and ``pmtool.milestone_cli`` maps those lines one per sprint), so a goal
stored with line breaks broke them. A name or goal holding ESC (a
terminal escape sequence) or a bidi control (which reorders what the
user reads) is not something a terminal should print raw either.

* At the door (:func:`pmtool.db.add_sprint`): a name with such characters
  is refused with :data:`NAME_REFUSAL`; a goal is cleaned to one line
  (:func:`one_line`) and :func:`goal_note` says so.
* On display, for what is already stored: :func:`one_line` too.
* In an error or status message (sprint-names-in-error-text-and-qa-plan):
  :func:`named`, the one helper every message that echoes a sprint name
  goes through (``tests/test_sprint_names_in_messages.py`` walks pmtool
  for a raw one). ``%r`` printed the name by ``repr`` for everyone; an
  agent reads it quoted by :mod:`pmtool.ref_fence` instead.

Only line breaks (all whitespace becomes one space), control characters
(category ``Cc``) and the bidi controls go; other invisible characters,
such as the zero-width joiner inside an emoji, stay. For an agent reader
:mod:`pmtool.ref_fence` quotes the text instead. Standard library only."""

import unicodedata

# The bidi embeddings, overrides, isolates and marks.
BIDI = frozenset("؜‎‏‪‫‬‭‮"
                 "⁦⁧⁨⁩")

NAME_REFUSAL = ("a sprint name can't hold control characters (such as ESC) "
                "or bidi controls: type it again without them")


def _unsafe(ch):
    return ch in BIDI or unicodedata.category(ch) == "Cc"


def has_unsafe(text):
    """True if ``text`` holds a control character other than whitespace,
    or a bidi control."""
    return any(_unsafe(ch) and not ch.isspace() for ch in str(text or ""))


def one_line(text):
    """``text`` on one line: every run of whitespace (line breaks too) is
    one space, control characters and bidi controls are removed."""
    s = "".join(" " if ch.isspace() else ch for ch in str(text or "")
                if ch.isspace() or not _unsafe(ch))
    return " ".join(s.split())


def named(name, user=None, quoted=True):
    """A sprint's name inside one of pm's messages, for the reader.

    For the user: ``repr`` when ``quoted`` (what ``%r`` printed: the
    stored name exactly, its control characters, line breaks and bidi
    controls escaped, so ``'S2\\x1b'`` is told from ``'S2'``); else
    :func:`one_line`, as the sprint's head line shows it. For an agent
    (``user`` False; None: :func:`pmtool.ref_fence.for_user` decides):
    :func:`pmtool.ref_fence.ident`, one word as it is, anything else
    quoted on one line without those characters. ``None`` stays ``None``
    unquoted (so ``named(x, quoted=False) or "no sprint"`` works)."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    if not user:
        return ref_fence.ident(name, user=False)
    if quoted:
        return repr(name)
    return None if name is None else one_line(name)


def goal_note(typed):
    """The sentence to print when ``add_sprint`` cleaned the goal ``typed``
    (it held a line break, a control character or a bidi control), else
    ``""``."""
    t = str(typed or "").strip()
    if not (has_unsafe(t) or any(ch in t for ch in "\n\r\x0b\x0c\x85\u2028\u2029")):
        return ""
    return ("The goal was put on one line (line breaks, control characters "
            "and bidi controls removed): a sprint goal is one line.")
