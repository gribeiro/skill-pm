"""``pm plugin list|info|add|enable|disable|remove|doctor`` (design section 8).

Everything here goes through the kernel's own modules: ``manifest.load``
validates, ``Kernel.discover``/``resolve`` say what is installed and what
would mount, ``state.enable``/``disable``/``forget`` write the prefs
records. Only ``doctor`` imports plugin code (on purpose, to report what
breaks); the other commands read JSON and directories only, so a broken
plugin can always be listed, disabled and removed.

Trust gate (design 5, rule 4; open question 9: trust is granted by the
user only): ``add`` and ``enable`` make pm run new code as the user, so
they refuse unless the user runs them at a terminal
(:func:`pmtool.plugin_trust.trust_problem`: never with ``CLAUDECODE``,
``ANTIGRAVITY_AGENT``, ``CODEX_THREAD_ID`` or ``PM_AGENT`` set; stdin and stdout must be terminals; ``PM_PLUGIN_TRUST=1``
skips the terminal check only on a non-default ``PM_DB``). There is no
flag to skip it. ``enable`` also moves the plugin's trust-gated settings
from their old ``plugin.<name>.<key>`` prefs (``plugin_trust.migrate_settings``).
``disable`` and ``remove`` turn a plugin off, which is the user's choice
too: they refuse under an agent marker (:func:`user_check`,
``plugin_trust.agent_problem``), with no terminal needed. ``list``,
``info`` and ``doctor`` always work.

Dependencies: ``enable NAME`` also enables (and pins) the plugins NAME
``requires`` that aren't enabled yet, and says which; ``disable NAME``
disables the enabled plugins that depend on NAME first, and says which.
"""

import argparse
import importlib
import json
import os
import shutil

from pmtool import cli, db, gitops, plugin_trust
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod

# Set to 1 to skip the terminal check; only works on a non-default PM_DB.
TRUST_ENV = plugin_trust.TRUST_ENV

# Resolved states of a plugin the user asked to run (record or default).
WANTED = ("enabled", "mounted", "failed", "blocked", "changed", "unmounted",
          "mounting")
UNUSABLE = ("invalid", "incompatible")
CONFLICT_KEYS = ("commands", "model_runners", "test_runners")
LOG_LINES = 20


# ---------------------------------------------------------------- helpers

def trust_problem():
    """None when the user is running this, else why not
    (:func:`pmtool.plugin_trust.trust_problem`)."""
    return plugin_trust.trust_problem()


def trust_check(args, action):
    """Raise PMError unless the user (not an agent) is running ``action``."""
    why = trust_problem()
    if why:
        raise cli.PMError(
            "`pm plugin %s` lets pm run plugin code as you, so only you can "
            "do it (%s). Run `pm plugin %s ...` yourself in a terminal"
            % (action, why, action))


def user_check(action, name):
    """Raise PMError when an agent runs ``pm plugin disable|remove``: only
    the user turns plugins on or off (no terminal needed: a script of the
    user's may still turn one off)."""
    why = plugin_trust.agent_problem()
    if why:
        raise cli.PMError(
            "`pm plugin %s` is the user's action: turning a plugin off "
            "changes what pm does for everyone working on the project (for "
            "kb, the knowledge every later brief carries), so only you can "
            "do it (%s). Ask the user to run `pm plugin %s %s` in a terminal"
            % (action, why, action, name))


def _project(ctx):
    try:
        return ctx.project
    except (cli.PMError, gitops.GitError, OSError):
        return None


def _known_project(ctx):
    """The current project if it exists in the DB (else None)."""
    name = _project(ctx)
    if name and os.path.exists(str(db.db_path())) \
            and db.get_project(ctx.conn, name) is not None:
        return name
    return None


def _repo_root(ctx):
    try:
        return gitops.repo_root(ctx.repo)
    except (gitops.GitError, OSError):
        return None


def _kernel(ctx, singleton=False):
    root = _repo_root(ctx)
    if singleton:
        return kernel_mod.current("cli", project_root=root)
    return kernel_mod.Kernel("cli", project_root=root)


def _read_state(ctx, project):
    """Enable state without creating the DB (unless it is already open)."""
    if ctx._conn is not None:
        return state_mod.read_conn(ctx.conn, project)
    return state_mod.read(project)


