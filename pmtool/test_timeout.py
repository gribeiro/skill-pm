"""How long a project's tests may run before pm kills them: the project
pref ``test.timeout`` (whole seconds), set with ``pm project set
--test-timeout SECONDS`` or on the board (Settings > Project, "Test time
limit"); ``-`` (or ``null`` from the board) clears it.

Unset, the limit is :data:`DEFAULT` (900 seconds, what every path used
before). It applies to every path that runs the project's ``test_cmd``
or a squad type's check: ``pm merge`` (single, ``--into``, batches and
``--prepare``), ``pm review``, ``pm test`` and ``pm squad integrate``.
``pm test --timeout SECONDS`` still wins for that one run. A stored value
that is not a positive whole number (written with ``pm prefs set``) is
ignored: the default applies. The pref is an ordinary ``prefs`` row (no
schema change); a global ``test.timeout`` pref applies to projects that
have none of their own.
"""

from pmtool import gitops, prefs

KEY = "test.timeout"
DEFAULT = gitops.DEFAULT_TEST_TIMEOUT
MAX = 24 * 3600          # a day: anything longer is a mistake
RAISE_COMMAND = gitops.TIMEOUT_RAISE_COMMAND
CLEAR = "-"


def _problem(flag):
    if flag is None:  # the board's field
        return ("Enter a whole number of seconds from 1 to %d (for example "
                "1800 for 30 minutes), or leave it empty for the default of "
                "%d." % (MAX, DEFAULT))
    return ("%s must be a whole number of seconds from 1 to %d (for "
            "example 1800 for 30 minutes), or %s to go back to the default "
            "of %d" % (flag, MAX, CLEAR, DEFAULT))


def check(value, flag="--test-timeout"):
    """``value`` as whole seconds (an int, or a string of digits), else
    ValueError in plain words (naming ``flag``; None: the board's
    wording). ``None`` and ``"-"`` mean "clear" and come back as None."""
    if value is None:
        return None
    if isinstance(value, str):
        v = value.strip()
        if v == CLEAR:
            return None
        if not v.isdigit() or not v.isascii():
            raise ValueError(_problem(flag))
        value = int(v)
    elif isinstance(value, float) and not isinstance(value, bool) \
            and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 1 <= value <= MAX:
        raise ValueError(_problem(flag))
    return value


def stored(conn, project):
    """The project's own (or the global) limit in seconds, or None when
    none is set or the stored value isn't a usable whole number."""
    try:
        v = prefs.get_pref(conn, KEY, project)
    except KeyError:  # project not registered yet
        v = prefs.get_pref(conn, KEY)
    try:
        return check(v)
    except ValueError:
        return None


def seconds(conn, project, explicit=None):
    """The limit a test run of ``project`` uses: ``explicit`` (a command's
    own ``--timeout``) when given, else the setting, else :data:`DEFAULT`."""
    if explicit is not None:
        return explicit
    v = stored(conn, project)
    return DEFAULT if v is None else v


def for_ctx(ctx, explicit=None):
    return seconds(ctx.conn, ctx.project, explicit)


def set_seconds(conn, project, value, flag="--test-timeout"):
    """``pm project set --test-timeout`` (``value`` as :func:`check`
    takes it; None or ``-`` clears). Returns the limit now in force."""
    v = check(value, flag)
    if v is None:
        prefs.unset_pref(conn, "project", KEY, project)
    else:
        prefs.set_pref(conn, "project", KEY, v, project)
    return seconds(conn, project)


def payload(conn, project):
    """``{seconds, set, default}``: the limit in force, whether the project
    (or the global prefs) set it, and the default."""
    v = stored(conn, project)
    return {"seconds": DEFAULT if v is None else v, "set": v is not None,
            "default": DEFAULT}


def describe(n):
    """``900 seconds (15 minutes)``."""
    text = "%d second%s" % (n, "" if n == 1 else "s")
    if n >= 120 and n % 60 == 0:
        m = n // 60
        text += " (%s)" % ("%d minutes" % m if m < 120 or m % 60
                           else "%d hours" % (m // 60))
    return text


def fmt_line(p):
    """``pm project show``'s line for :func:`payload` ``p``."""
    if p["set"]:
        return "test time limit: %s" % describe(p["seconds"])
    return "test time limit: %s, the default (%s)" % (
        describe(p["seconds"]), RAISE_COMMAND)
