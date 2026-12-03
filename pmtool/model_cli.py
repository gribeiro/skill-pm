"""``pm model``: the registry of worker models and their API keys.

See :mod:`pmtool.model_registry`. ``set-key`` reads the key from stdin when
it is piped, else from a hidden prompt; there is deliberately no flag or
argument for it. No command prints a key: only ``has_key`` and the last 4
characters.
"""

import argparse
import getpass
import json
import sys

from pmtool import cli, model_registry, models

PROVIDERS = models.PROVIDERS


def _hint(m):
    if not m.get("has_key"):
        return "no key"
    return "key ...%s" % m["key_hint"] if m.get("key_hint") else "key set"


def fmt_model(m):
    lines = ["model: %s%s" % (m["name"], "" if m["enabled"]
                              else "  (disabled)")]
    for k in ("provider", "model_id", "base_url", "api_key_env", "runner"):
        if m.get(k):
            lines.append("  %s: %s" % (k, m[k]))
    if m.get("options"):
        lines.append("  options: %s" % json.dumps(m["options"],
                                                  sort_keys=True))
    lines.extend("  " + x for x in sandbox_lines(m))
    lines.extend("  " + x for x in discovered_lines(m))
    lines.append("  sub-agent in: %s" % hosts_text(m))
    lines.append("  stored key: %s" % _hint(m))
    users = m.get("users") or {}
    used = (["project %s" % p for p in users.get("projects", [])]
            + ["squad %s" % s for s in users.get("squads", [])])
    if used:
        lines.append("  used by: %s" % ", ".join(used))
    return "\n".join(lines)


def runs_on_codex(m):
    """Does ``pm worker launch`` start model ``m`` with the ``codex``
    template (runner ``codex``, or empty for an OpenAI provider, and no
    ``options.command``)? Mirrors ``worker_runtime.runner_kind`` without
    importing it (pm status reaches this module)."""
    runner = m.get("runner") or {"openai": "codex", "openai-compatible":
                                 "codex"}.get(m.get("provider"))
    return runner == "codex" and \
        (m.get("options") or {}).get("command") is None


def discovered_lines(m):
    """A model Codex's catalog gave (``pm model discover codex``):
    "unverified: from Codex's catalog, no run yet" until a run on it exits
    0 (pmtool/codex_models.py); none for other models."""
    from pmtool import codex_models
    text = codex_models.verified_text(m)
    if text is None:
        return []
    d = codex_models.discovered(m)
    when = d.get("verified_at") if text == codex_models.VERIFIED else None
    return [text + (" (%s)" % when if isinstance(when, str) else "")]


def sandbox_lines(m):
    """The sandbox lines of a ``codex`` model (pmtool/codex_sandbox.py);
    none for other models."""
    from pmtool import codex_sandbox
    if not runs_on_codex(m):
        return []
    try:
        value = codex_sandbox.setting(m)
    except ValueError as e:
        return ["sandbox: %s; pm worker launch refuses it" % e]
    return codex_sandbox.lines(value)


def _parse_options(pairs):
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError("--option takes KEY=VALUE, got %r" % pair)
        k, v = pair.split("=", 1)
        k = k.strip()
        if not k:
            raise ValueError("--option needs a key before '='")
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def _fields(args, current=None):
    fields = {}
    for k in ("model_id", "base_url", "api_key_env", "runner"):
        v = getattr(args, k, None)
        if v is not None:
            fields[k] = v
    if getattr(args, "provider", None) is not None:
        fields["provider"] = args.provider
    opts = _parse_options(getattr(args, "option", None))
    unset = getattr(args, "unset_option", None) or []
    alias = _parse_host_alias(getattr(args, "host_alias", None))
    if opts or unset or alias:
        merged = dict((current or {}).get("options") or {})
        merged.update(opts)
        for k in unset:
            merged.pop(k, None)
        if alias:
            names = dict(merged.get("host_alias") or {}) \
                if isinstance(merged.get("host_alias"), dict) else {}
            names.update(alias)
            merged["host_alias"] = names  # an empty name drops the host
        fields["options"] = merged
    return fields


def _parse_host_alias(pairs):
    """``--host-alias HOST=NAME`` pairs as ``{host: name}`` (``HOST=``:
    "" to drop it); the names are checked by model_registry."""
    out = {}
    for pair in pairs or []:
        host, sep, name = pair.partition("=")
        host = host.strip()
        if not sep or host not in model_registry.HOST_NAMES:
            raise ValueError("--host-alias takes HOST=NAME with HOST one of "
                             "%s (HOST= removes it), got %r"
                             % (", ".join(model_registry.HOST_NAMES), pair))
        out[host] = name.strip()
    return out


