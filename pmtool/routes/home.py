"""``/api/home``: where pm keeps its data, for Settings > Data
(``pmtool.home_migrate.status``, as ``pm home status --json``). Read-only:
moving the data needs the board server stopped, so the page only shows
the command (``pm home migrate``).

A server ``pm serve --ensure`` started has ``PM_DB`` set by its launcher;
the reason shown is what the user's own environment held then
(``home.as_launched``), not that ``PM_DB``."""

from pmtool import home, home_migrate
from pmtool.routes import route


@route("GET", "home", doc="""``pm home status --json``: {home, db, source,
       why, state, migration_available, command, journal, migrated,
       warnings, ...}""")
def get_home(req):
    return home_migrate.status(home.as_launched())
