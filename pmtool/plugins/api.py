"""The objects plugin code sees (design section 7, API version 1).

:class:`PluginAPI` is what ``setup(api)`` receives: every registration
goes through it, is checked against the manifest's ``provides`` (an
undeclared one raises :class:`~pmtool.plugins.PluginError`) and is recorded
by the kernel so unmount can remove it. :class:`HookContext` is handed to
event and before hooks, :class:`Request` to route handlers. Standard
library only.
"""

import fnmatch
import os

from pmtool.plugins import PluginError
from pmtool.plugins import manifest as manifest_mod

EVENT_TIMEOUT, EVENT_TIMEOUT_MAX = 5.0, 60.0
BEFORE_TIMEOUT, BEFORE_TIMEOUT_MAX = 10.0, 120.0
ON_ERROR = ("allow", "deny")
BUILTIN_RUNNERS = ("agent",)


class Registration:
    """One recorded contribution. ``kind`` is one of ``command``,
    ``event``, ``before_merge``, ``before_run_start``, ``route``,
    ``model_runner``, ``test_runner``, ``static``, ``css``, ``unmount``;
    ``plugin`` is the plugin name; the rest depends on the kind
    (``name``, ``func``, ``help``, ``configure``, ``kinds``, ``timeout``,
    ``on_error``, ``method``, ``path``, ``runner``, ``url``)."""

    def __init__(self, kind, plugin, **fields):
        self.kind = kind
        self.plugin = plugin
        self.seq = 0
        self.__dict__.update(fields)

    def __repr__(self):
        label = getattr(self, "name", None) or getattr(self, "path", "")
        return "<Registration %s %s %s>" % (self.kind, self.plugin, label)


def _timeout(value, default, maximum):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not 0 < value <= maximum:
        raise PluginError("timeout must be a number of seconds in (0, %g], "
                          "got %r" % (maximum, value))
    return float(value)


def _callable(what, func):
    if not callable(func):
        raise PluginError("%s must be callable, got %r" % (what, func))


