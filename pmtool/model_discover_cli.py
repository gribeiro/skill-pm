"""``pm model discover codex [--register] [--all] [--json]``: the models
the installed Codex CLI lists, against the registry, and (``--register``,
PM-only in pmtool/pm_gate.py) the new ones registered on the ``codex``
runner, unverified until a run on one exits 0. See
:mod:`pmtool.codex_models` and docs/spikes/mixed-model-routing.md,
section 2.1.
"""

from pmtool import cli, codex_models as cm

REGISTERED_HOW = "(runner codex, sandbox none, unverified)"


def _header(exe, ver, cat, count):
    who = "Codex %s (%s)" % (ver or "(version unknown)", exe)
    if cat["source"] == "refreshed":
        return "%s, catalog refreshed for your login: %d model%s" % (
            who, count, "" if count == 1 else "s")
    return ("%s, from the catalog shipped with codex %s: it may list models "
            "your account can't use (%s): %d model%s" % (
                who, ver or "(version unknown)", cat["why"], count,
                "" if count == 1 else "s"))


def _state_text(row):
    if row["state"] == "new":
        return "new"
    if row["state"] == "registered":
        text = "registered as %s" % ", ".join(row.get("names") or
                                             [row["name"]])
        return text + (" (%s)" % row["verified"] if row.get("verified")
                       else "")
    if row["state"] == "taken":
        return "exists, not changed: the name %s is another model's" % \
            row["name"]
    return "can't register: %s" % row.get("why")


def _table(listed, missing):
    cells = [(r["slug"], r.get("display_name") or "-", _state_text(r))
             for r in listed]
    cells += [(m["name"], "(yours)", "model id %s: %s" % (m["model_id"],
                                                         cm.NOT_IN))
              for m in missing]
    if not cells:
        return []
    w1 = max(len(c[0]) for c in cells) + 2
    w2 = max(len(c[1]) for c in cells) + 2
    return [("  %-*s%-*s%s" % (w1, a, w2, b, c)).rstrip()
            for a, b, c in cells]


def _out(row):
    keys = ("slug", "display_name", "priority", "visibility", "state",
            "name")
    out = {k: row.get(k) for k in keys}
    if row.get("why") and row["state"] in ("taken", "invalid"):
        out["why"] = row["why"]
    return out


def cmd_discover(ctx, args):
    exe = cm.program()  # the agent guard may refuse it (its sentence)
    data = {"codex": str(exe) if exe else None, "version": None,
            "source": None, "models": [], "registered": [], "missing": []}
    if exe is None:
        from pmtool import worker_runtime
        data["error"] = "the codex program is not on PATH (%s)" % \
            worker_runtime.codex_bin()
        ctx.exit_code = 1
        return data, "%s: %s; nothing registered" % (cm.NO_LIST,
                                                     data["error"])
    ver = cm.version(exe)
    data["version"] = ver
    cat = cm.catalog(exe)
    if cat["models"] is None:
        data.update(error=cm.NO_LIST, why=cat["why"])
        ctx.exit_code = 1
        return data, "Codex %s (%s): %s (%s); nothing registered" % (
            ver or "(version unknown)", exe, cm.NO_LIST, cat["why"])
    from pmtool import models
    listed, missing = cm.compare(models.list_models(ctx.conn), cat["models"],
                                 args.all)
    added = []
    if args.register:
        added = cm.register(ctx.conn, listed, cat["from"], ver)
    data.update(source=cat["source"], models=[_out(r) for r in listed],
                registered=added, missing=missing)
    if cat["source"] == "bundled":
        data["why"] = cat["why"]
    lines = [_header(exe, ver, cat, len(listed))] + _table(listed, missing)
    if args.register:
        lines.append("registered %s %s" % (", ".join(added), REGISTERED_HOW)
                     if added else "nothing new to register")
    elif any(r["state"] == "new" for r in listed):
        lines.append(cm.HINT)
    return data, "\n".join(lines)


def register(subparsers):
    msub = cli.subcommands(subparsers, "model")
    p = cli.add_command(msub, "discover", cmd_discover,
                        "list the models the installed Codex CLI offers "
                        "(codex debug models: runs no model) and register "
                        "the new ones")
    p.add_argument("source", choices=["codex"],
                   help="whose catalog: codex")
    p.add_argument("--register", action="store_true",
                   help="add each new one on the codex runner, unverified "
                        "until a run on it exits 0 (the PM or the user)")
    p.add_argument("--all", action="store_true",
                   help="also list the models Codex hides")
