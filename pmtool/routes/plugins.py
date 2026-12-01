"""Plugin routes on the board server (docs/plugins/design.md, "Board").

Thin: the logic is in :mod:`pmtool.plugins.board`, imported on use, so a
broken plugin system can only break these routes, never the route table.
A plugin's own routes live under ``/api/x/<plugin>/``; the route table
matches whole paths, so there is one registration per depth (up to
``board.MAX_DEPTH`` segments after the plugin name).
"""

from pmtool.routes import route

MAX_DEPTH = 6  # pmtool.plugins.board.MAX_DEPTH (not imported: see above)


def _board():
    from pmtool.plugins import board
    return board


def _loopback_only(req):
    # pmtool.lan_rules.LOOPBACK_ONLY: never a network device, logged in or
    # not; then the plugin system's own address check.
    from pmtool import lan_rules
    lan_rules.refuse_network(req, "plugins can only be changed from this "
                                  "machine")
    _board().loopback_only(req)


@route("GET", "plugins", doc="""installed plugins (name, version, origin,
       enabled, status, error), the board modules and stylesheets of
       the mounted ones, and reserved_keys: {keys: [{key, where}],
       go_keys: [{key, what}]}, the board's own keys""")
def plugins(req):
    return _board().payload()


@route("PUT", "plugins/<name>", guard=_loopback_only, doc="""{"enabled":
       bool}: enable or disable an installed plugin (Settings; loopback
       clients only; adding plugins is `pm plugin add`)""")
def set_plugin(req):
    unknown = sorted(set(req.body) - {"enabled"})
    if unknown:
        raise ValueError("unknown field(s): %s (allowed: enabled)"
                         % ", ".join(unknown))
    return _board().set_enabled(req.conn, req.params["name"],
                                req.body.get("enabled"))


def _get(req):
    return _board().dispatch(req, "GET")


def _post(req):
    return _board().dispatch(req, "POST")


def _put(req):
    return _board().dispatch(req, "PUT")


for _depth in range(MAX_DEPTH + 1):
    _path = "x/<plugin>" + "".join("/<p%d>" % i for i in range(1, _depth + 1))
    _doc = ("a mounted plugin's routes, any depth up to %d segments; writes "
            "from loopback clients only" % MAX_DEPTH) if _depth == 0 else ""
    route("GET", _path, doc=_doc)(_get)
    route("POST", _path, guard=_loopback_only, doc=_doc)(_post)
    route("PUT", _path, guard=_loopback_only, doc=_doc)(_put)
