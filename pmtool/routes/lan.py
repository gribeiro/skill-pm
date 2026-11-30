"""Network access to the board (`pm serve --lan`, docs/lan.md): its state
for Settings > Network and ``pm serve --status``, and the controls that
close it. Opening it is never offered here: only the user, from a terminal
(``pmtool/lan_serve.py``)."""

import threading

from pmtool.routes import route


def _primary(req):
    return getattr(req.server, "primary", req.server)


@route("GET", "lan", doc="""{lan, passcode_set, this_device}: ``lan`` is
       null when the board is not reachable from the network, else ``{url,
       address, port, names, sessions}``; ``this_device`` is ``{network,
       session_expires}`` for the client asking (``network``: it came in
       through the network listener)""")
def lan_state(req):
    from pmtool import lan_gate, lan_passcode, lan_serve
    sess = lan_gate.current() if getattr(req.server, "lan", None) else None
    return {"lan": lan_serve.describe(req.server),
            "passcode_set": lan_passcode.load() is not None,
            "this_device": {
                "network": getattr(req.server, "lan", None) is not None,
                "session_expires": (sess or {}).get("expires")}}


@route("POST", "lan/stop", doc="""close the network listener (the board
       stays on this computer): ``{stopped, lan: null}``""")
def lan_stop(req):
    from pmtool import lan_serve
    primary = _primary(req)
    was = getattr(primary, "lan_listener", None) is not None
    if was:
        # After this answer is sent: the listener may be the one serving it.
        threading.Thread(target=lan_serve.stop, args=(primary,),
                         daemon=True).start()
    return {"stopped": was, "lan": None}


@route("POST", "lan/logout-all", doc="""end every network session (every
       device must log in again): ``{ended}``""")
def lan_logout_all(req):
    from pmtool import lan_sessions
    return {"ended": lan_sessions.Store(lan_sessions.path()).end_all()}