class PluginAPI:
    """Bound to one plugin. Attributes: ``name``, ``version``, ``origin``,
    ``root``, ``context`` (``"cli"``/``"server"``), ``data_dir`` (created on
    first use), ``manifest``."""

    def __init__(self, kernel, plugin):
        self._kernel = kernel
        self._plugin = plugin
        m = plugin.manifest
        self.manifest = m
        self.name = m.name
        self.version = m.version
        self.origin = m.origin
        self.root = m.root
        self.context = kernel.context

    def __repr__(self):
        return "<PluginAPI %s>" % self.name

    # -------------------------------------------------------- basics

    @property
    def data_dir(self):
        from pmtool.plugins import state
        return state.data_dir(self.name, home=self._kernel.home)

    def log(self, message):
        """One line in ``<pm home>/plugins/plugins.log``."""
        self._kernel.log("[%s] %s" % (self.name, message))

    def _register(self, reg):
        if self._plugin.api is not self or \
                self._plugin.state not in ("mounting", "mounted"):
            raise PluginError("plugin %s is not mounted" % self.name)
        self._kernel._add(reg)

    def _declared(self, key, item, label=None):
        if item not in self.manifest.provides[key]:
            raise PluginError("plugin %s registers %s %r but does not declare "
                              "it in provides.%s"
                              % (self.name, label or key, item, key))

    # -------------------------------------------------------- settings

    def _spec(self, key):
        spec = self.manifest.settings.get(key)
        if spec is None:
            raise ValueError("plugin %s has no setting %r (declared: %s)"
                             % (self.name, key,
                                ", ".join(sorted(self.manifest.settings))
                                or "none"))
        return spec

    def pref_key(self, key):
        """``plugins.<name>.<key>`` for a trust-gated setting, else
        ``plugin.<name>.<key>`` (``manifest.setting_pref_key``)."""
        return manifest_mod.setting_pref_key(
            self.name, key, self.manifest.settings.get(key))

    def settings(self, conn, project=None):
        """Every declared setting: the stored value (project over global)
        if it fits the schema, else the default. Bad stored values are
        noted for ``doctor`` and never raise."""
        from pmtool import prefs
        try:
            stored = prefs.get_prefs(conn, project)
        except KeyError:
            stored = prefs.get_prefs(conn, None)
        out = {}
        for key, spec in self.manifest.settings.items():
            pk = self.pref_key(key)
            value = manifest_mod.setting_default(spec)
            if pk in stored:
                try:
                    value = manifest_mod.check_setting(key, spec, stored[pk])
                except ValueError as e:
                    self._plugin.note("stored %s ignored: %s" % (pk, e))
            elif spec.get("trusted") is True and \
                    manifest_mod.legacy_pref_key(self.name, key) in stored:
                self._plugin.note(
                    "stored %s ignored: this setting decides what code runs "
                    "and now lives in %s; run `pm plugin enable %s` yourself "
                    "to move it" % (manifest_mod.legacy_pref_key(self.name,
                                                                 key),
                                    pk, self.name))
            out[key] = value
        return out

    def set_setting(self, conn, key, value, project=None):
        """Validate and store a setting (``None`` unsets): project scope
        when ``project`` is given, else global."""
        from pmtool import prefs
        spec = self._spec(key)
        scope = "project" if project else "global"
        allowed = spec.get("scope", "both")
        if allowed != "both" and allowed != scope:
            raise ValueError("setting %s of plugin %s is %s-scoped"
                             % (key, self.name, allowed))
        if value is not None:
            manifest_mod.check_setting(key, spec, value)
        prefs.set_pref(conn, scope, self.pref_key(key), value,
                       project if project else None)

    # -------------------------------------------------------- registrations

    def command(self, name, func, help=None, configure=None):
        """Add top-level command ``pm <name>``; ``func(ctx, args) -> (data,
        text)``; ``configure(parser)`` adds arguments (called per parser)."""
        self._declared("commands", name, "command")
        _callable("command function", func)
        if configure is not None:
            _callable("configure", configure)
        if any(r.name == name for r in self._kernel.registrations("command")):
            raise PluginError("command %r is already registered" % name)
        self._register(Registration("command", self.name, name=name,
                                    func=func, help=help,
                                    configure=configure))

    def on_event(self, kinds, func, timeout=EVENT_TIMEOUT):
        """Call ``func(hctx, event)`` for each committed event whose kind
        matches ``kinds`` (a kind, a glob, or a list of them)."""
        if isinstance(kinds, str):
            kinds = [kinds]
        kinds = list(kinds or [])
        if not kinds:
            raise PluginError("on_event needs at least one kind")
        declared = [h[6:] for h in self.manifest.provides["hooks"]
                    if h.startswith("event:")]
        for k in kinds:
            if not isinstance(k, str) or not any(
                    k == d or fnmatch.fnmatchcase(k, d) for d in declared):
                raise PluginError("plugin %s hooks event %r but provides.hooks "
                                  "has no matching \"event:...\" entry"
                                  % (self.name, k))
        _callable("event hook", func)
        self._register(Registration(
            "event", self.name, kinds=kinds, func=func,
            timeout=_timeout(timeout, EVENT_TIMEOUT, EVENT_TIMEOUT_MAX)))

    def _before(self, point, func, timeout, on_error):
        self._declared("hooks", point, "hook")
        _callable(point + " hook", func)
        if on_error not in ON_ERROR:
            raise PluginError("on_error must be 'allow' or 'deny', got %r"
                              % (on_error,))
        self._register(Registration(
            point, self.name, func=func, on_error=on_error,
            timeout=_timeout(timeout, BEFORE_TIMEOUT, BEFORE_TIMEOUT_MAX)))

    def before_merge(self, func, timeout=BEFORE_TIMEOUT, on_error="allow"):
        """``func(hctx, req) -> None | Veto`` before a merge/integrate."""
        self._before("before_merge", func, timeout, on_error)

    def before_run_start(self, func, timeout=BEFORE_TIMEOUT,
                         on_error="allow"):
        """``func(hctx, req) -> None | Veto`` before ``pm run start``."""
        self._before("before_run_start", func, timeout, on_error)

    def route(self, method, path, func):
        """Serve ``METHOD /api/x/<name>/<path>``; ``func(req)``."""
        try:
            path = manifest_mod.normalize_route(path)
        except ValueError as e:
            raise PluginError(str(e))
        method = str(method).upper()
        if (method, path) not in self.manifest.route_keys:
            raise PluginError("plugin %s registers route %s %r but does not "
                              "declare it in provides.routes"
                              % (self.name, method, path))
        _callable("route handler", func)
        if any(r.method == method and r.path == path
               for r in self._kernel.registrations("route", self.name)):
            raise PluginError("route %s %r is already registered"
                              % (method, path))
        self._register(Registration("route", self.name, method=method,
                                    path=path, func=func))

    def model_runner(self, name, runner):
        """Provide model runner ``name`` (an object with ``check(model)``
        and ``launch(model, req)``)."""
        if name in BUILTIN_RUNNERS:
            raise PluginError("runner %r is built in" % name)
        self._declared("model_runners", name, "model runner")
        for attr in ("check", "launch"):
            if not callable(getattr(runner, attr, None)):
                raise PluginError("model runner %r needs a %s() method"
                                  % (name, attr))
        if self._kernel.model_runner(name) is not None:
            raise PluginError("model runner %r is already registered" % name)
        self._register(Registration("model_runner", self.name, name=name,
                                    runner=runner))

    def test_runner(self, name, func):
        """Provide test runner ``name``: ``func(cwd, test_cmd, timeout) ->
        {"returncode", "output", "seconds", ...}``."""
        self._declared("test_runners", name, "test runner")
        _callable("test runner", func)
        if self._kernel.test_runner(name) is not None:
            raise PluginError("test runner %r is already registered" % name)
        self._register(Registration("test_runner", self.name, name=name,
                                    func=func))

    def on_unmount(self, func):
        """``func()`` is called (guarded) before this plugin's
        registrations are removed."""
        _callable("unmount callback", func)
        self._register(Registration("unmount", self.name, func=func))


