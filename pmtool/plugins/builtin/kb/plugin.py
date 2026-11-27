"""``/api/x/kb``: the knowledge base, read-only (built-in plugin ``kb``;
storage :mod:`pmtool.kb`, commands ``pm kb``, design
``docs/kb/design.md``).

The ``pm kb`` command itself is core (``pmtool/kb_cli.py``) so that a
plain ``pm`` command never builds a plugin kernel (``boot.CLI_PROVIDES``);
it asks :func:`pmtool.kb.enabled`, which reads this plugin's enable state,
and says the knowledge base is off when this plugin is disabled. These
routes are the board's: they exist only while the plugin is mounted.
"""

from pmtool import db, kb


def _project(req):
    project = req.params.get("project") or ""
    if db.get_project(req.conn, project) is None:
        raise KeyError("unknown project %r" % project)
    if not kb.enabled(req.conn, project):
        raise KeyError("the knowledge base is off for project %r" % project)
    return project


def _int(value, default):
    try:
        return max(1, min(100, int(value)))
    except (TypeError, ValueError):
        return default


# GET /api/x/kb/<project>[?q=WORDS&kind=problem|page&tag=T&task=SLUG
# &removed=1&limit=N]: the entries as `pm kb list --json` gives them
# ({project, entries}), or with q= as `pm kb search --json`
# ({project, query, results})
def entries(req):
    project = _project(req)
    q = req.query
    kind = q.get("kind") or None
    if q.get("q"):
        rows = kb.search(req.conn, project, q["q"], kind=kind,
                         limit=_int(q.get("limit"), 20))
        return {"project": project, "query": q["q"], "results": rows}
    rows = kb.list_entries(req.conn, project, kind=kind,
                           tag=q.get("tag") or None,
                           task=q.get("task") or None,
                           removed=q.get("removed") in ("1", "true"))
    return {"project": project, "entries": rows}


# GET /api/x/kb/<project>/<slug>[?history=1&markdown=1]: one entry as
# `pm kb show --json` gives it, plus `markdown` with markdown=1
def entry(req):
    project = _project(req)
    history = req.query.get("history") in ("1", "true")
    e = kb.get_entry(req.conn, project, req.params.get("slug") or "",
                     with_history=history)
    if req.query.get("markdown") in ("1", "true"):
        e["markdown"] = kb.entry_markdown(e, history=history)
    return e


def setup(api):
    api.route("GET", "{project}", entries)
    api.route("GET", "{project}/{slug}", entry)
