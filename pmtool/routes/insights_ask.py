"""``POST /api/insights/<project>/<insight>/ask``: ask the analyst about an
insight from the board (its Ask about this; :mod:`pmtool.insights_ask_run`,
docs/insights-store.md, section 14). The board asks as you: the question
is stored as typed (the page checks it with ``POST /api/secret-check``
first). The thread comes back on every read of the insight (``GET
.../current``: ``thread``, ``ask``, ``earlier``)."""

from pmtool import db, insights_ask_run as qr, insights_store as st, \
    lan_rules, text_mask
from pmtool.routes import HTTPError, route


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


@route("POST", "insights/<project>/<insight>/ask", doc="""{text}: ask the
       analyst about insight INSIGHT, as you; it answers under it from the
       same evidence, checked like the insight. 202 + {question: {id,
       text, by, asked, state (running, or failed with its reason when it
       could not start), answer, failure}, insight (with its thread)}; 400
       an empty question, the sixth one (at most 5 per insight), a folded
       insight, the assistant off; 404 unknown insight; 409 while the
       analyst answers this insight's last question""")
@lan_rules.agent_action("insights_ask")
def post_ask(req):
    p = _project(req)
    raw = req.params["insight"]
    if not raw.isdigit():
        raise HTTPError(404, "no insight %r" % raw)
    body = req.body if isinstance(req.body, dict) else {}
    unknown = sorted(set(body) - {"text"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: text)"
                        % ", ".join(unknown))
    text = body.get("text", "")
    if not isinstance(text, str):
        raise HTTPError(400, "text must be a string", field="text")
    try:
        st.get_insight(req.conn, p, int(raw))
    except (KeyError, ValueError) as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
    try:
        q = qr.ask(req.conn, p, int(raw), text, by=st.YOU,
                   writer=text_mask.USER, hint=req.server.repo_hint,
                   db_path=req.server.db_path)
    except st.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
    except ValueError as e:
        raise HTTPError(400, str(e), field="text") from None
    return 202, {"question": {k: q[k] for k in (
        "id", "text", "by", "asked", "state", "answer", "failure")},
        "insight": st.get_insight(req.conn, p, int(raw))}, None