class HookCancelled(RuntimeError):
    """Raised by :attr:`HookContext.conn` once the hook's call has timed
    out: the call is over, and the store may by then be another one."""


class HookContext:
    """Passed to event and before hooks: ``project``, ``context``,
    ``repo``, ``plugin`` (the :class:`PluginAPI`) and ``conn``, a
    connection opened lazily on first use, in the thread that uses it.
    The caller closes it with :meth:`close` after the hook.

    The database path is resolved when the context is made, in the
    caller's thread, not when the hook first uses ``conn``. A hook that
    times out keeps running in its thread (threads can't be stopped), so
    the guard calls :meth:`cancel`: from then on ``conn`` raises
    :class:`HookCancelled`, and a connection it already opened is refused
    every new statement, a ``COMMIT`` included (an authorizer that checks
    the flag), so the late hook writes nothing. Before that, a late hook
    opened whatever ``PM_DB`` named at the time: in the test suite, the
    next test's store."""

    def __init__(self, plugin, context, project=None, repo=None,
                 db_path=None):
        self.plugin = plugin
        self.context = context
        self.project = project
        self.repo = repo
        self._conn = None
        self.cancelled = False
        if db_path is None:
            try:
                from pmtool import db
                db_path = db.db_path()
            except Exception:  # noqa: BLE001 - mid-migration: resolve later
                db_path = None
        self.db_path = db_path

    @property
    def conn(self):
        if self.cancelled:
            raise HookCancelled("the hook's call timed out; its connection "
                                "is closed")
        if self._conn is None:
            from pmtool import db
            conn = db.connect(self.db_path)
            conn.set_authorizer(self._authorize)
            self._conn = conn
        return self._conn

    def _authorize(self, *args):
        import sqlite3
        return sqlite3.SQLITE_DENY if self.cancelled else sqlite3.SQLITE_OK

    def cancel(self):
        """The call timed out: refuse the connection from now on. Safe from
        any thread (it only sets a flag the hook's thread reads)."""
        self.cancelled = True

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None


class Request:
    """Passed to route handlers: ``method``, ``parts`` (segments after the
    plugin name), ``params`` (placeholder values), ``query``, ``body``,
    ``conn``, ``repo_hint``, ``plugin``."""

    def __init__(self, method, parts, params=None, query=None, body=None,
                 conn=None, repo_hint=None, plugin=None):
        self.method = method
        self.parts = list(parts)
        self.params = dict(params or {})
        self.query = dict(query or {})
        self.body = body
        self.conn = conn
        self.repo_hint = repo_hint
        self.plugin = plugin


def static_url(name, rel):
    """URL a board module or stylesheet is served at: ``/x/<name>/<rel>``
    (each segment of ``rel`` percent-encoded)."""
    from urllib.parse import quote
    return "/x/%s/%s" % (name, "/".join(quote(s) for s in rel.split("/")))


def static_path(root, rel):
    return os.path.join(root, "static", *rel.split("/"))
