"""``/api/build``: whether this server runs the code that is on disk.

The page (``static/stale.js``) reloads itself when ``build`` changes (the
server was restarted after a merge) and shows "The board server is out of
date" only when ``stale`` stays true: the files moved on and nothing
restarted the server.
"""

import threading
import time

from pmtool.routes import route

CACHE_SECONDS = 2.0
_lock = threading.Lock()
_cache = {"at": None, "disk": None}


def disk_build():
    """``code_fingerprint()`` of the package on disk, cached briefly so
    several open tabs polling at once hash the files only once."""
    from pmtool import server
    with _lock:
        now = time.monotonic()
        if _cache["at"] is None or now - _cache["at"] >= CACHE_SECONDS:
            _cache["disk"] = server.code_fingerprint()
            _cache["at"] = now
        return _cache["disk"]


@route("GET", "build", doc="""{build, disk, stale}: ``build`` is the code
       this server started with, ``disk`` the code on disk now; ``stale``
       when they differ (``pm serve --ensure`` or the next ``pm merge``
       restarts it)""")
def build(req):
    running = req.server.build
    disk = disk_build()
    return {"build": running, "disk": disk, "stale": running != disk}