def hosts_text(m):
    """"Claude Code as opus, Codex as gpt-5-codex": the hosts whose
    sub-agent tool runs model ``m`` (docs/routing.md), or "no host"."""
    from pmtool import routing
    names = [(model_registry.HOST_NAMES[h], routing.host_alias(m, h))
             for h in routing.HOSTS]
    return ", ".join("%s as %s" % (h, n) for h, n in names
                     if n is not None) or "no host"


def cmd_model_list(ctx, args):
    enabled = True if args.enabled else (False if args.disabled else None)
    rows = model_registry.list_all(ctx.conn, enabled)
    lines = []
    for m in rows:
        users = m["users"]
        n = len(users["projects"]) + len(users["squads"])
        lines.append("%-16s %-17s %-28s %-8s %-12s%s" % (
            m["name"], m["provider"], m["model_id"] or "-",
            "enabled" if m["enabled"] else "disabled", _hint(m),
            "  used by %d" % n if n else "") + "".join(
                "  " + x for x in discovered_lines(m)
                if not x.startswith("verified")))
    backend = model_registry.store(ctx.conn).backend_name
    return ({"models": rows, "key_backend": backend},
            "\n".join(lines) or "no models")


def cmd_model_show(ctx, args):
    m = model_registry.view(ctx.conn, model_registry.get(ctx.conn, args.name))
    text = fmt_model(m)
    if runs_on_codex(m):
        from pmtool import codex_sandbox
        try:
            m["sandbox"] = codex_sandbox.setting(m)
        except ValueError:
            m["sandbox"] = None
    return m, text


def cmd_model_add(ctx, args):
    f = _fields(args)
    m = model_registry.add(ctx.conn, args.name, preset=args.preset,
                           enabled=not args.disabled, **f)
    return m, "added\n" + fmt_model(m)


def cmd_model_update(ctx, args):
    current = model_registry.get(ctx.conn, args.name)
    f = _fields(args, current)
    if not f:
        raise ValueError("nothing to change (see pm model update --help)")
    m = model_registry.update(ctx.conn, args.name, **f)
    return m, fmt_model(m)


def cmd_model_remove(ctx, args):
    m = model_registry.remove(ctx.conn, args.name)
    return m, "removed model %s%s" % (
        args.name, " and its stored key" if m["key_deleted"] else "")


def cmd_model_enable(ctx, args):
    m = model_registry.set_enabled(ctx.conn, args.name, True)
    return m, "enabled model %s" % args.name


def cmd_model_disable(ctx, args):
    m = model_registry.set_enabled(ctx.conn, args.name, False)
    return m, "disabled model %s" % args.name


def _read_key(name):
    if sys.stdin is not None and not sys.stdin.isatty():
        return sys.stdin.read()
    return getpass.getpass("API key for %s (input hidden): " % name)


def cmd_model_set_key(ctx, args):
    extra = [a for a in args.extra or [] if a != "--json"]
    if len(extra) != len(args.extra or []):
        ctx.json = True
    if extra:
        # Caught here rather than by argparse, which would echo them.
        raise ValueError("pm model set-key takes no key argument (nothing "
                         "was stored): pipe the key on stdin or type it at "
                         "the hidden prompt")
    model_registry.get(ctx.conn, args.name)
    key = _read_key(args.name)
    m = model_registry.set_key(ctx.conn, args.name, key)
    key = None
    return m, "stored the key for %s (%s) in the %s store" % (
        args.name, _hint(m), m["backend"])


def cmd_model_clear_key(ctx, args):
    m = model_registry.clear_key(ctx.conn, args.name)
    return m, ("deleted the stored key for %s" if m["key_deleted"]
               else "no stored key for %s") % args.name


def cmd_model_test(ctx, args):
    m = model_registry.get(ctx.conn, args.name)
    if m.get("runner") == "codex" and runs_on_codex(m):
        # Runner codex as set (the codex preset); an OpenAI model with no
        # runner keeps the provider check below.
        return _test_codex(ctx, m)
    r = model_registry.test_model(ctx.conn, args.name)
    if not r["ok"]:
        ctx.exit_code = 1
    parts = ["%s: %s" % (r["model"], "ok" if r["ok"] else "FAILED")]
    if r.get("url"):
        parts.append("GET %s" % r["url"])
    if r.get("status") is not None:
        parts.append("HTTP %d" % r["status"])
    if r.get("key_source"):
        parts.append("key from %s" % r["key_source"])
    lines = ["  ".join(parts)]
    if r.get("error"):
        lines.append("  error: %s" % r["error"])
    if r.get("model_listed") is not None:
        lines.append("  model id %s %s the provider's list" % (
            models.get_model(ctx.conn, args.name)["model_id"],
            "is in" if r["model_listed"] else "is NOT in"))
    if r.get("note"):
        lines.append("  %s" % r["note"])
    return r, "\n".join(lines)


