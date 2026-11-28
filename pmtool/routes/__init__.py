"""The board server's JSON API, registered per feature module.

Each module in this package registers its routes with :func:`route`; the
server (``pmtool/server.py``) finds them all by listing the package, so a new
API route is a new module here (or a new function in its feature's module)
and never an edit to a shared dispatch chain. The ``pm serve`` docstring's
API table is built from the same registrations (:func:`api_doc`).

A route is a method plus a path below ``/api/`` whose ``<name>`` segments
match any one segment (handed to the handler in ``req.params``)::

    from pmtool.routes import HTTPError, route

    @route("GET", "widgets/<project>", query="limit=",
           doc="the project's widgets")
    def widgets(req):
        return {"widgets": list_widgets(req.conn, req.params["project"])}

A handler gets a :class:`Request` and returns the JSON body (status 200),
or ``(status, body, headers)``. Writes (any method but GET) are checked
before the handler runs: the ``Origin`` guard and the page token
(``X-PM-Token``, see ``pm serve``'s docstring), then the route's ``guard``
(if any, e.g. "loopback clients only"), then the body must be a JSON object
(``req.body``); DELETE routes take no body unless they say ``body=True``. Errors: raise :class:`HTTPError`; a ``KeyError`` is a
404 and a ``ValueError`` a 400. HEAD is answered by the GET route.
"""

import importlib
import pkgutil
import textwrap
import threading


class HTTPError(Exception):
    def __init__(self, status, message, headers=None, field=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}
        self.field = field


class Route:
    __slots__ = ("method", "path", "segments", "query", "doc", "handler",
                 "module", "guard", "body")

    def __init__(self, method, path, query, doc, handler, guard=None,
                 body=None):
        self.guard = guard
        # Whether a write reads a JSON body (all but DELETE, by default).
        self.body = (method not in ("GET", "DELETE")) if body is None else body
        self.method = method
        self.path = path
        self.segments = tuple(path.split("/"))
        self.query = query
        self.doc = doc
        self.handler = handler
        self.module = handler.__module__

    def match(self, parts):
        """{name: value} for the ``<name>`` segments, or None."""
        if len(parts) != len(self.segments):
            return None
        params = {}
        for want, got in zip(self.segments, parts):
            if want.startswith("<") and want.endswith(">"):
                params[want[1:-1]] = got
            elif want != got:
                return None
        return params

    def __repr__(self):
        return "<Route %s /api/%s (%s)>" % (self.method, self.path,
                                             self.module)


class Request:
    """What a handler gets: the server, the path's ``parts`` and
    ``params``, the ``query`` (last value of each key), the JSON ``body`` of
    a write, and ``conn``, a DB connection opened on first use and closed
    after the handler returns."""

    def __init__(self, server, parts, params, query, body=None,
                 client_address=None):
        self.client_address = client_address
        self.server = server
        self.parts = parts
        self.params = params
        self.query = query
        self.body = body
        self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            self._conn = self.server.connect()
        return self._conn

    def close(self):
        if self._conn is not None:
            # Once an hour of a server's life, on a connection that just
            # did a request's work (docs/storage.md, "Connection settings").
            from pmtool import db
            db.optimize(self._conn, every=db.OPTIMIZE_EVERY_S)
            self._conn.close()
            self._conn = None


_REGISTERED = []
_TABLE = None
_LOCK = threading.Lock()


def route(method, path, query="", doc="", guard=None, body=None):
    """Register the decorated function for ``METHOD /api/<path>``.
    ``query`` (e.g. ``"project=&sprint="``) and ``doc`` feed the API
    table in ``pm serve``'s docstring; ``guard(req)`` runs before the body
    is read (raise HTTPError to refuse); ``body`` says whether the request
    must carry a JSON object (default: yes for writes other than DELETE)."""
    def wrap(fn):
        _REGISTERED.append(Route(method.upper(), path, query, doc, fn,
                                 guard, body))
        return fn
    return wrap


def table():
    """Every registered route: the modules of this package in name order,
    each in the order it registers them."""
    global _TABLE
    with _LOCK:
        if _TABLE is None:
            for info in sorted(pkgutil.iter_modules(__path__),
                               key=lambda m: m.name):
                if not info.name.startswith("_"):
                    importlib.import_module(__name__ + "." + info.name)
            _TABLE = list(_REGISTERED)
            seen = set()
            for r in _TABLE:
                key = (r.method, r.segments)
                if key in seen:
                    raise RuntimeError("route %s /api/%s registered twice"
                                       % (r.method, r.path))
                seen.add(key)
    return _TABLE


def match(method, parts):
    """(route, params) for ``method`` on ``parts``, or None."""
    for r in table():
        if r.method == method:
            params = r.match(parts)
            if params is not None:
                return r, params
    return None


def find(method, path):
    """The route registered as ``method path`` (e.g. ``"GET", "info"``)."""
    for r in table():
        if r.method == method and r.path == path:
            return r
    raise KeyError("no route %s /api/%s" % (method, path))


def methods_for(parts):
    """The methods some route accepts on ``parts`` (empty: no such path)."""
    return {r.method for r in table() if r.match(parts) is not None}


def methods():
    """Every method some route uses (GET included)."""
    return {r.method for r in table()} | {"GET"}


def allow(methods_):
    """An ``Allow`` header value: GET and HEAD first, then the rest."""
    rest = sorted(set(methods_) - {"GET", "HEAD"})
    head = ["GET", "HEAD"] if "GET" in methods_ else []
    return ", ".join(head + rest)


def api_doc(indent=4, left=37, width=78):
    """The API table for ``pm serve``'s docstring, by path."""
    out = []
    order = {"GET": 0, "POST": 1, "PUT": 2, "PATCH": 3, "DELETE": 4}
    for r in sorted(table(), key=lambda r: (r.path.split("/")[0], len(
            r.segments), order.get(r.method, 9), r.path)):
        path = "/api/" + r.path + ("?" + r.query if r.query else "")
        head = "%s%-4s %s" % (" " * indent, r.method, path)
        if not r.doc:
            out.append(head)
            continue
        pad = indent + 5 + left
        lines = textwrap.wrap(" ".join(r.doc.split()), width - pad) or [""]
        if len(head) + 2 > pad:
            out.append(head)
            out += [" " * pad + ln for ln in lines]
        else:
            out.append(head.ljust(pad) + lines[0])
            out += [" " * pad + ln for ln in lines[1:]]
    return "\n".join(out)
