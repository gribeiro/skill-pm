"""``/api/theme-names``: every project's own theme pick in one answer.

The board keeps each project's pick (the project pref ``board.theme-name``)
at hand, so a switch to a project not shown yet applies its theme at once
(static/theme-name.js). It used to ask ``GET /api/prefs?project=`` once per
project (up to 50) at start; this is the one read-only answer instead.
"""

from pmtool.routes import route
from pmtool.storage import load_json

THEME_NAME_PREF = "board.theme-name"


def theme_names(conn):
    """``{project: id or None}`` for every project: its own
    ``board.theme-name`` pick, None without one (it follows the board's
    theme)."""
    rows = conn.execute(
        "SELECT p.name AS name, f.value AS value FROM projects p"
        " LEFT JOIN prefs f ON f.scope = 'project' AND f.project = p.name"
        " AND f.key = ? ORDER BY p.name", (THEME_NAME_PREF,)).fetchall()
    out = {}
    for r in rows:
        v = load_json(r["value"], None) if r["value"] is not None else None
        out[r["name"]] = v if isinstance(v, str) and v else None
    return out


@route("GET", "theme-names", doc="""``{key, projects: {name: id|null}}``:
       every project's own theme (its ``board.theme-name`` pref; null: it
       follows the board's theme), in one answer""")
def get_theme_names(req):
    return {"key": THEME_NAME_PREF, "projects": theme_names(req.conn)}
