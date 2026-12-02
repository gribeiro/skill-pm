"""``/api/projects/<name>/qa-budget``: the QA cap from the board (Settings >
Project > QA budget), through the same code as ``pm project set
--qa-budget`` (:func:`pmtool.qa.set_budget`).

The cap is the user's to change, up or down (``pmtool.qa``, "Who changes
the cap"): ``pm prefs`` and ``PUT /api/prefs`` never write ``qa.budget``,
an agent's ``pm project set --qa-budget`` is refused, and this route, the
board's own write with the page token, takes clients on this computer
only (``lan_rules.LOOPBACK_ONLY``: a device on the network can't lift the
cap on what agents here spend).

``GET`` is :func:`pmtool.qa.budget_payload`: ``{usd}`` (null: no cap).
``PUT {"usd": N}`` stores an amount in USD above 0; ``{"usd": null}`` (or
``""``) clears it. Logged as ``pref_set`` or ``pref_unset``. 400 bad value
(with ``field: "usd"``), 403 from the network, 404 unknown project.
"""

from pmtool import db, qa
from pmtool.routes import HTTPError, route


def _loopback_only(req):
    from pmtool import lan_rules
    lan_rules.loopback_only(req, "The QA budget can only be changed from "
                                 "this computer")


def _project(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return name


@route("GET", "projects/<name>/qa-budget", doc="""the QA cap: ``{usd}``
       (null: no cap); 404 unknown project""")
def get_qa_budget(req):
    return qa.budget_payload(req.conn, _project(req))


@route("PUT", "projects/<name>/qa-budget", guard=_loopback_only,
       doc="""{"usd": N|null}: ``pm project set --qa-budget`` from the
       board (null: no cap); the GET payload. Loopback clients only; 400
       bad value, 404 unknown project""")
def set_qa_budget(req):
    body = req.body
    unknown = sorted(k for k in body if k != "usd")
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: usd)"
                        % (", ".join(shown) or "?"))
    if "usd" not in body:
        raise HTTPError(400, "send usd: an amount in USD, or null for no "
                             "cap", field="usd")
    name = _project(req)
    v = body["usd"]
    if isinstance(v, str) and not v.strip():
        v = None   # an empty field
    elif isinstance(v, (str, bool)) or not (
            v is None or isinstance(v, (int, float))):
        v = float("nan")   # JSON numbers only
    try:
        qa.set_budget(req.conn, name, v, flag=False)
    except ValueError as e:
        raise HTTPError(400, str(e), field="usd") from None
    return qa.budget_payload(req.conn, name)