def _resolved(ctx, project=None):
    """A kernel with ``plugins``/``found`` filled in from a resolve (no
    imports), and the state used."""
    k = _kernel(ctx)
    st = _read_state(ctx, project)
    k.plugins, k.found, k.order = k.resolve(st)
    return k, st


def _is_enabled(p, st):
    if st.is_disabled(p.name):
        return False
    if p.name in st.enabled:
        rec = st.enabled[p.name]
        return (rec.get("origin") == p.origin and isinstance(rec.get("path"), str)
                and os.path.realpath(rec["path"]) == os.path.realpath(p.root))
    return bool(p.origin == "builtin" and p.manifest is not None
                and p.manifest.default_enabled)


def _rows(k, st, everything=True):
    """``Kernel.report`` rows plus ``enabled`` and ``status`` (the resolved
    state, or the last load outcome from status.json when it was mounted,
    failed or blocked at load time)."""
    last = state_mod.read_status(k.home)
    by_root = {}
    for p in list(k.plugins.values()) + list(k.found):
        by_root.setdefault((p.name, p.origin, p.root), p)
    out = []
    for info in k.report(everything):
        p = by_root.get((info["name"], info["origin"], info["path"]))
        selected = k.plugins.get(info["name"]) is p
        info["enabled"] = bool(p is not None and selected and _is_enabled(p, st))
        status, prev = info["state"], last.get(info["name"])
        if selected and status == "enabled" and isinstance(prev, dict) \
                and prev.get("path") == info["path"] \
                and prev.get("state") in ("mounted", "failed", "blocked"):
            status = prev["state"]
            if prev.get("error") and not info["error"]:
                info["error"] = prev["error"]
        info["status"] = status
        out.append(info)
    return out


def _table(rows, headers):
    widths = [max(len(str(r[i])) for r in rows + [headers])
              for i in range(len(headers))]
    lines = []
    for r in [headers] + rows:
        lines.append("  ".join(str(c).ljust(w)
                               for c, w in zip(r, widths)).rstrip())
    return lines


def _candidates(k, name, origin=None):
    return [p for p in k.found if p.name == name
            and (origin is None or p.origin == origin)]


def _usable(cands):
    return [p for p in cands
            if p.manifest is not None and p.state not in UNUSABLE]


def _pick(k, name, origin=None):
    """The one installed copy of ``name`` to enable."""
    cands = _candidates(k, name, origin)
    if not cands:
        where = " with origin %s" % origin if origin else ""
        raise KeyError("no plugin named %r%s (see `pm plugin list`)"
                       % (name, where))
    usable = _usable(cands)
    if not usable:
        p = cands[0]
        raise ValueError("plugin %s (%s, %s) can't be enabled: %s: %s"
                         % (name, p.origin, p.root, p.state, p.error))
    if len(usable) > 1:
        raise ValueError("plugin %s is installed in several places (%s); "
                         "choose one with --origin"
                         % (name, ", ".join("%s: %s" % (p.origin, p.root)
                                            for p in usable)))
    return usable[0]


def _pick_dep(k, st, dep, needed_by):
    """The copy of dependency ``dep`` to enable along with ``needed_by``."""
    cands = _candidates(k, dep)
    usable = _usable(cands)
    rec = st.enabled.get(dep)
    if rec and isinstance(rec.get("path"), str):
        for p in usable:
            if p.origin == rec.get("origin") and \
                    os.path.realpath(p.root) == os.path.realpath(rec["path"]):
                return p
    if not cands:
        raise ValueError("%s requires %s, which is not installed (add it "
                         "with `pm plugin add PATH`)" % (needed_by, dep))
    if not usable:
        raise ValueError("%s requires %s, which can't be enabled: %s: %s"
                         % (needed_by, dep, cands[0].state, cands[0].error))
    if len(usable) > 1:
        raise ValueError("%s requires %s, which is installed in several "
                         "places (%s); enable it first with `pm plugin enable "
                         "%s --origin ORIGIN`"
                         % (needed_by, dep, ", ".join(p.origin for p in usable),
                            dep))
    return usable[0]


