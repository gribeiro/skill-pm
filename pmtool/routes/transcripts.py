"""Transcript routes: read a worker run's agent transcript (read-only).

The server opens only the path recorded for the run (or its compacted copy),
never a path from the request; see :mod:`pmtool.transcripts`.
"""

from pmtool import db, transcripts
from pmtool.routes import HTTPError, route
from pmtool.routes.core import int_param, require_task


@route("GET", "transcript/<project>/<slug>", query="run=&after=&limit=&tail=",
       doc="""a run's agent transcript (default: the latest run with one):
       {run, runs, state live|archived|missing, message, source, items,
       next, more, counts {messages, tool_calls, errors, output}, bytes};
       items of kind output are plain log lines, an exit item ends a run
       whose exit record exists; page with
       ``after`` = the last ``next``; ``tail`` = only the last N items;
       ``limit`` default 500, max 2000; secrets are masked""")
def get_transcript(req):
    project, slug = req.params["project"], req.params["slug"]
    require_task(req.conn, project, slug)
    q = req.query
    run = int_param(q, "run", None, 1)
    limit = min(int_param(q, "limit", transcripts.PAGE, 1),
                transcripts.PAGE_MAX)
    tail = int_param(q, "tail", None, 1)
    after = q.get("after") or None
    if after is not None:
        try:
            transcripts.parse_cursor(after)
        except ValueError as e:
            raise HTTPError(400, str(e)) from None
    try:
        return transcripts.get(req.conn, project, slug, run=run, after=after,
                               limit=limit, tail=tail)
    except KeyError as e:
        raise HTTPError(404, str(e).strip("'\"")) from None


@route("GET", "transcripts/<project>", doc="""{tasks: {slug: {run, open}}}:
       the tasks whose runs have a transcript recorded (the latest such run)""")
def list_transcripts(req):
    project = req.params["project"]
    if db.get_project(req.conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    return {"project": project,
            "tasks": transcripts.project_index(req.conn, project)}
