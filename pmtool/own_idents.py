"""Identifiers in pm's own code that its reads check on every call.

``text_mask.check_identifier`` compiles most of the masker's patterns the
first time a process uses it (about 13 ms of CPU). A few identifiers it is
asked about on every ``pm status`` or ``pm next`` are constants in pm's own
code, never typed by anyone: the ``from-user`` label those commands filter
by (``pmtool.request_waiting``) and the ``board.display`` pref the task
order reads (``pmtool.ranking``). :func:`check_identifier` returns those
as they are, without loading the masker; anything else goes to
``text_mask.check_identifier``. ``tests/test_startup_imports.py`` checks
that the masker passes every one, so the result is the one it would give.
Standard library only.
"""

# what (as check_identifier names it) -> the constants known to pass
KNOWN = {
    "label": frozenset({"from-user"}),
    "pref key": frozenset({"board.display"}),
}


def check_identifier(what, value):
    """``text_mask.check_identifier(what, value)``, without compiling the
    masker for a constant of :data:`KNOWN`."""
    if isinstance(value, str) and value in KNOWN.get(what, ()):
        return value
    from pmtool import text_mask
    return text_mask.check_identifier(what, value)