def _plan_enable(k, st, target):
    """``[(Plugin, was_state)]`` to enable, dependencies first, ending with
    ``target``. Raises before anything is written."""
    plan, planned = [], {}

    def visit(p, chain):
        for dep, spec in sorted(p.manifest.requires.items()):
            if dep in chain:
                raise ValueError("dependency cycle: %s"
                                 % " -> ".join(list(chain) + [dep]))
            q = planned.get(dep)
            if q is None:
                cur = k.plugins.get(dep)
                if cur is not None and cur.manifest is not None \
                        and cur.state == "enabled":
                    q = cur  # already enabled and its requirements are met
                else:
                    q = _pick_dep(k, st, dep, p.name)
                    visit(q, chain + [dep])
                    if dep not in planned:
                        planned[dep] = q
                        plan.append((q, cur.state if cur is not None
                                     else "available"))
            if not manifest_mod.in_range(q.manifest.version, spec):
                raise ValueError("%s requires %s %s, but the installed one is "
                                 "%s" % (p.name, dep, spec, q.manifest.version))

    visit(target, [target.name])
    plan.append((target, None))
    for p, _ in plan:
        if p.origin != "builtin":
            state_mod.digest(p.root)  # DigestError (a ValueError) if too big
    return plan


def _do_enable(ctx, name, origin=None):
    project = _known_project(ctx)
    k, st = _resolved(ctx, project)
    target = _pick(k, name, origin)
    plan = _plan_enable(k, st, target)
    moved = []
    for p, _ in plan:
        state_mod.enable(ctx.conn, p.manifest, project)
        moved += plugin_trust.migrate_settings(ctx.conn, p.manifest)
    k2, st2 = _resolved(ctx, project)
    final = k2.plugins.get(name)
    deps = [{"name": p.name, "origin": p.origin, "version": p.version,
             "was": was} for p, was in plan[:-1]]
    data = {"plugin": name, "origin": target.origin, "path": target.root,
            "version": target.version,
            "enabled": [p.name for p, _ in plan],
            "dependencies": deps,
            "state": final.state if final is not None else None,
            "error": final.error if final is not None else None,
            "moved_settings": moved}
    lines = []
    for mv in moved:
        where = "project %s" % mv["project"] if mv["project"] else "global"
        if mv["kept"]:
            lines.append("moved %s to %s (%s), check it: %s"
                         % (mv["from"], mv["to"], where,
                            json.dumps(mv["value"], sort_keys=True)))
        else:
            lines.append("dropped old %s (%s): %s is already set"
                         % (mv["from"], where, mv["to"]))
    if deps:
        lines.append("%s requires %s; enabling %s too: %s"
                     % (name, ", ".join(sorted(target.manifest.requires)),
                        "it" if len(deps) == 1 else "them",
                        ", ".join("%s %s (%s, was %s)"
                                  % (d["name"], d["version"], d["origin"],
                                     d["was"]) for d in deps)))
    lines.append("enabled %s %s (%s, %s)" % (name, target.version,
                                            target.origin, target.root))
    if final is not None and final.state != "enabled":
        lines.append("note: %s is %s: %s" % (name, final.state, final.error))
    return data, "\n".join(lines)


def _dependants(k, name):
    """Wanted plugins that depend on ``name`` (transitively), in the order
    to disable them: the furthest dependants first."""
    wanted = {n: p for n, p in k.plugins.items()
              if p.manifest is not None and p.state in WANTED + ("replaced",)}
    order, seen = [], set()

    def visit(n):
        for m in sorted(wanted):
            if m not in seen and n in wanted[m].manifest.requires:
                seen.add(m)
                visit(m)
                order.append(m)

    seen.add(name)
    visit(name)
    return order


def _do_disable(ctx, name, project=None):
    k, st = _resolved(ctx, project)
    if name not in k.plugins and name not in st.enabled:
        raise KeyError("no plugin named %r (see `pm plugin list`)" % name)
    deps = _dependants(k, name)
    already = st.is_disabled(name)
    for n in deps + [name]:
        state_mod.disable(ctx.conn, n, project)
    data = {"plugin": name, "disabled": deps + [name], "dependants": deps,
            "scope": "project" if project else "global", "project": project,
            "already_disabled": already}
    where = " in project %s" % project if project else ""
    lines = []
    if deps:
        lines.append("%s depend%s on %s; disabling %s first: %s"
                     % (", ".join(deps), "s" if len(deps) == 1 else "",
                        name, "it" if len(deps) == 1 else "them",
                        ", ".join(deps)))
    lines.append("%s %s%s" % ("already disabled:" if already and not deps
                              else "disabled", name, where))
    return data, "\n".join(lines)


# ---------------------------------------------------------------- commands

