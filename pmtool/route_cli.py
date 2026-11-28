"""``pm route SLUG`` and ``pm route rule add|list|update|remove|move``:
explain which model a task's worker runs on, and edit the project's
routing rules (:mod:`pmtool.routing`, docs/routing.md).

``pm route`` takes a task slug, or ``rule`` and an action::

    pm route fix-login [--host codex] [--json]
    pm route rule list
    pm route rule add --label security --priority P0 --model sonnet [--at N]
    pm route rule update 2 [--label ...] [--no-labels] [--model M] ...
    pm route rule remove 2
    pm route rule move 2 --up | --down | --to 1

Editing rules is for the user or the PM (``pmtool.pm_gate``: workers,
squad leads and the request assistant are refused).
"""

import argparse

from pmtool import cli, plugin_trust, routing

RULE_ACTIONS = ("list", "add", "update", "remove", "move")
WRITES = ("add", "update", "remove", "move")
FLAGS = {"labels": "label", "priorities": "priority", "sizes": "size",
         "squads": "squad"}


class _Rest(argparse.Action):
    """``rest`` (the words after ``rule``); also sets ``rule_write`` for
    the PM-only gate (pmtool.pm_gate.PM_ONLY), before the command runs."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace.rule_write = bool(
            getattr(namespace, "target", None) == "rule" and values
            and values[0] in WRITES)


# ---------------------------------------------------------------- text

def fmt_rule(r, ctx_models=None):
    line = "%2d. %s" % (r["rule"], r["text"])
    if ctx_models is not None:
        m = ctx_models.get(r["model"])
        if m is None:
            line += "  (skipped: model %s was removed)" % r["model"]
        elif not m["enabled"]:
            line += "  (skipped: model %s is turned off)" % r["model"]
    return line


def _step_line(c):
    if c["step"] == "task":
        head = "task model"
        model = c["model"] or "-"
    elif c["step"] == "rule":
        head = "rule %d" % c["rule"]
        model = c["model"]
    else:
        head = {"squad": "squad default", "project": "project default"}[
            c["step"]]
        model = c["model"]
    mark = {"match": "MATCH", "no match": "no", "skipped": "SKIPPED"}[
        c["outcome"]]
    return "  %-15s %-8s %-12s %s" % (head, mark, model, c["why"])


def fmt_route(r, rules, host):
    lines = ["%s: model %s (%s)" % (r["slug"], r["model"], r["why"])]
    shown = [c for c in r["checks"]]
    lines += [_step_line(c) for c in shown]
    tried = {c["rule"] for c in shown if c["step"] == "rule"}
    rest = [x for x in rules if x["rule"] not in tried]
    if rest:
        lines.append("  (rule%s %s not checked: an earlier step decided)"
                     % ("" if len(rest) == 1 else "s",
                        ", ".join(str(x["rule"]) for x in rest)))
    for w in r["warnings"]:
        lines.append("warning: " + w)
    lines.append("launch:")
    lines.append("  pm worker launch: " + r["worker"]["text"])
    hosts = [host] if host else list(routing.HOSTS)
    for h in hosts:
        c = r["hosts"][h]
        lines.append("  %s%s: %s" % (h, " (this host)" if h == host else "",
                                     c["text"]))
    if r["size"]:
        lines.append("size: %s" % r["size"])
    else:
        s = r["suggested_size"]
        lines.append("size: not set (suggested %s from %s; a suggestion "
                     "only, set it with pm task update %s --size %s)"
                     % (s["size"], s["why"], r["slug"], s["size"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- commands

def _conditions(args, update=False):
    out = {}
    for k, flag in FLAGS.items():
        vals = getattr(args, flag)
        if getattr(args, "no_" + k, False):
            out[k] = []
        elif vals:
            out[k] = vals
        elif not update:
            out[k] = []
    return out


def _only(args, allowed, what):
    used = [f for f in ("label", "priority", "size", "squad", "model", "at",
                        "up", "down", "to", "host")
            if getattr(args, f) not in (None, [], False)]
    used += ["no-" + k for k in FLAGS if getattr(args, "no_" + k)]
    bad = [u for u in used if u not in allowed]
    if bad:
        raise ValueError("%s doesn't take --%s" % (what, ", --".join(bad)))


def _number(rest, action):
    if len(rest) != 2:
        raise ValueError("pm route rule %s needs a rule number, e.g. pm "
                         "route rule %s 2 (see pm route rule list)"
                         % (action, action))
    return rest[1]


def cmd_route(ctx, args):
    ctx.require_project()
    if args.target == "rule":
        return _cmd_rule(ctx, args)
    if args.rest:
        raise ValueError("pm route takes one task slug, or `rule` and an "
                         "action (%s)" % ", ".join(RULE_ACTIONS))
    _only(args, ("host",), "pm route SLUG")
    t = cli._get_task(ctx, args.target)
    host = args.host or plugin_trust.host_kind()
    r = routing.route_task(ctx.conn, ctx.project, t, host=host)
    rules = routing.list_rules(ctx.conn, ctx.project)
    return r, fmt_route(r, rules, host)


def _cmd_rule(ctx, args):
    rest = args.rest or ["list"]
    action = rest[0]
    if action not in RULE_ACTIONS:
        raise ValueError("unknown action %r; pm route rule takes %s"
                         % (action, ", ".join(RULE_ACTIONS)))
    conn, project = ctx.conn, ctx.project
    if action == "list":
        _only(args, (), "pm route rule list")
        if len(rest) > 1:
            raise ValueError("pm route rule list takes no rule number")
        ctx_r = routing.load(conn, project)
        rules = ctx_r["rules"]
        text = "\n".join(fmt_rule(r, ctx_r["models"]) for r in rules) \
            or "no routing rules"
        text += "\n    then: squad default, else project default %s" \
            % ctx_r["worker_model"]
        return {"project": project, "rules": rules,
                "default": ctx_r["worker_model"]}, text
    if action == "add":
        _only(args, ("label", "priority", "size", "squad", "model", "at")
              + tuple("no-" + k for k in FLAGS), "pm route rule add")
        if len(rest) > 1:
            raise ValueError("pm route rule add takes no rule number (use "
                             "--at N for its place)")
        r = routing.add_rule(conn, project, args.model, position=args.at,
                             **_conditions(args))
        return r, "added rule %s" % fmt_rule(r).strip()
    n = _number(rest, action)
    if action == "update":
        _only(args, ("label", "priority", "size", "squad", "model")
              + tuple("no-" + k for k in FLAGS), "pm route rule update")
        fields = _conditions(args, update=True)
        if args.model is not None:
            fields["model"] = args.model
        if not fields:
            raise ValueError("nothing to update: pass --label, --priority, "
                             "--size, --squad (or --no-labels ...) or "
                             "--model")
        r = routing.update_rule(conn, project, n, **fields)
        return r, "rule %s" % fmt_rule(r).strip()
    if action == "remove":
        _only(args, (), "pm route rule remove")
        r = routing.remove_rule(conn, project, n)
        return dict(r, removed=True), "removed rule %d (%s)" % (r["rule"],
                                                                r["text"])
    _only(args, ("up", "down", "to"), "pm route rule move")
    picked = [x for x in (args.up, args.down, args.to is not None) if x]
    if len(picked) != 1:
        raise ValueError("pm route rule move needs one of --up, --down or "
                         "--to N")
    r = routing.move_rule(conn, project, n, to=args.to,
                          by=-1 if args.up else 1 if args.down else None)
    return r, "rule %s" % fmt_rule(r).strip()


def register(subparsers):
    p = cli.add_command(subparsers, "route", cmd_route,
                        "which model a task runs on and why; edit the "
                        "routing rules (pm route rule ...)")
    p.set_defaults(rule_write=False)
    p.add_argument("target", metavar="SLUG|rule",
                   help="a task slug, or `rule` to list or edit the rules")
    p.add_argument("rest", nargs="*", action=_Rest, metavar="ACTION [N]",
                   help="after `rule`: list, add, update N, remove N or "
                        "move N")
    p.add_argument("--host", choices=routing.HOSTS,
                   help="explain the sub-agent choice for this host "
                        "(default: the one running pm, else all three)")
    for k, flag in FLAGS.items():
        p.add_argument("--" + flag, action="append", default=[],
                       metavar="VALUE", help="rule condition: %s is any of "
                       "these (repeatable, or a,b)" % flag)
        p.add_argument("--no-" + k, dest="no_" + k, action="store_true",
                       help="(update) drop the %s condition" % flag)
    p.add_argument("--model", metavar="NAME", help="the rule's model")
    p.add_argument("--at", type=int, metavar="N",
                   help="(add) put the rule at number N (default: last)")
    p.add_argument("--up", action="store_true", help="(move) one up")
    p.add_argument("--down", action="store_true", help="(move) one down")
    p.add_argument("--to", type=int, metavar="N", help="(move) to number N")
