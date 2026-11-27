"""Task templates for the board (pmtool/task_templates.py).

``GET /api/templates?project=`` lists them with their skeletons (the
project's repository adds its ``.pm/templates/tasks/``, found as the other
git-aware routes find it); ``POST /api/tasks`` with ``template`` applies one
through :func:`apply`, the same function ``pm task add --template`` uses.
"""

from pmtool import gitlinks, task_templates
from pmtool.routes import HTTPError, route


def _repo(req, project):
    if not project:
        return None
    try:
        return gitlinks.repo_for(req.conn, project, req.server.repo_hint)
    except Exception:  # noqa: BLE001 - no repo: built-in and user ones only
        return None


@route("GET", "templates", query="project=", doc="""task templates
       (built-in, user, and the project's repository's): ``{templates:
       [{name, origin, description, title_prefix, priority, owner, labels,
       body, headings, blanks}], warnings}``""")
def list_templates(req):
    project = (req.query.get("project") or "").strip()
    templates, warnings = task_templates.load_all(_repo(req, project))
    return {"templates": [task_templates.summary(t, body=True)
                          for t in templates.values()],
            "warnings": warnings}


def apply(req, project, body):
    """The new task's {title, detail, priority, owner, labels} from the
    request ``body``'s ``template`` (400 with field ``template`` if there
    is no such template)."""
    name = body["template"].strip()
    try:
        tpl = task_templates.get(name, _repo(req, project))
    except KeyError as e:
        raise HTTPError(400, str(e.args[0]), field="template") from None
    return task_templates.apply(
        tpl, body.get("title", ""), body.get("detail", ""),
        body.get("priority") or None, body.get("owner") or None)