def cmd_list(ctx, args):
    k, st = _resolved(ctx, _project(ctx))
    rows = _rows(k, st, everything=args.all)
    if not rows:
        return ({"plugins": [], "user_dir": k.user_dir},
                "no plugins found (add one with `pm plugin add PATH`; user "
                "plugins live in %s)" % k.user_dir)
    table = _table([[r["name"], r["version"] or "-", r["origin"],
                     "yes" if r["enabled"] else "no", r["status"],
                     r["provides"] or "-"] for r in rows],
                   ["NAME", "VERSION", "ORIGIN", "ENABLED", "STATUS",
                    "PROVIDES"])
    for r in rows:
        if r["error"]:
            table.append("  %s (%s): %s" % (r["name"], r["origin"], r["error"]))
    return {"plugins": rows, "user_dir": k.user_dir}, "\n".join(table)


def _settings(ctx, m, project):
    if not m.settings:
        return {}
    stored = {}
    if os.path.exists(str(db.db_path())):
        from pmtool import prefs
        try:
            stored = prefs.get_prefs(ctx.conn, project)
        except KeyError:
            stored = prefs.get_prefs(ctx.conn, None)
    out = {}
    for key, spec in sorted(m.settings.items()):
        pk = manifest_mod.setting_pref_key(m.name, key, spec)
        item = {"key": pk, "type": spec["type"],
                "trusted": spec.get("trusted") is True,
                "set_with": spec.get("set_with"),
                "default": manifest_mod.setting_default(spec),
                "description": spec.get("description"),
                "scope": spec.get("scope", "both"), "stored": pk in stored,
                "value": manifest_mod.setting_default(spec), "error": None}
        if pk in stored:
            try:
                item["value"] = manifest_mod.check_setting(key, spec,
                                                           stored[pk])
            except ValueError as e:
                item["error"] = str(e)
        out[key] = item
    return out


def cmd_info(ctx, args):
    project = _project(ctx)
    k, st = _resolved(ctx, project)
    rows = [r for r in _rows(k, st) if r["name"] == args.name
            and (args.origin is None or r["origin"] == args.origin)]
    if not rows:
        raise KeyError("no plugin named %r (see `pm plugin list`)" % args.name)
    row = rows[0]
    p = next((c for c in k.found if c.name == row["name"]
              and c.origin == row["origin"] and c.root == row["path"]),
             k.plugins.get(args.name))
    m = p.manifest if p is not None else None
    data = {"plugin": row, "manifest": m.to_dict() if m else None,
            "record": st.enabled.get(args.name),
            "disabled": st.is_disabled(args.name),
            "last_status": state_mod.read_status(k.home).get(args.name),
            "settings": _settings(ctx, m, project) if m else {},
            "copies": rows[1:]}
    lines = ["%s %s (%s)" % (row["name"], row["version"] or "?",
                             row["origin"]),
             "  path:     %s" % row["path"],
             "  enabled:  %s" % ("yes" if row["enabled"] else "no"),
             "  status:   %s" % row["status"]]
    if row["error"]:
        lines.append("  error:    %s" % row["error"])
    if m:
        lines.append("  about:    %s" % m.description)
        lines.append("  pm:       %s   api: %s" % (m.pm, m.api))
        if m.requires:
            lines.append("  requires: %s" % ", ".join(
                "%s %s" % kv for kv in sorted(m.requires.items())))
        if m.replaces:
            lines.append("  replaces: %s" % ", ".join(m.replaces))
        lines.append("  provides: %s" % m.summary())
        for w in m.warnings:
            lines.append("  warning:  %s" % w)
    rec = data["record"]
    if rec:
        lines.append("  pinned:   %s %s at %s (%s)"
                     % (rec.get("origin"), rec.get("version"),
                        rec.get("path"), rec.get("digest") or "no digest"))
    for key, s in data["settings"].items():
        lines.append("  setting %s = %s%s%s%s" % (
            key, json.dumps(s["value"]),
            "" if s["stored"] else " (default)",
            "  [trust-gated: %s]" % (s["set_with"] or "plugin command")
            if s["trusted"] else "",
            "  [stored value ignored: %s]" % s["error"] if s["error"] else ""))
    for c in rows[1:]:
        lines.append("  also:     %s %s at %s (%s)"
                     % (c["origin"], c["version"] or "?", c["path"],
                        c["status"]))
    return data, "\n".join(lines)


