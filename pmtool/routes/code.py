"""``/api/code``: a task's git branch, commits and merge (``gitlinks``)."""

from pmtool import gitlinks
from pmtool.routes import route


@route("GET", "code/<project>", doc="""per-task card chips: {slug: {merged,
       into} or {commits, branch}} (``gitlinks``)""")
def project_code(req):
    return gitlinks.api(req.conn, req.parts, req.server.repo_hint)


@route("GET", "code/<project>/<slug>", doc="""the task's branch,
       ahead/behind, commits, diff stat, merge and a diff command; read-only
       git, ``available``/``reason`` when the repo can't be found""")
def task_code(req):
    return gitlinks.api(req.conn, req.parts, req.server.repo_hint)
