"""``POST /api/roadmap/<project>/run``: start, resume or retry the
roadmap's product owner run from the board (:mod:`pmtool.roadmap_run`;
docs/roadmap.md, section 13). The board writes as you: a message or
answers in the body are stored as typed and said first."""

from pmtool import db, lan_rules, roadmap as rm, roadmap_run, text_mask
from pmtool.routes import HTTPError, route


@route("POST", "roadmap/<project>/run", doc="""{} | {body} | {answers}:
       start the product owner run, or resume it (your message or answers
       first), or retry it after a failure; while it runs, a message or
       answers queue the next turn, and an empty body is refused (409);
       202 + {run, roadmap}""")
@lan_rules.agent_action("roadmap_run")
def post_run(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    body = req.body if isinstance(req.body, dict) else {}
    unknown = sorted(set(body) - {"body", "answers"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: body, answers)"
                        % ", ".join(unknown))
    if "body" in body and "answers" in body:
        raise HTTPError(400, "send a message or answers, not both")
    text = body.get("body")
    if text is not None and (not isinstance(text, str) or not text.strip()):
        raise HTTPError(400, "Write a message.", field="body")
    try:
        r = roadmap_run.run(req.conn, p, body=text,
                            answers=body.get("answers"),
                            hint=req.server.repo_hint,
                            db_path=req.server.db_path,
                            writer=text_mask.USER)
    except rm.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None
    v = rm.view(req.conn, p)
    v["run"] = r
    return 202, {"run": r, "roadmap": v}, None
