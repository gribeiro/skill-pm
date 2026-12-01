"""``/api/auto-update``: the automatic update for Settings > Updates
(:mod:`pmtool.auto_update`).

``GET`` is :func:`pmtool.auto_update.status`. ``POST .../check`` (Check
now) starts one check in the background and answers at once (202): with
the switch on and pm idle it also updates, and the board server then
hands over to the new code, so the request never waits for that. Loopback
clients only, like the other changes to what runs on this machine.
The switch itself is the global pref ``update.auto`` (``PUT /api/prefs``).
"""

from pmtool import auto_update
from pmtool.routes import HTTPError, route


def _loopback_only(req):
    from pmtool import lan_rules  # its LOOPBACK_ONLY list
    lan_rules.loopback_only(req, "updates can only be checked from this "
                                 "machine")


@route("GET", "auto-update", doc="""{enabled, source, key, installed,
       runs_here, why_not, checking, applying, last_check {at, kind, reason,
       installed, newest, by}, next_check, last_auto {from, to, at},
       history}: the automatic update's switch and state""")
def get_auto_update(req):
    return auto_update.status(req.server)


@route("POST", "auto-update/check", guard=_loopback_only, doc="""Check now:
       starts one update check in the background (with the switch on and pm
       idle, also the update); 202 {started, status}, or 409 when one is
       running already""")
def post_check(req):
    s = auto_update.scheduler(req.server)
    if s.blocked:
        raise HTTPError(409, s.why_not)
    if not s.check_now():
        return 409, {"started": False, "error": "a check is running already",
                     "status": auto_update.status(req.server)}, {}
    return 202, {"started": True,
                 "status": auto_update.status(req.server)}, {}
