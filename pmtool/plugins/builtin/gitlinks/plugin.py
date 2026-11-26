"""``/api/x/gitlinks``: a task's git branch, commits and merge (``gitlinks``;
built-in plugin, the board module is ``static/code.js``)."""

from pmtool import gitlinks


# GET /api/x/gitlinks/<project>: per-task card chips: {slug: {merged,
# into} or {commits, branch}} (``gitlinks``)
def project_code(req):
    return gitlinks.api(req.conn, ["code"] + req.parts, req.repo_hint)


# GET /api/x/gitlinks/<project>/<slug>: the task's branch,
# ahead/behind, commits, diff stat, merge and a diff command; read-only
# git, ``available``/``reason`` when the repo can't be found
def task_code(req):
    return gitlinks.api(req.conn, ["code"] + req.parts, req.repo_hint)


def setup(api):
    # gitlinks' caches already key on the newest event: no event hook.
    api.route("GET", "{project}", project_code)
    api.route("GET", "{project}/{slug}", task_code)
