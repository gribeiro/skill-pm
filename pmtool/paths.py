"""Where pm keeps its own files (besides the DB).

One rule, used by the board server (``serve.json``, ``serve.log``), squads
and workers (``squads/``, ``workers/``) and the plugin kernel (``plugins/``,
``plugin-data/``): :func:`pmtool.home.pm_home` (``$PM_HOME`` if set, else
the folder of ``$PM_DB`` if set, else the SkillPM home: ``~/.skillpm``,
or the older ``~/.servicepm`` or ``~/.claude/pm`` until ``pm home migrate``
has moved it).

Through :func:`pmtool.install_guard.resolve`: code that is not the
installed app gets :class:`pmtool.install_guard.NotInstalledApp` here for
a real home, before any file under it is read or written (docs/storage.md,
"Which code may open the real database"). Standard library only.
"""


def pm_home():
    """pm's home folder (absolute, ``~`` expanded). Raises
    ``install_guard.NotInstalledApp`` for a real home this code may not
    touch."""
    from pmtool import install_guard
    return install_guard.resolve().home


def state_dir():
    """Where pm's runtime state lives; the same directory as
    :func:`pm_home`."""
    return pm_home()