def _rm(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def _in_user_dir(path, udir):
    return os.path.realpath(os.path.dirname(os.path.abspath(path))) == \
        os.path.realpath(udir)


def cmd_add(ctx, args):
    trust_check(args, "add")
    src = os.path.abspath(os.path.expanduser(args.path))
    if not os.path.isdir(src):
        raise ValueError("not a directory: %s" % src)
    m = manifest_mod.load(src, "user")  # ManifestError lists every problem
    if not args.link:
        state_mod.digest(src)  # refuse to copy more than the 2 MiB cap
    udir = state_mod.user_dir()
    dest = os.path.join(udir, m.name)
    if os.path.realpath(src) == os.path.realpath(dest):
        raise ValueError("%s is already the installed copy in %s"
                         % (src, udir))
    replaced = os.path.lexists(dest)
    if replaced and not args.replace:
        raise ValueError("plugin %s is already installed at %s; pass "
                         "--replace to overwrite it" % (m.name, dest))
    os.makedirs(udir, exist_ok=True)
    tmp = os.path.join(udir, ".adding-%s" % m.name)
    _rm(tmp)
    try:
        if args.link:
            os.symlink(os.path.realpath(src), tmp, target_is_directory=True)
        else:
            shutil.copytree(src, tmp, symlinks=True,
                            ignore=shutil.ignore_patterns(
                                ".git", "__pycache__", "*.pyc"))
        if replaced:
            _rm(dest)
        os.replace(tmp, dest)
    finally:
        _rm(tmp)
    manifest_mod.load(dest, "user")
    data = {"plugin": m.name, "version": m.version, "path": dest,
            "source": src, "link": bool(args.link), "replaced": replaced,
            "enabled": None}
    lines = ["%s %s %s %s" % ("linked" if args.link else "copied", m.name,
                              m.version, "%s -> %s" % (dest, src)
                              if args.link else "to %s" % dest)]
    if args.link:
        lines.append("note: edits in %s change the plugin; run `pm plugin "
                     "enable %s` again after editing" % (src, m.name))
    if args.enable:
        edata, etext = _do_enable(ctx, m.name, "user")
        data["enabled"] = edata
        lines.append(etext)
    else:
        lines.append("not enabled yet: run `pm plugin enable %s`" % m.name)
    return data, "\n".join(lines)


def cmd_enable(ctx, args):
    trust_check(args, "enable")
    return _do_enable(ctx, args.name, args.origin)


def cmd_disable(ctx, args):
    user_check("disable", args.name)
    project = None
    if args.project_layer:
        ctx.require_project()
        project = ctx.project
    return _do_disable(ctx, args.name, project)


def cmd_remove(ctx, args):
    user_check("remove", args.name)
    k, st = _resolved(ctx, None)
    cands = _candidates(k, args.name, "user")
    if not cands:
        others = _candidates(k, args.name)
        if others:
            raise ValueError("plugin %s is not a user plugin (%s); only "
                             "plugins added with `pm plugin add` can be "
                             "removed: use `pm plugin disable %s`"
                             % (args.name, ", ".join(p.origin for p in others),
                                args.name))
        raise KeyError("no plugin named %r (see `pm plugin list`)" % args.name)
    p = cands[0]
    if not _in_user_dir(p.root, k.user_dir):
        raise ValueError("refusing to remove %s: not in %s"
                         % (p.root, k.user_dir))
    rec = st.enabled.get(args.name)
    pinned = bool(rec) and rec.get("origin") == "user"
    data = {"plugin": args.name, "path": p.root,
            "link": os.path.islink(p.root), "disabled": [],
            "dependants": [], "forgotten": False}
    lines = []
    if pinned:
        ddata, dtext = _do_disable(ctx, args.name)
        data["disabled"], data["dependants"] = ddata["disabled"], \
            ddata["dependants"]
        lines.append(dtext)
        data["forgotten"] = state_mod.forget(ctx.conn, args.name)
    _rm(p.root)
    lines.append("removed %s (%s %s)" % (
        args.name, "link" if data["link"] else "copy", p.root))
    data["data_dir"] = state_mod.data_dir(args.name, create=False)
    if os.path.isdir(data["data_dir"]):
        lines.append("its data is kept in %s" % data["data_dir"])
    return data, "\n".join(lines)


def builtin_commands():
    """Names of pm's own top-level commands (without plugin commands)."""
    parser = argparse.ArgumentParser(add_help=False)
    sub = parser.add_subparsers()
    for register in cli.REGISTRARS:
        register(sub)
    for mod in cli.PLUGINS:
        importlib.import_module(mod).register(sub)
    names = set(sub.choices)
    names.add("plugin")
    return names


def _conflicts(k, wanted, builtins):
    out = []
    for key in CONFLICT_KEYS:
        owners = {}
        for n in sorted(wanted):
            for item in k.plugins[n].manifest.provides[key]:
                owners.setdefault(item, []).append(n)
        label = key[:-1].replace("_", " ")
        for item, names in sorted(owners.items()):
            if key == "commands" and item in builtins:
                out.append({"kind": label, "item": item,
                            "plugins": ["pm"] + names,
                            "message": "command %r is a built-in pm command; "
                            "%s can't provide it" % (item, ", ".join(names))})
            elif len(names) > 1:
                out.append({"kind": label, "item": item, "plugins": names,
                            "message": "%s %r is provided by %s; only %s gets "
                            "it" % (label, item, " and ".join(names),
                                    names[0])})
    return out


def _dep_problems(k, wanted, p):
    out = []
    for dep, spec in sorted(p.manifest.requires.items()):
        q = k.plugins.get(dep)
        if q is None or q.manifest is None:
            out.append(("missing_dependency", "%s requires %s, which is not "
                        "installed" % (p.name, dep)))
        elif dep not in wanted:
            out.append(("dependency_disabled", "%s requires %s, which is %s "
                        "(enable it with `pm plugin enable %s`)"
                        % (p.name, dep, q.state, dep)))
        elif not manifest_mod.in_range(q.manifest.version, spec):
            out.append(("dependency_version", "%s requires %s %s, found %s"
                        % (p.name, dep, spec, q.manifest.version)))
    return out


def cmd_doctor(ctx, args):
    from pmtool.plugins import boot
    project = _project(ctx)
    last = state_mod.read_status()
    st = _read_state(ctx, project)
    safe_mode = boot.disabled()
    builtins = builtin_commands()
    if safe_mode:
        k = _kernel(ctx)
        k.plugins, k.found, k.order = k.resolve(st)
    else:
        k = _kernel(ctx, singleton=True)
        k.load(st, project, builtins)
    problems, warnings = [], []

    def problem(p, kind, message):
        problems.append({"plugin": p.name, "origin": p.origin, "kind": kind,
                         "message": message})

    def warn(p, message):
        warnings.append({"plugin": p.name, "origin": p.origin,
                         "message": message})

    wanted = {n for n, p in k.plugins.items()
              if p.manifest is not None and p.state in WANTED}
    if safe_mode:
        warnings.append({"plugin": None, "origin": None,
                         "message": "PM_NO_PLUGINS is set: nothing was "
                         "imported, load errors are not checked"})
    for name, p in sorted(k.plugins.items()):
        deps = _dep_problems(k, wanted, p) if name in wanted else []
        for kind, msg in deps:
            problem(p, kind, msg)
        if p.state in ("failed", "changed", "incompatible") and \
                (p.record or name in wanted):
            problem(p, "load_error" if p.state == "failed" else p.state,
                    p.error or p.state)
        elif p.state == "blocked" and not deps:
            problem(p, "blocked", p.error or "blocked")
        elif p.state == "invalid" and p.record:
            problem(p, "invalid", p.error or "invalid manifest")
        elif p.state == "mounted" and p.error:
            warn(p, "last error: %s" % p.error)
        if p.state == "mounted" and p.api is not None \
                and p.manifest.settings and os.path.exists(str(db.db_path())):
            p.api.settings(ctx.conn, _known_project(ctx))
    chosen = {id(p) for p in k.plugins.values()}
    for p in k.found:
        if p.state in UNUSABLE and (id(p) not in chosen or not p.record):
            warn(p, "%s (%s): %s" % (p.state, p.root, p.error))
    for name, p in sorted(k.plugins.items()):
        for w in p.warnings:
            warn(p, w)
        for n in p.notes:
            warn(p, n)
        if len(_usable(_candidates(k, name))) > 1:
            warn(p, "installed in several places (%s); %s is the one used"
                 % (", ".join(c.origin for c in _usable(_candidates(k, name))),
                    p.origin))
    # Board keys the board uses itself (pmtool/plugins/keys.py).
    from pmtool.plugins import keys as keys_mod
    reserved = keys_mod.reserved_keys()
    for name, p in sorted(k.plugins.items()):
        if name in wanted and p.manifest is not None:
            for msg in keys_mod.clashes(p.manifest, p.root, reserved):
                problem(p, "key_clash", msg)
    # Board pages that are the board's own, or another plugin's
    # (pmtool/plugins/pages.py).
    from pmtool.plugins import pages as pages_mod
    builtin_pages, page_owner = pages_mod.builtin_paths(), {}
    for name in list(k.order or sorted(k.plugins)):
        p = k.plugins.get(name)
        if name not in wanted or p is None or p.manifest is None:
            continue
        for msg in pages_mod.clashes(p.manifest, builtin_pages):
            problem(p, "page_clash", msg)
        for pg in pages_mod.declared(p.manifest):
            if pg in builtin_pages:
                continue
            if pg in page_owner:
                problem(p, "page_clash", "page %s is also plugin %s's; %s "
                        "keeps it" % (pg, page_owner[pg], page_owner[pg]))
            else:
                page_owner[pg] = name
    conflicts = _conflicts(k, wanted, builtins)
    for c in conflicts:
        problems.append({"plugin": c["plugins"][-1], "origin": None,
                         "kind": "conflict", "message": c["message"]})
    log = state_mod.log_tail(LOG_LINES, home=k.home)
    data = {"ok": not problems, "problems": problems, "warnings": warnings,
            "conflicts": conflicts, "mounted": list(k.mounted),
            "plugins": _rows(k, st), "last_status": last, "log": log,
            "safe_mode": safe_mode}
    if problems:
        ctx.exit_code = 1
    lines = ["mounted: %s" % (", ".join(k.mounted) or "none")]
    if not problems and not warnings:
        lines.append("no problems found")
    for pr in problems:
        lines.append("problem: %s: %s" % (pr["kind"], pr["message"])
                     if pr["kind"] == "conflict" else
                     "problem: %s (%s): %s: %s" % (pr["plugin"], pr["origin"],
                                                    pr["kind"], pr["message"]))
    for w in warnings:
        lines.append("warning: %s%s" % ("%s: " % w["plugin"] if w["plugin"]
                                        else "", w["message"]))
    if log and (problems or args.log):
        lines.append("last lines of %s:" % os.path.join(k.user_dir,
                                                        state_mod.LOG_FILE))
        lines.extend("  " + line for line in log)
    return data, "\n".join(lines)


# ---------------------------------------------------------------- parser

def register(subparsers):
    p = cli.add_command(subparsers, "plugin", None,
                        "list, add, enable, disable and check pm plugins")
    psub = p.add_subparsers(dest="plugin_cmd", metavar="COMMAND",
                            required=True)

    def origin(q):
        q.add_argument("--origin", choices=manifest_mod.ORIGINS,
                       help="which copy, when the name exists in several "
                       "places")

    q = cli.add_command(psub, "list", cmd_list,
                        "installed plugins: version, origin, enabled, status")
    q.add_argument("--all", action="store_true",
                   help="also list copies in other origins that don't mount")

    q = cli.add_command(psub, "info", cmd_info,
                        "one plugin: manifest, enable record, settings, "
                        "last error")
    q.add_argument("name")
    origin(q)

    q = cli.add_command(psub, "add", cmd_add,
                        "install a local plugin directory as a user plugin")
    q.add_argument("path", help="directory holding pm-plugin.json")
    q.add_argument("--link", action="store_true",
                   help="symlink the directory instead of copying it")
    q.add_argument("--replace", action="store_true",
                   help="overwrite an installed plugin of the same name")
    q.add_argument("--enable", action="store_true",
                   help="enable it (and its dependencies) right away")

    q = cli.add_command(psub, "enable", cmd_enable,
                        "enable a plugin and the plugins it requires")
    q.add_argument("name")
    origin(q)

    q = cli.add_command(psub, "disable", cmd_disable,
                        "disable a plugin and the plugins that require it")
    q.add_argument("name")
    q.add_argument("--this-project", dest="project_layer",
                   action="store_true",
                   help="only for the current project (-p/--project)")

    q = cli.add_command(psub, "remove", cmd_remove,
                        "disable and delete a user plugin")
    q.add_argument("name")

    q = cli.add_command(psub, "doctor", cmd_doctor,
                        "load enabled plugins and report load errors, missing "
                        "dependencies and conflicts (exit 1 if any)")
    q.add_argument("--log", action="store_true",
                   help="always show the tail of the plugins log")
