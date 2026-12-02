"""A sprint's name inside a sentence.

Sprints are often named "Sprint 3" already, so ``"Sprint %s" % name`` would
say "Sprint Sprint 3". :func:`sprint_label` adds the word only when the name
does not start with it (the board's ``static/sprint-label.js`` does the same).
The name is shown on one line without control characters or bidi controls
(:func:`pmtool.sprint_text.one_line`), whatever is stored: a message that
labels a sprint this way needs no other helper.
"""

import re

_STARTS = re.compile(r"\s*sprint\b", re.I)


def sprint_label(name, lower=False):
    """``"Sprint 3"`` stays ``"Sprint 3"``; ``"S2"`` becomes ``"Sprint S2"``
    (``"sprint S2"`` with ``lower``, for the middle of a sentence)."""
    from pmtool.sprint_text import one_line
    name = one_line(name)
    if _STARTS.match(name):
        return name
    return ("sprint " if lower else "Sprint ") + name
