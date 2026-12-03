"""A project hidden from the board (``projects.hidden``, settings-hide-
projects; docs/storage.md, "Hidden projects").

Display only: a hidden project is left out of the board's Project picker
and of what All projects adds up or lists (pmtool/static/projects-shown.js
on the page; ``GET /api/needs`` and ``GET /api/events?hidden=0`` on the
server). Its tasks, sprints, runs and knowledge base are untouched, its PM
and workers keep running, and every pm command works on it by name;
``pm project list`` prints it marked hidden.

Only the user hides or shows a project: on the board (Settings > Projects
on the board, a write with the page token) or with ``pm project set
--hidden`` / ``--no-hidden`` at a terminal. An agent is refused, as for
the QA cap (:func:`pmtool.plugin_trust.trust_problem`).
"""

REFUSAL = ("Hiding a project from the board is the user's choice, so no "
           "agent changes it, the PM included (%s). Ask the user to turn "
           "'Show on the board' on or off in the board's Settings > "
           "Projects on the board, or to run pm project set --hidden (or "
           "--no-hidden) at a terminal")
MARK = " (hidden)"


def refusal():
    """Why this process may not hide or show a project (an agent runs it,
    or it has no terminal), or None: the user at a terminal (or a test
    with a temp database and ``PM_PLUGIN_TRUST=1``)."""
    from pmtool import plugin_trust
    why = plugin_trust.trust_problem()
    return REFUSAL % why if why else None


def label(row):
    """The project's name as ``pm project list`` prints it."""
    return row["name"] + (MARK if row.get("hidden") else "")
