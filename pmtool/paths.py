"""Where pm keeps its own files (besides the DB).

One rule, used by the board server (``serve.json``, ``serve.log``), squads
and workers (``squads/``, ``workers/``) and the plugin kernel (``plugins/``,
``plugin-data/``): :func:`pmtool.home.pm_home` (``$PM_HOME`` if set, else
the folder of ``$PM_DB`` if set, else the SkillPM home: ``~/.skillpm``,
or the older ``~/.servicepm`` or ``~/.claude/pm`` until ``pm home migrate``
has moved it). Standard
library only.
"""


def pm_home():
    """pm's home folder (absolute, ``~`` expanded)."""
    from pmtool import home
    return home.pm_home()


def state_dir():
    """Where pm's runtime state lives; the same directory as
    :func:`pm_home`."""
    return pm_home()
