"""The board side of the plugin system (design 7.3, 7.4 and "Board" in
``docs/plugins/design.md``).

The thin route module ``pmtool/routes/plugins.py`` calls into this one:

* ``GET /api/plugins``: every plugin the board server knows (name,
  version, origin, enabled, status, error, can it be toggled here) and,
  for mounted ones, the URLs of their board modules and stylesheets
  (:func:`payload`), plus the board's own keys (``reserved_keys``,
  :mod:`pmtool.plugins.keys`);
* ``PUT /api/plugins/<name>`` ``{"enabled": bool}``: the Settings page's
  toggle (:func:`set_enabled`), loopback clients only. It enables only
  plugins that are already installed and trusted the way ``pm plugin
  enable`` trusts them (a built-in, a user plugin, or a pinned record whose
  files are unchanged); a plugin whose files changed since it was enabled
  must be re-trusted with ``pm plugin enable`` in a terminal. Adding
  plugins stays CLI-only;
* ``METHOD /api/x/<plugin>/<path...>``: a mounted plugin's routes
  (:func:`dispatch`). A route that raises gets a 500 JSON answer (its
  ``KeyError``/``ValueError``/``HTTPError`` map as in the core); the error
  is logged and kept as the plugin's ``error``;
* ``GET /x/<plugin>/<file>``: a mounted plugin's *declared* ``static`` and
  ``css`` files (:func:`serve_static`, called from ``server._static``, see
  ``docs/plugins/core-wiring.md``).

Everything here works on the server's kernel (``kernel.current("server")``),
mounted lazily on first use and re-synced with the enable state at most
every ``boot.SYNC_INTERVAL`` seconds (``GET /api/plugins`` and the toggle
force a sync). Standard library only.
"""

import json
import os
import re
import urllib.parse

