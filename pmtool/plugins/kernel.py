"""The plugin kernel: discover, resolve, mount, unmount, registry
(design section 6).

A :class:`Kernel` finds plugins in three places (``builtin``: this
package's ``builtin/``; ``user``: ``<pm home>/plugins``; ``project``:
``<repo root>/.pm/plugins``), reads their manifests (JSON only), decides
which to mount from the enable/disable state (:mod:`pmtool.plugins.state`),
orders them by ``requires`` (Kahn's algorithm, ties by name) and mounts
them: import the entry under ``pm_plugin_<name>``, call ``setup(api)``.
Every registration made through the :class:`~pmtool.plugins.api.PluginAPI`
is recorded so :meth:`Kernel.unmount` removes it again.

Plugin states: ``available``, ``enabled`` (will mount), ``mounted``,
``failed``, ``blocked`` (a dependency is missing, disabled, failed or the
wrong version), ``changed`` (digest mismatch), ``invalid`` (bad manifest),
``incompatible`` (pm or API version), ``replaced``, ``disabled``, and
``unmounted`` (was mounted, unmounted at runtime).

Every call into plugin code goes through :meth:`Kernel.guard`: exceptions
(and ``SystemExit``, but not ``KeyboardInterrupt``) are logged to
``<pm home>/plugins/plugins.log`` and kept as the plugin's ``error``.

:func:`current` is the per-process singleton keyed on ``(db path, pm
home, context, repo root)``. The core never calls this module directly;
it goes through :mod:`pmtool.plugins.boot`. Standard library only.
"""

import fnmatch
import heapq
import importlib.util
import os
import sys
import threading
import time

from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from pmtool.plugins.api import PluginAPI, Registration, static_url

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "builtin")
ORIGIN_ORDER = ("builtin", "user", "project")
SLOW_SETUP_MS = 200
MODULE_PREFIX = "pm_plugin_"


def module_name(name):
    """``sys.modules`` name of a plugin's entry module."""
    return MODULE_PREFIX + name.replace("-", "_")


class Plugin:
    """One discovered plugin directory and what happened to it.

    ``name``, ``origin``, ``root``, ``manifest`` (None when ``invalid``),
    ``state``, ``error`` (last error text or None), ``warnings`` (manifest
    and load warnings), ``notes`` (runtime remarks for doctor, e.g. bad
    stored settings), ``record`` (the enable record, if any), ``api`` (the
    PluginAPI while mounting/mounted), ``setup_ms``.
    """

    def __init__(self, name, origin, root, manifest=None, state="available",
                 error=None):
        self.name = name
        self.origin = origin
        self.root = root
        self.manifest = manifest
        self.state = state
        self.error = error
        self.warnings = list(manifest.warnings) if manifest else []
        self.notes = []
        self.record = None
        self.api = None
        self.module = None
        self.setup_ms = None

    @property
    def version(self):
        return self.manifest.version if self.manifest else None

    @property
    def requires(self):
        return self.manifest.requires if self.manifest else {}

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def info(self):
        """JSON-able summary for ``pm plugin list/show/doctor``."""
        m = self.manifest
        return {"name": self.name, "version": self.version,
                "origin": self.origin, "path": self.root,
                "state": self.state, "error": self.error,
                "description": m.description if m else None,
                "provides": m.summary() if m else None,
                "requires": dict(m.requires) if m else {},
                "warnings": list(self.warnings), "notes": list(self.notes),
                "setup_ms": self.setup_ms}

    def __repr__(self):
        return "<Plugin %s %s %s>" % (self.name, self.origin, self.state)


def _user_errors():
    """Exception types a command handler may raise as user errors."""
    out = [ValueError, KeyError]
    try:
        from pmtool.cli import PMError
        out.append(PMError)
    except Exception:
        pass
    try:
        from pmtool.gitops import GitError
        out.append(GitError)
    except Exception:
        pass
    return tuple(out)


