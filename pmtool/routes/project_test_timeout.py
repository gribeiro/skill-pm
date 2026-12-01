"""``/api/projects/<name>/test-timeout``: the project's test time limit
from the board (Settings > Project), through the same code as ``pm project
set --test-timeout`` (:mod:`pmtool.test_timeout`).

``GET`` is :func:`pmtool.test_timeout.payload`: ``{seconds, set,
default}``. ``PUT {"seconds": N}`` stores a whole number of seconds from 1
to a day; ``{"seconds": null}`` goes back to the default (900). The write
is a project pref (``test.timeout``), logged as ``pref_set`` or
``pref_unset``. 400 bad value (with ``field: "seconds"``), 404 unknown
project.
"""

from pmtool import db, test_timeout
from pmtool.routes import HTTPError, route


def _project(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return name


@route("GET", "projects/<name>/test-timeout", doc="""the test time limit:
       ``{seconds, set, default}``; 404 unknown project""")
def get_test_timeout(req):
    return test_timeout.payload(req.conn, _project(req))


@route("PUT", "projects/<name>/test-timeout", doc="""{"seconds": N|null}:
       ``pm project set --test-timeout`` (null: back to the default); the
       GET payload. 400 bad value, 404 unknown project""")
def set_test_timeout(req):
    body = req.body
    unknown = sorted(k for k in body if k != "seconds")
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: seconds)"
                        % (", ".join(shown) or "?"))
    if "seconds" not in body:
        raise HTTPError(400, "send seconds: a whole number, or null for "
                             "the default", field="seconds")
    name = _project(req)
    v = body["seconds"]
    if isinstance(v, str):  # JSON numbers only; "" from an empty field
        v = None if not v.strip() else v
        if v is not None:
            raise HTTPError(400, test_timeout._problem(None),
                            field="seconds")
    try:
        test_timeout.set_seconds(req.conn, name, v, flag=None)
    except ValueError as e:
        raise HTTPError(400, str(e), field="seconds") from None
    return test_timeout.payload(req.conn, name)