from pmtool.plugins import api as api_mod

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
MAX_DEPTH = 6            # path segments a plugin route may have
STATIC_PREFIX = "/x/"
CONTENT_TYPES = {".js": "text/javascript; charset=utf-8",
                 ".mjs": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8"}
# States in which a plugin counts as wanted (for dependants on disable).
WANTED = ("enabled", "mounted", "failed", "blocked", "changed", "unmounted",
          "replaced")


def _http_error(status, message, headers=None):
    from pmtool.routes import HTTPError
    return HTTPError(status, message, headers)


# ---------------------------------------------------------------- kernel

def server_kernel(force=False):
    """The board server's kernel, mounted on first use and re-synced (rate
    limited unless ``force``). None in safe mode or if the plugin system
    itself fails."""
    from pmtool.plugins import boot
    if boot.disabled():
        return None
    try:
        from pmtool.plugins import kernel as kernel_mod
        k = kernel_mod.current("server")
        if not k.loaded:
            boot.mount_server()
        else:
            boot.sync(force=force)
        return kernel_mod.peek()
    except Exception as e:
        boot._log("plugins.board: no kernel: %s: %s" % (type(e).__name__, e), e)
        return None


static_url = api_mod.static_url  # /x/<name>/<rel>, as the kernel records


def _fresh(k):
    """A throwaway kernel over the same directories, resolved from the
    current enable state (reads manifests only, imports nothing)."""
    from pmtool.plugins import kernel as kernel_mod
    from pmtool.plugins import state as state_mod
    fresh = kernel_mod.Kernel("server", home=k.home,
                              builtin_dir=k.builtin_dir, user_dir=k.user_dir,
                              project_root=k.project_root,
                              pm_version=k.pm_version)
    st = state_mod.read()
    fresh.plugins, fresh.found, fresh.order = fresh.resolve(st)
    return fresh, st


def _same(a, b):
    return os.path.realpath(a.root or "") == os.path.realpath(b.root or "")


def _pinned(p, rec):
    """True if enable record ``rec`` pins this copy of the plugin."""
    return bool(rec and rec.get("origin") == p.origin
                and isinstance(rec.get("path"), str) and p.root
                and os.path.realpath(rec["path"]) == os.path.realpath(p.root))


def _is_enabled(p, st):
    """As ``pm plugin list``'s ``enabled`` column."""
    if st.is_disabled(p.name):
        return False
    rec = st.enabled.get(p.name)
    if rec:
        return _pinned(p, rec)
    return bool(p.origin == "builtin" and p.manifest is not None
                and p.manifest.default_enabled)


# ---------------------------------------------------------------- listing

def payload():
    """``GET /api/plugins``."""
    k = server_kernel(force=True)
    if k is None:  # safe mode: no plugin runs, nothing to reserve keys for
        from pmtool.plugins import boot
        return {"plugins": [], "safe_mode": boot.disabled()}
    from pmtool.plugins import keys, pages
    fresh, st = _fresh(k)
    served = pages.served(k)
    rows = []
    for name, p in sorted(fresh.plugins.items()):
        live = k.plugins.get(name)
        status, error = p.state, p.error
        if live is not None and _same(live, p) and p.state == "enabled":
            status, error = live.state, live.error
        why = _toggle_problem(fresh, st, p)
        row = {"name": name, "version": p.version, "origin": p.origin,
               "description": p.manifest.description if p.manifest else None,
               "enabled": _is_enabled(p, st), "status": status,
               "error": error, "can_enable": why is None,
               "enable_note": why, "modules": [], "css": [], "pages": []}
        if status == "mounted":
            row["pages"] = [pg for pg, n in served.items() if n == name]
            row["modules"] = [r.url for r in k.registrations("static", name)]
            row["css"] = [r.url for r in k.registrations("css", name)]
        rows.append(row)
    return {"plugins": rows, "safe_mode": False,
            "reserved_keys": keys.reserved_keys()}


# ---------------------------------------------------------------- toggling

def _toggle_problem(k, st, p):
    """Why the board may not enable ``p`` (None = it may)."""
    from pmtool.plugins import state as state_mod
    if p.manifest is None or p.state in ("invalid", "incompatible"):
        return "it can't be loaded: %s" % (p.error or p.state)
    if p.origin == "builtin":
        return None
    rec = st.enabled.get(p.name)
    if _pinned(p, rec):
        try:
            same = state_mod.digest(p.root) == rec.get("digest")
        except (OSError, ValueError) as e:
            return str(e)
        if not same:
            return ("its files changed since it was enabled; run `pm plugin "
                    "enable %s` in a terminal to trust the new version"
                    % p.name)
        return None
    if p.origin == "user":
        return None
    return "enable it with `pm plugin enable %s` in a terminal" % p.name


def _plan(k, st, target):
    """Plugins to enable, dependencies first, ending with ``target``."""
    from pmtool.plugins import manifest as manifest_mod
    plan = []

    def visit(p, chain):
        why = None if _is_enabled(p, st) and p.state == "enabled" \
            else _toggle_problem(k, st, p)
        if why:
            raise ValueError("can't enable %s here: %s" % (p.name, why))
        for dep, spec in sorted(p.manifest.requires.items()):
            if dep in chain:
                raise ValueError("dependency cycle: %s"
                                 % " -> ".join(chain + [dep]))
            q = k.plugins.get(dep)
            if q is None or q.manifest is None:
                raise ValueError("%s requires %s, which is not installed"
                                 % (p.name, dep))
            if not manifest_mod.in_range(q.manifest.version, spec):
                raise ValueError("%s requires %s %s, but the installed one "
                                 "is %s" % (p.name, dep, spec,
                                            q.manifest.version))
            if q not in plan and not (_is_enabled(q, st)
                                      and q.state == "enabled"):
                visit(q, chain + [dep])
        if p not in plan:
            plan.append(p)

    visit(target, [target.name])
    return plan


def _dependants(k, name):
    """Wanted plugins depending on ``name`` (transitively), furthest
    first."""
    wanted = {n: p for n, p in k.plugins.items()
              if p.manifest is not None and p.state in WANTED}
    order, seen = [], {name}

    def visit(n):
        for m in sorted(wanted):
            if m not in seen and n in wanted[m].manifest.requires:
                seen.add(m)
                visit(m)
                order.append(m)

    visit(name)
    return order


def set_enabled(conn, name, enabled):
    """The Settings toggle: enable (with the dependencies it needs) or
    disable (with its dependants) the installed plugin ``name``, globally.
    Returns ``{"plugin", "enabled", "changed": [names], "plugins": [...]}``.
    KeyError for an unknown plugin, ValueError when it can't be done here."""
    from pmtool.plugins import state as state_mod
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    k = server_kernel()
    if k is None:
        raise ValueError("plugins are off (PM_NO_PLUGINS is set)")
    fresh, st = _fresh(k)
    p = fresh.plugins.get(name)
    if p is None:
        raise KeyError("no plugin named %r" % name)
    changed = []
    if enabled:
        for q in _plan(fresh, st, p):
            rec = st.enabled.get(q.name)
            if rec and _pinned(q, rec) or not rec and q.origin == "builtin" \
                    and q.manifest.default_enabled:
                # Already trusted as it is: just lift the disable.
                state_mod.undisable(conn, q.name)
            else:
                state_mod.enable(conn, q.manifest)
            changed.append(q.name)
    else:
        for n in _dependants(fresh, name) + [name]:
            state_mod.disable(conn, n)
            changed.append(n)
    out = payload()
    return {"plugin": name, "enabled": enabled, "changed": changed,
            "plugins": out["plugins"]}


# ---------------------------------------------------------------- routes

def is_loopback(client_address):
    """True if ``client_address`` (``(host, port, ...)``) is a loopback
    address (IPv4-mapped IPv6 included)."""
    import ipaddress
    host = client_address[0] if client_address else ""
    try:
        ip = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def loopback_only(req):
    """Route guard for writes: refuse clients not on a loopback address
    (the Origin check has already run)."""
    if not is_loopback(req.client_address):
        raise _http_error(403, "only loopback clients may do this")


class PluginRequest(api_mod.Request):
    """The plugin's :class:`~pmtool.plugins.api.Request`, built from the
    core one: ``conn`` is the core request's (opened on first use, closed
    after the handler), plus ``client_address``."""

    def __init__(self, core, method, parts, params, plugin):
        self._core = core
        super().__init__(method, parts, params, core.query, core.body,
                         repo_hint=getattr(core.server, "repo_hint", None),
                         plugin=plugin)
        self.client_address = core.client_address

    @property
    def conn(self):
        return self._core.conn

    @conn.setter
    def conn(self, value):
        pass  # api.Request.__init__ sets it; ours is the core's


def _plugin_request(core, method, parts, params, plugin):
    return PluginRequest(core, method, parts, params, plugin)


def dispatch(core, method):
    """Run the plugin route for ``core`` (a ``routes.Request`` whose
    ``parts`` are ``["x", plugin, ...]``). Returns ``(status, body,
    headers)``."""
    from pmtool.routes import HTTPError
    name, rest = core.parts[1], list(core.parts[2:])
    k = server_kernel()
    if k is None or not NAME_RE.match(name) or name not in k.mounted:
        raise KeyError("no plugin %r is mounted" % name)
    found = k.find_route(name, method, rest)
    if found is None:
        others = sorted(m for m in ("GET", "POST", "PUT")
                        if m != method and k.find_route(name, m, rest))
        if others:
            from pmtool.routes import allow
            raise HTTPError(405, "method %s not allowed" % method,
                            {"Allow": allow(set(others))})
        raise KeyError("plugin %s has no route %s /%s"
                       % (name, method, "/".join(rest)))
    reg, params = found
    p = k.plugins[name]
    req = _plugin_request(core, method, rest, params, p.api)
    point = "route %s /%s" % (method, reg.path)
    try:
        result = reg.func(req)
    except (HTTPError, KeyError, ValueError):
        raise  # 4xx, as for core routes (design 7.3)
    except KeyboardInterrupt:
        raise
    except (Exception, SystemExit) as e:
        return _failed(k, name, point, e)
    try:
        status, body = 200, result
        if isinstance(result, tuple):
            if len(result) != 2 or isinstance(result[0], bool) \
                    or not isinstance(result[0], int) \
                    or not 200 <= result[0] <= 599:
                raise TypeError("route returned %r; expected a JSON value "
                                "or (status, value)" % (result,))
            status, body = result
        json.dumps(body)  # not JSON-able: the plugin's fault, a 500
    except Exception as e:
        return _failed(k, name, point, e)
    return status, body, {}


def _failed(k, name, point, e):
    k._failed_at(name, point, e)
    return 500, {"error": "plugin %s failed in %s: %s"
                 % (name, point, type(e).__name__), "plugin": name}, {}


# ---------------------------------------------------------------- static

def static_response(path):
    """``(body bytes, content type)`` for ``GET /x/<plugin>/<file>``: only
    files a mounted plugin declares in ``provides.static``/``css``, checked
    again with ``server.resolve_static`` (no ``..``, dotfiles, encoded
    separators or symlinks out of ``<plugin>/static``). HTTPError 404
    otherwise."""
    from pmtool import server
    missing = _http_error(404, "not found: %s" % path)
    rest = path[len(STATIC_PREFIX):]
    name, _, quoted = rest.partition("/")
    if not NAME_RE.match(name) or not quoted or any(
            "/" in urllib.parse.unquote(s) for s in quoted.split("/")):
        raise missing  # an encoded separator is never a declared path
    rel = urllib.parse.unquote(quoted)
    ext = os.path.splitext(rel)[1].lower()
    if ext not in CONTENT_TYPES:
        raise missing
    k = server_kernel()
    if k is None or name not in k.mounted:
        raise missing
    declared = k.resolve_static(name, rel)
    if declared is None:
        raise missing
    root = os.path.join(k.plugins[name].root, "static")
    full = server.resolve_static("/" + quoted, root=root)
    if full is None or full != os.path.realpath(declared):
        raise missing
    with open(full, "rb") as f:
        body = f.read()
    return body, CONTENT_TYPES[ext]


def serve_static(handler, path):
    """The ``server.BoardHandler._static`` hook: answer ``/x/...`` and
    return True, else return False (core-wiring.md)."""
    if not path.startswith(STATIC_PREFIX):
        return False
    from pmtool import static_cache
    body, ctype = static_response(path)
    static_cache.send(handler, body, ctype)  # ETag + no-cache, 304s
    return True