def _crash(message):
    try:
        from pmtool.cli import PMError
        return PMError(message)
    except Exception:
        return ValueError(message)


class Kernel:
    """See the module docstring. Directories default to the real
    locations; tests pass temp ones. ``builtin_commands`` (names a plugin
    command may not take) is usually given to :meth:`load`/:meth:`sync`."""

    def __init__(self, context="cli", home=None, builtin_dir=None,
                 user_dir=None, project_root=None, pm_version=None):
        self.context = context
        self.home = home or state_mod.pm_home()
        self.builtin_dir = BUILTIN_DIR if builtin_dir is None else builtin_dir
        self.user_dir = (state_mod.user_dir(self.home) if user_dir is None
                         else user_dir)
        self.project_root = project_root
        self.pm_version = pm_version
        self.builtin_commands = set()
        self.plugins = {}     # name -> the selected Plugin
        self.found = []       # every discovered Plugin, all origins
        self.order = []       # resolved mount order (names)
        self.mounted = []     # names, in mount order
        self.loaded = False
        self.loaded_state = None
        self._regs = []
        self._seq = 0
        self._lock = threading.RLock()

    # ---------------------------------------------------------- logging

    def log(self, message, exc=None):
        state_mod.log(message, exc, home=self.home)

    # ---------------------------------------------------------- discovery

    def locations(self):
        """``[(origin, directory)]`` searched, in origin order."""
        out = [("builtin", self.builtin_dir), ("user", self.user_dir)]
        if self.project_root:
            out.append(("project", state_mod.project_dir(self.project_root)))
        return out

    def _candidate(self, origin, root):
        root = os.path.abspath(root)
        try:
            m = manifest_mod.load(root, origin, pm_version=self.pm_version)
            return Plugin(m.name, origin, root, m)
        except manifest_mod.IncompatibleError as e:
            return Plugin(e.manifest.name, origin, root, e.manifest,
                          "incompatible", "; ".join(e.errors))
        except manifest_mod.ManifestError as e:
            return Plugin(os.path.basename(root), origin, root, None,
                          "invalid", "; ".join(e.errors))
        except Exception as e:  # unreadable dir etc.
            return Plugin(os.path.basename(root), origin, root, None,
                          "invalid", "%s: %s" % (type(e).__name__, e))

    def discover(self):
        """Every plugin directory (one holding ``pm-plugin.json``) in the
        search locations, as fresh :class:`Plugin` objects. Reads JSON
        only; never imports plugin code."""
        out = []
        for origin, d in self.locations():
            try:
                names = sorted(os.listdir(d)) if d and os.path.isdir(d) else []
            except OSError:
                names = []
            for entry in names:
                if entry.startswith(".") or entry == "__pycache__":
                    continue
                root = os.path.join(d, entry)
                if os.path.isdir(root) and os.path.isfile(
                        os.path.join(root, manifest_mod.FILENAME)):
                    out.append(self._candidate(origin, root))
        return out

    # ---------------------------------------------------------- resolve

    def resolve(self, st):
        """Pick one candidate per name and give it a pre-mount state,
        then order the ``enabled`` ones. Returns ``(plugins, found,
        order)`` without touching the current mount."""
        found = self.discover()
        by_name = {}
        for p in found:
            by_name.setdefault(p.name, []).append(p)
        plugins = {}
        for name in sorted(set(by_name) | set(st.enabled)):
            cands = sorted(by_name.get(name, []),
                           key=lambda p: ORIGIN_ORDER.index(p.origin))
            rec = st.enabled.get(name)
            pick = self._pick_record(name, rec, cands, found) if rec else None
            if st.is_disabled(name):
                p = pick or cands[0]
                if p.state not in ("invalid",):
                    p.state = "disabled"
            elif rec:
                p = pick
                if p.state == "available":
                    self._check_digest(p, rec)
            else:
                p = cands[0]
                for c in cands:
                    if c.origin == "builtin" and c.state == "available" \
                            and c.manifest.default_enabled:
                        p = c
                        p.state = "enabled"
                        break
            p.record = rec
            plugins[name] = p
        self._apply_replaces(plugins)
        self._apply_requires(plugins)
        order = self._toposort(plugins)
        return plugins, found, order

    def _pick_record(self, name, rec, cands, found):
        path = rec.get("path")
        origin = rec.get("origin")
        real = os.path.realpath(path) if isinstance(path, str) else None
        for c in cands:
            if c.origin == origin and os.path.realpath(c.root) == real:
                return c
        if real and origin in ORIGIN_ORDER and os.path.isfile(
                os.path.join(real, manifest_mod.FILENAME)):
            # A pinned project plugin when no repo root is known (server).
            c = self._candidate(origin, real)
            found.append(c)
            if c.name == name:
                return c
            c.state, c.error = "invalid", ("enable record for %r points at a "
                                           "plugin named %r" % (name, c.name))
            c.name = name
            return c
        return Plugin(name, origin if origin in ORIGIN_ORDER else "user",
                      path, None, "failed",
                      "enabled at %s but no plugin is there" % (path,))

    def _check_digest(self, p, rec):
        if p.origin == "builtin":
            p.state = "enabled"
            return
        try:
            now = state_mod.digest(p.root)
        except (OSError, ValueError) as e:
            p.state, p.error = "failed", str(e)
            return
        if now != rec.get("digest"):
            p.state = "changed"
            p.error = ("files changed since it was enabled; run `pm plugin "
                       "enable %s` again to trust the new version" % p.name)
        else:
            p.state = "enabled"

    @staticmethod
    def _apply_replaces(plugins):
        for name in sorted(plugins):
            p = plugins[name]
            if p.state != "enabled":
                continue
            for r in p.manifest.replaces:
                q = plugins.get(r)
                if q is not None and q.state == "enabled":
                    q.state, q.error = "replaced", "replaced by %s" % name

    @staticmethod
    def _apply_requires(plugins):
        changed = True
        while changed:
            changed = False
            for name in sorted(plugins):
                p = plugins[name]
                if p.state != "enabled":
                    continue
                for dep, spec in sorted(p.manifest.requires.items()):
                    q = plugins.get(dep)
                    why = None
                    if q is None or q.manifest is None:
                        why = "requires %s, which is not installed" % dep
                    elif q.state != "enabled":
                        why = "requires %s, which is %s" % (dep, q.state)
                    elif not manifest_mod.in_range(q.manifest.version, spec):
                        why = ("requires %s %s, found %s"
                               % (dep, spec, q.manifest.version))
                    if why:
                        p.state, p.error = "blocked", why
                        changed = True
                        break

    @staticmethod
    def _toposort(plugins):
        nodes = {n for n, p in plugins.items() if p.state == "enabled"}
        deps = {n: set(plugins[n].manifest.requires) & nodes for n in nodes}
        users = {n: set() for n in nodes}
        for n, ds in deps.items():
            for d in ds:
                users[d].add(n)
        indeg = {n: len(ds) for n, ds in deps.items()}
        heap = [n for n in nodes if indeg[n] == 0]
        heapq.heapify(heap)
        order = []
        while heap:
            n = heapq.heappop(heap)
            order.append(n)
            for u in users[n]:
                indeg[u] -= 1
                if indeg[u] == 0:
                    heapq.heappush(heap, u)
        left = nodes - set(order)

        def reaches(start, target):
            seen, stack = set(), list(deps[start] & left)
            while stack:
                x = stack.pop()
                if x == target:
                    return True
                if x not in seen:
                    seen.add(x)
                    stack.extend(deps[x] & left)
            return False

        cyclic = sorted(n for n in left if reaches(n, n))
        for n in cyclic:
            plugins[n].state = "failed"
            plugins[n].error = ("dependency cycle among %s"
                                % ", ".join(n2 for n2 in cyclic
                                            if reaches(n, n2) and reaches(n2, n)))
        for n in sorted(left - set(cyclic)):
            plugins[n].state = "blocked"
            plugins[n].error = ("depends on %s, in a dependency cycle"
                                % ", ".join(sorted(deps[n] & left)))
        return order

    # ---------------------------------------------------------- load/sync

    def load(self, st=None, project=None, builtin_commands=None):
        """Unmount everything, then resolve and mount from scratch.
        ``st`` defaults to :func:`state.read`. Returns the mounted names."""
        with self._lock:
            self.unmount_all()
            self.loaded = False
            self.loaded_state = None
            return self.sync(st, project, builtin_commands)

    def sync(self, st=None, project=None, builtin_commands=None):
        """Bring the mount in line with ``st``: unmount what is no longer
        wanted (or changed), mount what is newly wanted. A no-op when the
        state equals the last one loaded. Returns the mounted names."""
        with self._lock:
            if builtin_commands is not None:
                self.builtin_commands = set(builtin_commands)
            if st is None:
                st = state_mod.read(project)
            if self.loaded and st == self.loaded_state:
                return list(self.mounted)
            plugins, found, order = self.resolve(st)
            for name in reversed(list(self.mounted)):
                old, new = self.plugins.get(name), plugins.get(name)
                if old is None or old.state != "mounted":
                    continue
                if new is None or new.state != "enabled" \
                        or os.path.realpath(new.root) != \
                        os.path.realpath(old.root) \
                        or new.record != old.record:
                    self.unmount(name, new.state if new is not None
                                 else "unmounted")
            for name in self.mounted:
                plugins[name] = self.plugins[name]
            self.plugins, self.found, self.order = plugins, found, order
            for name in order:
                if plugins[name].state == "enabled":
                    self._mount(plugins[name])
            self.loaded, self.loaded_state = True, st
            self._write_status()
            return list(self.mounted)

    def _write_status(self):
        status = {n: {"state": p.state, "version": p.version,
                      "origin": p.origin, "path": p.root, "error": p.error}
                  for n, p in self.plugins.items()}
        state_mod.write_status(status, home=self.home)

    # ---------------------------------------------------------- mount

    def _taken(self, key):
        """``{name: plugin}`` for provides[key] of mounted plugins."""
        out = {}
        for n in self.mounted:
            for item in self.plugins[n].manifest.provides[key]:
                out[item] = n
        return out

    def _collision(self, p):
        m = p.manifest
        taken = self._taken("commands")
        for c in m.provides["commands"]:
            if c in self.builtin_commands:
                return "command %r collides with a built-in pm command" % c
            if c in taken:
                return ("command %r collides with plugin %s"
                        % (c, taken[c]))
        for key in ("model_runners", "test_runners"):
            taken = self._taken(key)
            for r in m.provides[key]:
                if r in taken:
                    return ("%s %r collides with plugin %s"
                            % (key[:-1].replace("_", " "), r, taken[r]))
        return None

    def _import(self, p):
        m = p.manifest
        modname = module_name(p.name)
        kw = {}
        if m.package_dir:
            kw["submodule_search_locations"] = [m.package_dir]
        spec = importlib.util.spec_from_file_location(modname, m.entry_path,
                                                      **kw)
        if spec is None or spec.loader is None:
            raise ImportError("can't import entry %s" % m.entry)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            self._drop_modules(p.name)
            raise
        return mod

    @staticmethod
    def _drop_modules(name):
        base = module_name(name)
        for key in [k for k in sys.modules
                    if k == base or k.startswith(base + ".")]:
            sys.modules.pop(key, None)

    def _mount(self, p):
        m = p.manifest
        for dep in sorted(m.requires):
            q = self.plugins.get(dep)
            if q is None or q.state != "mounted":
                p.state = "blocked"
                p.error = "requires %s, which is %s" % (
                    dep, q.state if q is not None else "not installed")
                return False
        why = self._collision(p)
        if why:
            p.state, p.error = "failed", why
            self.log("plugin %s not mounted: %s" % (p.name, why))
            return False
        p.error = None
        p.state = "mounting"
        p.api = PluginAPI(self, p)
        if m.entry_path:
            ok, mod = self.guard(p, "import", self._import, p)
            if not ok:
                p.state, p.api = "failed", None
                return False
            p.module = mod
            setup = getattr(mod, "setup", None)
            if not callable(setup):
                self._drop_modules(p.name)
                p.state, p.api, p.module = "failed", None, None
                p.error = "entry %s has no setup(api) function" % m.entry
                self.log("plugin %s: %s" % (p.name, p.error))
                return False
            t0 = time.monotonic()
            ok, _ = self.guard(p, "setup", setup, p.api)
            p.setup_ms = int((time.monotonic() - t0) * 1000)
            if not ok:
                err = p.error
                self._teardown(p)
                p.state, p.error = "failed", err
                return False
            if p.setup_ms > SLOW_SETUP_MS:
                p.note("setup took %d ms (over %d ms slows every pm command)"
                       % (p.setup_ms, SLOW_SETUP_MS))
        for kind in ("static", "css"):
            for rel in m.provides[kind]:
                self._add(Registration(
                    kind, p.name, path=rel,
                    file=os.path.join(m.root, "static", *rel.split("/")),
                    url=static_url(p.name, rel)))
        p.state = "mounted"
        self.mounted.append(p.name)
        return True

    # ---------------------------------------------------------- unmount

    def _teardown(self, p):
        """on_unmount callbacks (guarded, newest first), then drop every
        registration and module of ``p``."""
        for reg in reversed(self.registrations("unmount", p.name)):
            self.guard(p, "unmount", reg.func)
        with self._lock:
            self._regs = [r for r in self._regs if r.plugin != p.name]
        self._drop_modules(p.name)
        p.api = None
        p.module = None
        if p.name in self.mounted:
            self.mounted.remove(p.name)

    def dependents(self, name):
        """Mounted plugins that require ``name`` directly."""
        return [n for n in self.mounted
                if name in self.plugins[n].manifest.requires]

    def unmount(self, name, new_state="unmounted"):
        """Unmount ``name``: its mounted dependents first (they become
        ``blocked``), then its unmount callbacks, registrations and
        ``sys.modules`` entries. False if it wasn't mounted."""
        with self._lock:
            p = self.plugins.get(name)
            if p is None or p.state != "mounted":
                return False
            for dep in reversed(self.dependents(name)):
                if self.unmount(dep, "blocked"):
                    self.plugins[dep].error = ("requires %s, which was "
                                               "unmounted" % name)
            self._teardown(p)
            p.state = new_state
            return True

    def unmount_all(self):
        with self._lock:
            for name in reversed(list(self.mounted)):
                self.unmount(name)

    # ---------------------------------------------------------- guard

    def _plugin(self, plugin):
        if isinstance(plugin, Plugin):
            return plugin
        return self.plugins.get(plugin)

    def guard(self, plugin, point, fn, *args, timeout=None, on_timeout=None,
              **kwargs):
        """Call ``fn(*args, **kwargs)`` for ``plugin`` (a Plugin or a
        name) at ``point`` (``"setup"``, ``"command hello"``, ...).
        Returns ``(True, result)``, or ``(False, exception)`` after
        logging it and recording it as the plugin's ``error``. Catches
        ``Exception`` and ``SystemExit``, not ``KeyboardInterrupt``. With
        ``timeout`` (seconds) ``fn`` runs in a daemon thread; if it is not
        done in time the result is ``(False, TimeoutError)`` and the thread
        is left to finish on its own; ``on_timeout()`` is called first, to
        make what the thread still does harmless (hooks cancel their
        :class:`~pmtool.plugins.api.HookContext`). (A before-hook that *raises*
        ``Veto`` comes back as ``(False, Veto)``; callers that accept a
        raised Veto check for it.)"""
        if timeout is None:
            try:
                return True, fn(*args, **kwargs)
            except KeyboardInterrupt:
                raise
            except (Exception, SystemExit) as e:
                self._failed_at(plugin, point, e)
                return False, e
        box = {}

        def run():
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as e:  # reported below, in the caller
                box["error"] = e

        name = getattr(self._plugin(plugin), "name", plugin)
        t = threading.Thread(target=run, daemon=True,
                             name="pm-plugin-%s-%s" % (name, point))
        t.start()
        t.join(timeout)
        if t.is_alive():
            if on_timeout is not None:
                try:
                    on_timeout()
                except Exception as err:  # noqa: BLE001 - logged, not raised
                    self.log("plugin %s: on_timeout failed: %s" % (name, err))
            e = TimeoutError("timed out after %gs" % timeout)
            self._failed_at(plugin, point, e, tb=False)
            return False, e
        if "error" in box:
            self._failed_at(plugin, point, box["error"])
            return False, box["error"]
        return True, box.get("value")

    def _failed_at(self, plugin, point, e, tb=True):
        p = self._plugin(plugin)
        name = p.name if p is not None else str(plugin)
        msg = "%s: %s: %s" % (point, type(e).__name__, e)
        if p is not None:
            p.error = msg
        self.log("plugin %s failed in %s" % (name, msg), e if tb else None)

    # ---------------------------------------------------------- registry

    def _add(self, reg):
        with self._lock:
            self._seq += 1
            reg.seq = self._seq
            self._regs.append(reg)

    def _rank(self, reg):
        try:
            return (self.mounted.index(reg.plugin), reg.seq)
        except ValueError:  # still mounting: after everything mounted
            return (len(self.mounted), reg.seq)

    def registrations(self, kind=None, plugin=None):
        """Recorded registrations, filtered, in plugin mount order then
        registration order."""
        with self._lock:
            regs = [r for r in self._regs
                    if (kind is None or r.kind == kind)
                    and (plugin is None or r.plugin == plugin)]
        return sorted(regs, key=self._rank)

    def registry_empty(self, plugin=None):
        """True if nothing (or nothing of ``plugin``) is registered."""
        return not self.registrations(plugin=plugin)

    def commands(self):
        return self.registrations("command")

    def event_hooks(self, kind):
        """Event hook registrations whose kinds match event ``kind``."""
        return [r for r in self.registrations("event")
                if any(fnmatch.fnmatchcase(kind, k) for k in r.kinds)]

    def before_hooks(self, point):
        """``point`` is ``"before_merge"`` or ``"before_run_start"``."""
        return self.registrations(point)

    def find_route(self, plugin, method, parts):
        """``(registration, params)`` for ``METHOD /api/x/<plugin>/
        <parts...>``, or None. Literal segments beat placeholders."""
        best = None
        for r in self.registrations("route", plugin):
            if r.method != method:
                continue
            pat = r.path.split("/") if r.path else []
            if len(pat) != len(parts):
                continue
            params, literal = {}, 0
            for seg, val in zip(pat, parts):
                if seg.startswith("{"):
                    params[seg[1:-1]] = val
                elif seg == val:
                    literal += 1
                else:
                    break
            else:
                if best is None or literal > best[0]:
                    best = (literal, r, params)
        return (best[1], best[2]) if best else None

    def static_files(self, kind="static", plugin=None):
        """Registrations of board modules (``static``) or ``css``."""
        return self.registrations(kind, plugin)

    def resolve_static(self, plugin, rel):
        """Absolute file of a *declared* static/css path of a mounted
        plugin, else None (the server still checks it with
        ``server.resolve_static``)."""
        for kind in ("static", "css"):
            for r in self.registrations(kind, plugin):
                if r.path == rel:
                    return r.file
        return None

    def model_runner(self, name):
        for r in self.registrations("model_runner"):
            if r.name == name:
                return r.runner
        return None

    def test_runner(self, name):
        for r in self.registrations("test_runner"):
            if r.name == name:
                return r.func
        return None

    # ---------------------------------------------------------- commands

    def _command_func(self, reg):
        def run(ctx, args):
            try:
                result = reg.func(ctx, args)
            except KeyboardInterrupt:
                raise
            except _user_errors():
                raise
            except (Exception, SystemExit) as e:
                self._failed_at(reg.plugin, "command %s" % reg.name, e)
                raise _crash("plugin %s crashed in command %s: %s: %s"
                             % (reg.plugin, reg.name, type(e).__name__, e))
            if not isinstance(result, (tuple, list)) or len(result) != 2:
                raise _crash("plugin %s command %s returned %r, expected "
                             "(data, text)" % (reg.plugin, reg.name,
                                               type(result).__name__))
            return result
        run.plugin = reg.plugin
        return run

    @staticmethod
    def _drop_parser(sub, name):
        sub._name_parser_map.pop(name, None)
        sub._choices_actions = [a for a in sub._choices_actions
                                if getattr(a, "dest", None) != name]

    def apply_commands(self, sub, add_command):
        """Add every registered plugin command to argparse subparsers
        ``sub`` via ``add_command(sub, name, func, help)`` (``cli.
        add_command``), then its guarded ``configure(parser)``. Names
        already in ``sub.choices`` are skipped (built-ins win); a failing
        ``configure`` drops that command. Returns the names added."""
        added = []
        for reg in self.commands():
            if reg.name in sub.choices:
                self.log("plugin %s: command %s skipped, the name is taken"
                         % (reg.plugin, reg.name))
                continue
            help_text = ("[plugin %s] %s" % (reg.plugin, reg.help or "")).strip()
            parser = add_command(sub, reg.name, self._command_func(reg),
                                 help_text)
            if reg.configure is not None:
                ok, _ = self.guard(reg.plugin, "configure %s" % reg.name,
                                   reg.configure, parser)
                if not ok:
                    self._drop_parser(sub, reg.name)
                    continue
            added.append(reg.name)
        return added

    # ---------------------------------------------------------- reporting

    def report(self, everything=True):
        """``[Plugin.info()]``: the selected plugin per name, plus (with
        ``everything``) the other origins' copies as ``available``."""
        out = [p.info() for _, p in sorted(self.plugins.items())]
        if everything:
            chosen = {id(p) for p in self.plugins.values()}
            for p in self.found:
                if id(p) not in chosen:
                    info = p.info()
                    if info["state"] not in ("invalid", "incompatible"):
                        info["state"] = "available"
                    out.append(info)
        return out

    def board_payload(self):
        """``GET /api/plugins``: mounted and failed plugins with their
        module and CSS URLs."""
        out = []
        for name, p in sorted(self.plugins.items()):
            if p.state not in ("mounted", "failed"):
                continue
            out.append({"name": name, "version": p.version,
                        "origin": p.origin, "state": p.state,
                        "modules": [r.url for r in
                                    self.registrations("static", name)],
                        "css": [r.url for r in
                                self.registrations("css", name)],
                        "error": p.error})
        return {"plugins": out}


# -------------------------------------------------------------- singleton

_current = None
_current_key = None
_current_lock = threading.Lock()


def current(context="cli", project_root=None):
    """The process's kernel for ``context``. Re-created (after unmounting
    the old one) when the DB path, pm home or repo root changes."""
    global _current, _current_key
    from pmtool import db
    home = state_mod.pm_home()
    key = (str(db.db_path()), home, context,
           os.path.realpath(project_root) if project_root else None)
    with _current_lock:
        if _current is not None and _current_key == key:
            return _current
        old = _current
        _current, _current_key = None, None
    if old is not None:
        old.unmount_all()
    k = Kernel(context, home=home, project_root=project_root)
    with _current_lock:
        _current, _current_key = k, key
    return k


def peek():
    """The current kernel, or None (never creates one)."""
    return _current


def reset():
    """Unmount and forget the current kernel (tests, ``pm plugin``)."""
    global _current, _current_key
    with _current_lock:
        old, _current, _current_key = _current, None, None
    if old is not None:
        old.unmount_all()
