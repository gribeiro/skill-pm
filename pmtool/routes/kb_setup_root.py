"""``GET /api/projects/<name>/kb-setup``: the repository pm's own knowledge
base page names (pmtool/kb_setup.py), for Settings > Project.

A project set up from the board alone has no repository pm could see: its
setup page says "not known yet" until a pm command that writes or reads
the knowledge base runs inside the repository (``pm project set``, ``pm kb
setup``, ``pm kb brief``). Settings says so instead of leaving it to the
page. Read-only; 404 unknown project.
"""

from pmtool import db
from pmtool.routes import HTTPError, route


@route("GET", "projects/<name>/kb-setup", doc="""``kb_setup.root_info``:
       {project, page, state, root, shown}; ``state`` known, unknown (the
       setup page says the repository is not known yet), none, removed or
       off; 404 unknown project""")
def get_kb_setup(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    from pmtool import kb_setup
    return kb_setup.root_info(req.conn, name)
