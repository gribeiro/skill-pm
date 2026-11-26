"""Where pm keeps its own files (besides the DB).

One rule, used by the board server (``serve.json``, ``serve.log``), squads
and workers (``squads/``, ``workers/``) and the plugin kernel (``plugins/``,
``plugin-data/``): ``$PM_HOME`` if set, else the directory holding the DB
(``~/.claude/pm`` by default, or the directory of a test's ``PM_DB``).
Standard library only; imports nothing from ``pmtool`` but ``db``.
"""

import os


def pm_home():
    """``$PM_HOME`` (absolute, ``~`` expanded), else the DB's directory."""
    home = os.environ.get("PM_HOME")
    if home:
        return os.path.abspath(os.path.expanduser(home))
    from pmtool import db
    return os.path.dirname(os.path.abspath(str(db.db_path())))


def state_dir():
    """Where pm's runtime state lives; the same directory as
    :func:`pm_home`."""
    return pm_home()
