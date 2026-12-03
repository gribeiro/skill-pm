"""``/api/model-slots/<project>``: worker slots per model from the board
(Settings > Project > Slots per model), through the same code as ``pm
project slots`` (:mod:`pmtool.model_slots`).

``GET`` is ``pm project slots --json``: ``{project, max_workers, pools:
[{model: null | NAME, slots, running, free, ready, ready_count}]}``, the
shared pool first. ``POST {"model": NAME, "slots": N}`` gives a registered
model N slots of its own (0..32); ``{"model": NAME, "slots": null}`` puts it
back in the shared pool. Logged as ``pref_set``/``pref_unset`` of
``workers.model_slots``. 400 bad value (with ``field``), 404 unknown
project.
"""

from pmtool import db, model_slots
from pmtool.routes import HTTPError, route


def _project(req):
    name = req.params["project"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return name


@route("GET", "model-slots/<project>", doc="""worker slots per model:
       ``{project, max_workers, pools: [{model, slots, running, free,
       ready, ready_count}]}`` (``model`` null: the shared pool), as ``pm
       project slots --json``; 404 unknown project""")
def get_model_slots(req):
    return model_slots.payload(req.conn, _project(req))


@route("POST", "model-slots/<project>", doc="""{"model": NAME, "slots":
       N|null}: ``pm project slots NAME N|-`` from the board (null: back
       to sharing max_workers); the GET payload. 400 bad value, 404 unknown
       project""")
def set_model_slots(req):
    body = req.body
    unknown = sorted(k for k in body if k not in ("model", "slots"))
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: model, slots)"
                        % (", ".join(shown) or "?"))
    name = _project(req)
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        raise HTTPError(400, "send model: a registered model's name",
                        field="model")
    if "slots" not in body:
        raise HTTPError(400, "send slots: a number from 0 to %d, or null to "
                             "share max_workers again" % model_slots.MAX,
                        field="slots")
    v = body["slots"]
    if isinstance(v, str) and not v.strip():
        v = None   # an empty field
    elif v is not None and (isinstance(v, (str, bool)) or
                            not isinstance(v, (int, float))):
        v = "?"    # JSON numbers only
    try:
        count = None if v is None else model_slots.check_count(v)
    except ValueError as e:
        raise HTTPError(400, str(e), field="slots") from None
    try:
        out = model_slots.set_count(req.conn, name, model.strip(), count)
    except ValueError as e:
        raise HTTPError(400, str(e), field="model") from None
    return dict(model_slots.payload(req.conn, name), changed=out)
