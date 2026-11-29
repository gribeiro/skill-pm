"""Who may grant plugin trust (design section 5, "Trust rules").

Plugins and ``hooks.json`` commands are local code run as the user, so
only the user adds or enables them, or changes a setting that decides
what code runs. :func:`trust_problem` is the one check, used by ``pm
plugin add|enable`` (``plugin_cli.trust_check``) and the hooks-bridge's
``pm hooks add``. It returns why not, or None:

1. A host agent marker in :data:`HOST_AGENT_ENVS` (``CLAUDECODE``,
   ``ANTIGRAVITY_AGENT``, ``CODEX_THREAD_ID``) identifies a Claude Code,
   Antigravity or Codex session. :data:`AGENT_ENVS` is those plus
   ``PM_AGENT``; :func:`pmtool.text_mask.agent_env` reads the same tuple.
2. ``PM_AGENT`` (:data:`AGENT_ENV`) is set: pm started this process tree
   for an agent (``squad_runtime.lead_env`` sets it for squad leads,
   ``pm worker`` runs and the request assistant, and their children
   inherit it).
3. Otherwise stdin and stdout must both be terminals. ``PM_PLUGIN_TRUST=1``
   (:data:`TRUST_ENV`) skips this only when pm is *not* using the real
   database and home (:func:`real_state` is None): ``PM_DB`` names another
   file, and pm's home (``PM_HOME``, else the DB's directory) is not
   the real one (``~/.skillpm``, ``~/.servicepm``, ``~/.claude/pm``). So tests and temp
   databases can grant trust from a script; the real database never can
   without a terminal.

Nothing overrides 1 or 2. These checks stop accidents and casual bypass
by an agent driving ``pm``; they don't stop a process running as the user
from editing pm's files or database directly (see the design doc).

Trust-gated settings: a manifest setting with ``"trusted": true`` is
stored under the reserved ``plugins.`` prefix (``plugins.<name>.<key>``,
:func:`pmtool.plugins.manifest.setting_pref_key`), which ``pm prefs
set|unset`` and ``PUT /api/prefs`` refuse; the plugin writes it from its
own trust-checked command. :func:`trusted_setting` finds the setting a
pref key belongs to (for refusal messages), :func:`migrate_settings` moves
a value stored under the old ``plugin.<name>.<key>`` key. Standard
library only.
"""

import os
import sys

try:
    import pwd
except ImportError:  # not POSIX
    pwd = None

AGENT_ENV = "PM_AGENT"
HOST_AGENT_ENVS = ("CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID")
# Every variable that says an agent runs this process: the one source of
# truth for plugin trust and for secret masking (text_mask.agent_env).
AGENT_ENVS = (AGENT_ENV,) + HOST_AGENT_ENVS
TRUST_ENV = "PM_PLUGIN_TRUST"
# Which host a marker means, in the order they are checked (a Codex shell
# started from Claude Code has both; the innermost host is named first).
# The one mapping for the knowledge base's provenance (kb.detect_host) and
# the connected hosts (pmtool.hosts).
HOST_KINDS = (("CODEX_THREAD_ID", "codex"),
              ("ANTIGRAVITY_AGENT", "antigravity"),
              ("CLAUDECODE", "claude-code"))


def host_kind(environ=None):
    """``codex``, ``antigravity`` or ``claude-code`` from the host markers
    in ``environ`` (default ``os.environ``), else None."""
    env = os.environ if environ is None else environ
    for name, kind in HOST_KINDS:
        if env.get(name):
            return kind
    return None


# ---------------------------------------------------------------- real DB

def _homes():
    """The user's home directories: ``$HOME`` and the password database's
    (an agent can change ``HOME``, not the latter)."""
    out = [os.path.expanduser("~")]
    try:
        out.append(pwd.getpwuid(os.getuid()).pw_dir)
    except (AttributeError, KeyError, OSError):
        pass
    return [h for h in out if h]


def default_db_paths():
    """Where pm's real database lives, for ``$HOME`` and the password
    database's home: ``home.default_db_paths`` (the SkillPM home, the older
    ``~/.servicepm`` and ``~/.claude/pm``, and a migration's destination)."""
    from pmtool import home
    out = []
    for h in _homes():
        for p in home.default_db_paths(dict(os.environ, HOME=h)):
            if p not in out:
                out.append(p)
    return out


def _same(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)  # symlinks and hard links too
    except OSError:
        pass
    return os.path.realpath(a) == os.path.realpath(b)


def real_state():
    """None when pm is using a non-default database and home (a test or a
    temp DB), else the path of the real one it is using. The home is
    ``paths.pm_home()``, where user plugins are installed: a temp DB in
    the real home (or ``PM_HOME`` set to it) still counts as real."""
    from pmtool import db
    path = os.path.abspath(str(db.db_path()))
    if not os.environ.get("PM_DB") or any(_same(path, d)
                                          for d in default_db_paths()):
        return path
    from pmtool import paths
    home = paths.pm_home()  # PM_HOME, else the DB's directory
    for d in default_db_paths():
        if _same(home, os.path.dirname(d)):
            return home
    return None


