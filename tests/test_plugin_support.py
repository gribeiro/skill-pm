"""Shared fixtures for the plugin tests (no tests here).

:class:`PluginTestCase` points ``PM_DB`` and ``PM_HOME`` at a temp dir,
gives ``self.builtin`` / ``self.user`` / ``self.repo`` plugin locations
inside it, and cleans up the kernel singleton and any ``pm_plugin_*``
modules afterwards. :func:`make_plugin` writes a plugin directory.
"""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import state as state_mod

REAL_BUILTIN_DIR = kernel_mod.BUILTIN_DIR


def manifest(name, **fields):
    """A minimal valid manifest dict for ``name``, updated by ``fields``
    (a value of None removes the field)."""
    m = {"manifest": 1, "name": name, "version": "1.0.0",
         "description": "test plugin %s" % name, "pm": ">=0.1", "api": 1}
    for k, v in fields.items():
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    return m


def make_plugin(base, name, code=None, files=None, raw=None, dirname=None,
                **fields):
    """Write ``<base>/<dirname or name>/`` with a manifest and, when
    ``code`` is given, ``plugin.py`` (dedented) as the entry. ``files``
    maps relative paths to contents. ``raw`` replaces the manifest text.
    Returns the plugin directory."""
    root = os.path.join(base, dirname or name)
    os.makedirs(root, exist_ok=True)
    if code is not None:
        fields.setdefault("entry", "plugin.py")
        with open(os.path.join(root, "plugin.py"), "w") as f:
            f.write(textwrap.dedent(code))
    for rel, text in (files or {}).items():
        full = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    with open(os.path.join(root, "pm-plugin.json"), "w") as f:
        f.write(raw if raw is not None else json.dumps(manifest(name, **fields),
                                                       indent=2))
    return root


class PluginTestCase(unittest.TestCase):
    def setUp(self):
        # A kernel left by an earlier test in this process (any test that
        # starts a BoardServer mounts one) would make boot.wanted() True:
        # start from none.
        kernel_mod.reset()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "home")
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile,
                                           "PM_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("PM_NO_PLUGINS", None)
        self.builtin = os.path.join(self.tmp, "builtin")
        self.user = os.path.join(self.home, "plugins")
        self.repo = os.path.join(self.tmp, "repo")
        for d in (self.builtin, self.user, self.repo):
            os.makedirs(d)
        # Kernels made without builtin_dir (kernel.current, boot.*) see the
        # temp built-ins, not the real ones (hooks-bridge, ...); tests of a
        # real built-in pass REAL_BUILTIN_DIR.
        builtin = mock.patch.object(kernel_mod, "BUILTIN_DIR", self.builtin)
        builtin.start()
        self.addCleanup(builtin.stop)
        self.project_plugins = os.path.join(self.repo, ".pm", "plugins")
        os.makedirs(self.project_plugins)
        # Where plugin code reports side effects.
        self.marks = os.path.join(self.tmp, "marks")
        os.makedirs(self.marks)
        self.addCleanup(self._cleanup_modules)
        self.addCleanup(kernel_mod.reset)

    @staticmethod
    def _cleanup_modules():
        for k in [k for k in sys.modules if k.startswith("pm_plugin_")]:
            sys.modules.pop(k, None)

    def plugin(self, name, code=None, where=None, **fields):
        """A plugin in the user dir (or ``where``)."""
        return make_plugin(where or self.user, name, code, **fields)

    def kernel(self, **kw):
        kw.setdefault("home", self.home)
        kw.setdefault("builtin_dir", self.builtin)
        kw.setdefault("user_dir", self.user)
        kw.setdefault("project_root", self.repo)
        return kernel_mod.Kernel(kw.pop("context", "cli"), **kw)

    def record(self, root, origin="user", version="1.0.0"):
        """An enable record pinning ``root`` as it is now."""
        return {"origin": origin, "path": os.path.realpath(root),
                "digest": None if origin == "builtin"
                else state_mod.digest(root),
                "version": version, "enabled_at": "2026-01-01T00:00:00Z"}

    def state(self, *names, origin="user", disabled=(), project_disabled=(),
              where=None):
        """A State enabling ``names`` (plugins in ``where``, default the
        user dir) as they are on disk now."""
        base = where or {"user": self.user, "builtin": self.builtin,
                         "project": self.project_plugins}[origin]
        enabled = {n: self.record(os.path.join(base, n), origin)
                   for n in names}
        return state_mod.State(enabled, disabled, project_disabled)

    def mark(self, name, text="x"):
        """Python source (a statement) appending ``text`` to the
        side-effect file ``name``."""
        return ("with open(%r, 'a') as _f: _f.write(%r)\n"
                % (os.path.join(self.marks, name), text))

    def mark_func(self, name, text="x"):
        """Python source defining ``_mark()``, which calls :meth:`mark`."""
        return "def _mark():\n    " + self.mark(name, text)

    def marked(self, name):
        return os.path.exists(os.path.join(self.marks, name))

    def read_log(self):
        return "\n".join(state_mod.log_tail(500, home=self.home))