def _test_codex(ctx, m):
    """``pm model test`` for a model on the ``codex`` runner: the codex
    program and its login, no session and no network
    (pmtool/codex_preflight.py); exit 1 when either is missing."""
    from pmtool import codex_models, codex_preflight
    r = codex_preflight.test_codex(ctx.conn, m)
    if not r["ok"]:
        ctx.exit_code = 1
    lines = codex_preflight.test_lines(r)
    if r["codex"] and m.get("model_id"):
        # Is its model id one Codex lists (codex debug models: no session)?
        found, why = codex_models.in_catalog(m["model_id"])
        r["in_catalog"] = found
        lines.append("  catalog: model id %s %s" % (
            m["model_id"], codex_models.IN if found else codex_models.NOT_IN)
            if found is not None else "  catalog: %s (%s)" % (
                codex_models.NO_LIST, why))
    return r, "\n".join(lines)


def _field_args(p, add):
    p.add_argument("--provider", choices=PROVIDERS,
                   help="required unless --preset gives it" if add else None)
    p.add_argument("--model-id", dest="model_id", metavar="ID",
                   help="the provider's model id")
    p.add_argument("--base-url", dest="base_url", metavar="URL",
                   help="http(s) API base, e.g. https://api.openai.com/v1")
    p.add_argument("--api-key-env", dest="api_key_env", metavar="VAR",
                   help="env var holding the key (wins over a stored key "
                        "when set)")
    p.add_argument("--runner", metavar="KIND",
                   help="how workers run it: agent (the host's own "
                        "sub-agent tool), claude, codex or command (pm "
                        "worker launch; empty = by provider)")
    p.add_argument("--option", action="append", metavar="KEY=VALUE",
                   help="extra setting (VALUE is JSON, else a string); "
                        "repeatable; never put a key here")
    p.add_argument("--host-alias", dest="host_alias", action="append",
                   metavar="HOST=NAME",
                   help="the model's name in that host's own sub-agent tool "
                        "(HOST: claude-code, codex, antigravity; HOST= "
                        "removes it); repeatable. In Claude Code a model "
                        "with the agent runner needs none")


def register(subparsers):
    p = cli.add_command(subparsers, "model", None,
                        "worker models and their API keys")
    sub = p.add_subparsers(dest="model_cmd", metavar="COMMAND",
                           required=True)

    ls = cli.add_command(sub, "list", cmd_model_list, "list models")
    g = ls.add_mutually_exclusive_group()
    g.add_argument("--enabled", action="store_true")
    g.add_argument("--disabled", action="store_true")

    s = cli.add_command(sub, "show", cmd_model_show, "show one model")
    s.add_argument("name")

    a = cli.add_command(sub, "add", cmd_model_add, "register a model")
    a.add_argument("name")
    _field_args(a, True)
    a.add_argument("--preset", choices=sorted(model_registry.PRESETS),
                   help="fill provider, base URL and defaults")
    a.add_argument("--disabled", action="store_true",
                   help="add it disabled")

    u = cli.add_command(sub, "update", cmd_model_update, "change a model")
    u.add_argument("name")
    _field_args(u, False)
    u.add_argument("--unset-option", dest="unset_option", action="append",
                   metavar="KEY", help="remove an option; repeatable")

    for name, func, text in (
            ("remove", cmd_model_remove,
             "delete a model and its stored key (refused while in use)"),
            ("enable", cmd_model_enable, "enable a model"),
            ("disable", cmd_model_disable,
             "disable a model (refused while in use)"),
            ("set-key", cmd_model_set_key,
             "store an API key, read from stdin or a hidden prompt"),
            ("clear-key", cmd_model_clear_key,
             "delete the stored API key"),
            ("test", cmd_model_test,
             "check the model works (provider's list-models endpoint)")):
        c = cli.add_command(sub, name, func, text)
        c.add_argument("name")
        if name == "set-key":
            c.add_argument("extra", nargs=argparse.REMAINDER,
                           help=argparse.SUPPRESS)