# ---------------------------------------------------------------- check

def _isatty(stream):
    try:
        return stream is not None and stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def terminals():
    """``[("stdin", bool), ("stdout", bool)]``: which are terminals."""
    return [("stdin", _isatty(sys.stdin)), ("stdout", _isatty(sys.stdout))]


def agent_problem():
    """Why an agent is running this (rules 1 and 2), or None. ``pm plugin
    disable`` and ``remove`` check only this: they grant no trust, but
    turning a plugin off is the user's choice too (an agent that turns off
    the knowledge base hides it from every later brief)."""
    for name in HOST_AGENT_ENVS:
        if os.environ.get(name):
            return "%s is set, so an agent is running this" % name
    if os.environ.get(AGENT_ENV):
        return ("%s is set, so an agent pm started (a squad lead, worker "
                "run or the request assistant) is running this" % AGENT_ENV)
    return None


def trust_problem():
    """None when the user is running this at a terminal (or a test with a
    temp database set ``PM_PLUGIN_TRUST=1``), else why not."""
    agent = agent_problem()
    if agent:
        return agent
    override = os.environ.get(TRUST_ENV, "").strip() == "1"
    real = real_state()
    if override and real is None:
        return None
    missing = [n for n, ok in terminals() if not ok]
    if not missing:
        return None
    why = "%s %s not a terminal" % (" and ".join(missing),
                                    "are" if len(missing) > 1 else "is")
    if override:
        why += ("; %s=1 is ignored on your real pm database (%s): it only "
                "works when PM_DB points at another database" % (TRUST_ENV,
                                                                 real))
    return why


# ---------------------------------------------------------------- settings

def _manifests(repo_root=None):
    """Manifests of every installed plugin (JSON only, no imports)."""
    from pmtool.plugins import kernel as kernel_mod
    k = kernel_mod.Kernel("cli", project_root=repo_root)
    return [p.manifest for p in k.discover() if p.manifest is not None]


def trusted_setting(key, repo_root=None):
    """``(plugin name, setting key, spec)`` when pref ``key`` holds (or,
    as ``plugin.<name>.<key>``, used to hold) a trust-gated setting of an
    installed plugin, else None. Never raises."""
    if not isinstance(key, str):
        return None
    parts = key.split(".")
    if len(parts) != 3 or parts[0] not in ("plugin", "plugins"):
        return None
    try:
        manifests = _manifests(repo_root)
    except Exception:
        return None
    for m in manifests:
        spec = m.settings.get(parts[2]) if m.name == parts[1] else None
        if isinstance(spec, dict) and spec.get("trusted") is True:
            return m.name, parts[2], spec
    return None


def setting_refusal(key, repo_root=None):
    """The refusal message for writing trust-gated pref ``key`` with ``pm
    prefs`` or ``PUT /api/prefs``, or None if it isn't one."""
    found = trusted_setting(key, repo_root)
    if found is None:
        if isinstance(key, str) and key.startswith("plugins.") \
                and key.count(".") == 2:
            name = key.split(".")[1]
            return ("%s is a trust-gated setting of plugin %s (it decides "
                    "what code runs), so only you can change it, with that "
                    "plugin's own command run in a terminal" % (key, name))
        return None
    name, skey, spec = found
    how = spec.get("set_with")
    return ("%s is a trust-gated setting of plugin %s (it decides what code "
            "runs), so only you can change it: run %s yourself in a terminal"
            % (key, name, "`%s`" % how if how else
               "that plugin's own command"))


def migrate_settings(conn, manifest):
    """Move trust-gated settings of ``manifest`` stored under the old
    ``plugin.<name>.<key>`` key to ``plugins.<name>.<key>`` (every scope).
    A value already at the new key wins; the old one is dropped. Call it
    only from a trust-checked command (``pm plugin enable`` does), since it
    adopts whatever the old key holds. Returns ``[{"from", "to", "scope",
    "project", "value", "kept"}]`` (``kept``: the value was moved, not
    dropped)."""
    from pmtool import prefs
    from pmtool.plugins import manifest as manifest_mod
    from pmtool.storage import load_json
    out = []
    for skey, spec in sorted(manifest.settings.items()):
        if not (isinstance(spec, dict) and spec.get("trusted") is True):
            continue
        old = manifest_mod.legacy_pref_key(manifest.name, skey)
        new = manifest_mod.setting_pref_key(manifest.name, skey, spec)
        rows = conn.execute("SELECT scope, project, value FROM prefs WHERE "
                            "key = ? ORDER BY scope, project",
                            (old,)).fetchall()
        for r in rows:
            scope, proj = r["scope"], r["project"] or None
            value = load_json(r["value"], None)
            there = prefs.list_prefs(conn, scope, proj).get(new)
            kept = there is None and value is not None
            if kept:
                prefs.set_pref(conn, scope, new, value, proj)
            prefs.unset_pref(conn, scope, old, proj)
            out.append({"from": old, "to": new, "scope": scope,
                        "project": proj, "value": value, "kept": kept})
    return out
