"""Model routing: which registered model a task's worker runs on, and why
(docs/routing.md). Standard library only.

The decision, first answer wins:

1. the task's own ``model`` (``pm task update --model``, the board's task
   sheet): it overrides everything;
2. the project's routing rules (table ``route_rules``, migration v15), in
   order: a rule holds when every condition it has holds (labels: the task
   has any of them; priorities, sizes, squads: the task's value is one of
   them); the first rule that holds names the model;
3. the squad's ``worker_model`` for a task in a squad (what a squad lead
   used before routing existed);
4. the project's ``worker_model``.

A step whose model is no longer usable (removed from the registry, or
turned off) is skipped with a warning, never an error: the next step
decides. Rules and task models are checked when they are written.

Task size is an explicit S, M or L the PM or the user sets (``tasks.size``,
NULL when not set). :func:`suggest_size` estimates one from the detail's
length, the sub-task count and the files the detail names; the estimate is
only shown as a labelled suggestion and never changes which model runs.

Host sub-agents (:func:`host_choice`): a registered model maps to a host's
own model choice through ``options.host_alias`` (``{"claude-code": "opus",
"codex": "gpt-5-codex", "antigravity": "pro"}``); by convention a model
with the ``agent`` runner is Claude Code's Agent tool model named by its
model id. A model with no mapping is "not available in this host": its
text says what :func:`launch_plan` says (``pm worker launch``, or that the
task stays ready); what a sub-agent would run on instead is only
reported.

How a task starts (:func:`launch_plan`, ``pm route --sprint``): as the
host's own sub-agent when the host can run its routed model, else through
``pm worker launch`` on the model's runner (``--runner claude`` for an
Anthropic ``agent`` model outside Claude Code), else not at all, with the
reason; only a fallback the user set on the model (``options.fallback``)
changes that.

Everything that routes many tasks reads the rules, the models, the
project and its squads once (:func:`load`), so a list read takes a fixed
number of statements whatever the number of tasks.

Events (project-level, no task): ``route_rule`` ``{action: add | update |
remove | move, rule: N, model, conditions, from?}``.
"""

import json
import os
import re

from pmtool import db, models  # text_mask: where it is used
from pmtool.storage import load_json

SIZES = ("S", "M", "L")
CONDITIONS = ("labels", "priorities", "sizes", "squads")
# How a condition reads in one rule ("label security or auth").
WORD = {"labels": "label", "priorities": "priority", "sizes": "size",
        "squads": "squad"}
MAX_RULES = 50
MAX_VALUES = 16
EVENT = "route_rule"
BY = ("task", "rule", "squad", "project")
HOSTS = ("claude-code", "codex", "antigravity")
# What each host's sub-agent tool calls its model parameter.
HOST_TOOL = {"claude-code": "Agent tool model",
             "codex": "subagent model",
             "antigravity": "invoke_subagent Model"}
# A host's own default when nothing maps: Claude Code's Agent tool without
# a model (the session's), Codex and Antigravity's "inherit".
HOST_DEFAULT = {"claude-code": None, "codex": "inherit",
                "antigravity": "inherit"}
_ALIAS_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


# ---------------------------------------------------------------- values

def clean_size(value):
    """``value`` as S, M or L, or None for ``None``/``""``/``-``;
    ValueError otherwise."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("size must be S, M or L")
    v = value.strip().upper()
    if v in ("", "-"):
        return None
    if v not in SIZES:
        raise ValueError("invalid size %r; expected S, M or L (or \"\" to "
                         "clear it)" % (value,))
    return v


def model_error(conn, name):
    """None if ``name`` is a registered, enabled model, else why not."""
    m = models.get_model(conn, name)
    if m is not None and m["enabled"]:
        return None
    names = [x["name"] for x in models.list_models(conn, enabled=True)]
    why = "is turned off" if m is not None else "is not a registered model"
    return ("model %r %s; enabled models: %s (see pm model list)"
            % (name, why, ", ".join(names) or "none"))


def check_task_model(conn, value):
    """A task's ``model``: None for ``None``/``""``/``-`` (route by the
    rules), else a registered, enabled model name; ValueError otherwise."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("model must be a model name")
    v = value.strip()
    if v in ("", "-"):
        return None
    models.check_name(v)
    err = model_error(conn, v)
    if err:
        raise ValueError(err)
    return v


def _clean_values(conn, project, kind, values):
    from pmtool import text_mask
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)) or not all(
            isinstance(v, str) for v in values):
        raise ValueError("%s must be a list of names" % kind)
    out = []
    for raw in values:
        for v in raw.split(","):
            v = v.strip()
            if not v:
                continue
            if kind == "labels":
                v = db.clean_label(v)
            elif kind == "priorities":
                v = v.upper()
                db._check_enum("priority", v)
            elif kind == "sizes":
                v = clean_size(v)
            else:
                v = text_mask.check_identifier("squad name", v)
                if conn.execute("SELECT 1 FROM squads WHERE project = ? AND"
                                " name = ?", (project, v)).fetchone() is None:
                    raise ValueError("no squad %r in project %r"
                                     % (v, project))
            if v not in out:
                out.append(v)
    if len(out) > MAX_VALUES:
        raise ValueError("at most %d values per condition" % MAX_VALUES)
    return out


def describe(rule):
    """``label security or auth, priority P0 -> sonnet``."""
    return "%s -> %s" % (conditions_text(rule), rule["model"])


def conditions_text(rule):
    parts = []
    for k in CONDITIONS:
        vs = rule.get(k) or []
        if vs:
            parts.append("%s %s" % (WORD[k], " or ".join(vs)))
    return ", ".join(parts) or "every task"


# ---------------------------------------------------------------- rules

def _rule(row):
    d = dict(row)
    for k in CONDITIONS:
        d[k] = list(load_json(d[k], []) or [])
    d["rule"] = d.pop("position")
    d["text"] = describe(d)
    return d


def list_rules(conn, project):
    """The project's rules in order: ``[{id, rule, labels, priorities,
    sizes, squads, model, text, created, updated}]`` (``rule`` is its
    number, from 1). One statement."""
    return [_rule(r) for r in conn.execute(
        "SELECT * FROM route_rules WHERE project = ? ORDER BY position, id",
        (project,)).fetchall()]


def _check_rule(conn, project, fields):
    out = {}
    for k in CONDITIONS:
        if k in fields:
            out[k] = _clean_values(conn, project, k, fields[k])
    if "model" in fields:
        m = fields["model"]
        if not isinstance(m, str) or not m.strip():
            raise ValueError("a rule needs a model (--model NAME)")
        m = m.strip()
        models.check_name(m)
        err = model_error(conn, m)
        if err:
            raise ValueError(err)
        out["model"] = m
    return out


def _need_project(conn, project):
    if db.get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))


def _pick(rules, number):
    try:
        n = int(number)
    except (TypeError, ValueError):
        raise ValueError("a rule number, e.g. 2 (see pm route rule list)")
    for r in rules:
        if r["rule"] == n:
            return r
    raise KeyError("no rule %s in this project (it has %d; see pm route "
                   "rule list)" % (number, len(rules)))


def _renumber(conn, project, ids):
    ts = db.now()
    for i, rid in enumerate(ids, start=1):
        conn.execute("UPDATE route_rules SET position = ?, updated = ?"
                     " WHERE id = ? AND position <> ?", (i, ts, rid, i))


def _log_rule(conn, project, action, rule, extra=None):
    data = {"action": action, "rule": rule["rule"], "model": rule["model"],
            "conditions": {k: rule[k] for k in CONDITIONS if rule[k]}}
    data.update(extra or {})
    db._log(conn, project, EVENT, None, data)


def add_rule(conn, project, model, labels=(), priorities=(), sizes=(),
             squads=(), position=None):
    """Add a rule (at the end, or at ``position``); returns it.
    ValueError: no condition, a bad value, a model that is not registered
    and enabled, or too many rules."""
    _need_project(conn, project)
    f = _check_rule(conn, project, {"model": model, "labels": labels,
                                    "priorities": priorities,
                                    "sizes": sizes, "squads": squads})
    if not any(f[k] for k in CONDITIONS):
        raise ValueError("a rule needs at least one condition (--label, "
                         "--priority, --size or --squad); for every task, "
                         "set the project's worker model instead")
    with db.write_tx(conn):
        rules = list_rules(conn, project)
        if len(rules) >= MAX_RULES:
            raise ValueError("at most %d rules per project" % MAX_RULES)
        ts = db.now()
        cur = conn.execute(
            "INSERT INTO route_rules (project, position, labels, priorities,"
            " sizes, squads, model, created, updated) VALUES"
            " (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project, len(rules) + 1, json.dumps(f["labels"]),
             json.dumps(f["priorities"]), json.dumps(f["sizes"]),
             json.dumps(f["squads"]), f["model"], ts, ts))
        ids = [r["id"] for r in rules]
        at = len(ids) + 1
        if position is not None:
            at = max(1, min(int(position), len(ids) + 1))
        ids.insert(at - 1, cur.lastrowid)
        _renumber(conn, project, ids)
        rule = _pick(list_rules(conn, project), at)
        _log_rule(conn, project, "add", rule)
    return rule


def update_rule(conn, project, number, **fields):
    """Change rule ``number``'s conditions or model (a condition given as
    ``[]`` is dropped); returns it. No change: no event."""
    unknown = set(fields) - set(CONDITIONS) - {"model"}
    if unknown:
        raise ValueError("unknown rule field(s): %s"
                         % ", ".join(sorted(unknown)))
    with db.write_tx(conn):
        rule = _pick(list_rules(conn, project), number)
        f = _check_rule(conn, project, fields)
        new = dict(rule, **f)
        if not any(new[k] for k in CONDITIONS):
            raise ValueError("a rule needs at least one condition; remove "
                             "the rule instead (pm route rule remove %d)"
                             % rule["rule"])
        changed = [k for k in f if f[k] != rule[k]]
        if not changed:
            return rule
        conn.execute(
            "UPDATE route_rules SET %s, updated = ? WHERE id = ?"
            % ", ".join("%s = ?" % k for k in changed),
            [json.dumps(f[k]) if k in CONDITIONS else f[k] for k in changed]
            + [db.now(), rule["id"]])
        rule = _pick(list_rules(conn, project), rule["rule"])
        _log_rule(conn, project, "update", rule, {"changed": changed})
    return rule


def remove_rule(conn, project, number):
    """Remove rule ``number`` (the ones after it move up); returns it."""
    with db.write_tx(conn):
        rules = list_rules(conn, project)
        rule = _pick(rules, number)
        conn.execute("DELETE FROM route_rules WHERE id = ?", (rule["id"],))
        _renumber(conn, project, [r["id"] for r in rules
                                  if r["id"] != rule["id"]])
        _log_rule(conn, project, "remove", rule)
    return rule


def move_rule(conn, project, number, to=None, by=None):
    """Move rule ``number`` to position ``to`` (clamped), or ``by`` places
    (-1: up, 1: down); returns it at its new number."""
    with db.write_tx(conn):
        rules = list_rules(conn, project)
        rule = _pick(rules, number)
        if to is None:
            if by is None:
                raise ValueError("say where: --up, --down or --to N")
            to = rule["rule"] + int(by)
        to = max(1, min(int(to), len(rules)))
        if to == rule["rule"]:
            return rule
        ids = [r["id"] for r in rules if r["id"] != rule["id"]]
        ids.insert(to - 1, rule["id"])
        _renumber(conn, project, ids)
        moved = _pick(list_rules(conn, project), to)
        _log_rule(conn, project, "move", moved, {"from": rule["rule"]})
    return moved


# ---------------------------------------------------------------- deciding

def load(conn, project):
    """What :func:`decide` needs for ``project``, read once (four
    statements): its rules, every model, its worker_model and its squads'."""
    proj = db.get_project(conn, project) or {}
    return {"project": project,
            "rules": list_rules(conn, project),
            "models": {m["name"]: m for m in models.list_models(conn)},
            "worker_model": proj.get("worker_model") or "opus",
            "squads": {r[0]: r[1] for r in conn.execute(
                "SELECT name, worker_model FROM squads WHERE project = ?",
                (project,)).fetchall()}}


def _unusable(ctx, name):
    m = ctx["models"].get(name)
    if m is None:
        return "was removed from the model registry"
    if not m["enabled"]:
        return "is turned off"
    return None


def _cond(task, kind, values):
    """``(holds, why)`` for one condition of a rule."""
    if kind == "labels":
        have = list(task.get("labels") or [])
        hit = [v for v in values if v in have]
        if hit:
            return True, "has label %s" % hit[0]
        return False, "no label %s (it has %s)" % (
            " or ".join(values), ", ".join(have) or "no labels")
    key = {"priorities": "priority", "sizes": "size", "squads": "squad"}[kind]
    v = task.get(key)
    if v in values:
        return True, "%s is %s" % (key, v)
    if v is None and kind == "sizes":
        return False, "size not set (rule needs %s)" % " or ".join(values)
    if v is None and kind == "squads":
        return False, "in no squad (rule needs %s)" % " or ".join(values)
    return False, "%s is %s, not %s" % (key, v, " or ".join(values))


def check_rule(task, rule):
    """``(holds, why)``: every condition of ``rule`` against ``task``."""
    whys = []
    for k in CONDITIONS:
        if rule.get(k):
            ok, why = _cond(task, k, rule[k])
            if not ok:
                return False, why
            whys.append(why)
    return True, ", ".join(whys)


def decide(ctx, task, explain=False):
    """``{model, by, rule, why, warnings}`` for ``task`` (see the module
    docstring); with ``explain`` also ``checks``: one ``{step, rule?,
    model, outcome, why}`` per step looked at, in order."""
    warnings, checks = [], []

    def out(model, by, why, rule=None):
        d = {"model": model, "by": by, "rule": rule, "why": why,
             "warnings": warnings}
        if explain:
            d["checks"] = checks
        return d

    own = task.get("model")
    if own:
        bad = _unusable(ctx, own)
        if bad is None:
            checks.append({"step": "task", "model": own, "outcome": "match",
                           "why": "set on this task"})
            return out(own, "task", "set on this task")
        warnings.append("the task's model %s %s; routing by the rules"
                        % (own, bad))
        checks.append({"step": "task", "model": own, "outcome": "skipped",
                       "why": "model %s" % bad})
    elif explain:
        checks.append({"step": "task", "model": None, "outcome": "no match",
                       "why": "no model set on this task"})
    for r in ctx["rules"]:
        ok, why = check_rule(task, r)
        if not ok:
            checks.append({"step": "rule", "rule": r["rule"],
                           "model": r["model"], "outcome": "no match",
                           "why": why})
            continue
        bad = _unusable(ctx, r["model"])
        if bad is not None:
            warnings.append("rule %d (%s) skipped: model %s %s"
                            % (r["rule"], conditions_text(r), r["model"],
                               bad))
            checks.append({"step": "rule", "rule": r["rule"],
                           "model": r["model"], "outcome": "skipped",
                           "why": "model %s" % bad})
            continue
        text = "rule %d: %s" % (r["rule"], conditions_text(r))
        checks.append({"step": "rule", "rule": r["rule"],
                       "model": r["model"], "outcome": "match", "why": why})
        return out(r["model"], "rule", text, r["rule"])
    squad = task.get("squad")
    if squad and squad in ctx["squads"]:
        m = ctx["squads"][squad]
        bad = _unusable(ctx, m)
        if bad is None:
            why = "squad %s default" % squad
            checks.append({"step": "squad", "model": m, "outcome": "match",
                           "why": why})
            return out(m, "squad", why)
        warnings.append("squad %s's worker model %s %s" % (squad, m, bad))
    m = ctx["worker_model"]
    bad = _unusable(ctx, m)
    if bad is not None:
        warnings.append("the project's worker model %s %s" % (m, bad))
    checks.append({"step": "project", "model": m, "outcome": "match",
                   "why": "project default"})
    return out(m, "project", "project default")


def default_for(ctx, task):
    """The model the task gets with no task model and no rule (its squad's
    or the project's worker model)."""
    squad = task.get("squad")
    if squad and squad in ctx["squads"] and \
            _unusable(ctx, ctx["squads"][squad]) is None:
        return ctx["squads"][squad]
    return ctx["worker_model"]


def annotate(conn, project, tasks):
    """Add ``routed_model``, ``routed_by`` (task, rule, squad or project)
    and ``routed_rule`` (the rule's number or None) to each of ``tasks``
    (in place; returns them). Four statements whatever their number."""
    if not tasks:
        return tasks
    ctx = load(conn, project)
    for t in tasks:
        d = decide(ctx, t)
        t["routed_model"] = d["model"]
        t["routed_by"] = d["by"]
        t["routed_rule"] = d["rule"]
    return tasks


def route_task(conn, project, task, host=None):
    """The full explanation for one task: :func:`decide` with ``checks``,
    plus ``default``, ``suggested_size``, ``worker`` (what ``pm worker
    launch`` would run) and ``hosts`` (each host's sub-agent choice; see
    :func:`host_choice`); ``host`` is the current host kind or None."""
    ctx = load(conn, project)
    d = decide(ctx, task, explain=True)
    default = default_for(ctx, task)
    out = {"slug": task["slug"], "model": d["model"], "by": d["by"],
           "rule": d["rule"], "why": d["why"], "warnings": d["warnings"],
           "checks": d["checks"], "default": default,
           "task_model": task.get("model"), "size": task.get("size"),
           "suggested_size": None if task.get("size") else
           suggest_size(task), "host": host}
    m = ctx["models"].get(d["model"])
    out["worker"] = worker_path(m, d["model"])
    out["hosts"] = {h: host_choice(ctx, d["model"], default, h)
                    for h in HOSTS}
    # How the task starts from each host (launch_plan; spike 3.4), and
    # from this one.
    for h, c in out["hosts"].items():
        c["launch"] = launch_plan(ctx, d["model"], h, task["slug"])
    out["launch"] = out["hosts"][host]["launch"] if host in HOSTS else None
    return out


# ---------------------------------------------------------------- launching

def runner_of(m):
    """The ``pm worker`` runner kind of model row ``m`` (no checks)."""
    from pmtool import worker_runtime  # imports cli
    return m.get("runner") or worker_runtime.DEFAULT_KIND.get(m["provider"])


def worker_path(m, name):
    """What ``pm worker launch`` does with model ``name`` (row ``m``)."""
    if m is None:
        return {"ok": False, "runner": None,
                "text": "model %s is not registered" % name}
    kind = runner_of(m)
    if kind == "agent":
        return {"ok": False, "runner": kind,
                "text": "runs through the host's sub-agent tool (runner "
                        "agent); pm worker launch needs --runner claude to "
                        "run it headless"}
    return {"ok": True, "runner": kind,
            "text": "pm worker launch runs %s with runner %s" % (name, kind)}


def host_alias(m, host):
    """Model row ``m``'s name in ``host``'s sub-agent tool, or None:
    ``options.host_alias[host]`` when set, else (Claude Code only) the
    model id of a model with the ``agent`` runner."""
    if m is None:
        return None
    alias = (m.get("options") or {}).get("host_alias")
    if isinstance(alias, dict):
        v = alias.get(host)
        if isinstance(v, str) and _ALIAS_RE.match(v.strip()):
            return v.strip()
    if host == "claude-code" and m.get("runner") == "agent":
        return m.get("model_id") or m["name"]
    return None


def host_choice(ctx, routed, default, host):
    """``{available, model, text, fallback, fallback_model}`` for running
    model ``routed`` as a sub-agent in ``host``: its host name when it has
    one; else not available, and ``text`` says what :func:`launch_plan`
    says (``pm worker launch``, ``--runner claude`` for Opus outside
    Claude Code, the user's ``options.fallback``, or that the task stays
    ready). ``fallback``/``fallback_model`` name what a sub-agent would
    run on (the default's host name, or the host's own default), which pm
    no longer suggests; ``session_model`` is true when that is the
    session's own model (``inherit`` in Codex and Antigravity: a ``pm run
    start`` there records ``inherit``, and the model its transcript
    names, see :mod:`pmtool.run_model`)."""
    tool = HOST_TOOL[host]
    alias = host_alias(ctx["models"].get(routed), host)
    if alias is not None and _unusable(ctx, routed) is None:
        return {"available": True, "model": alias, "fallback": None,
                "fallback_model": None,
                "text": "%s %s" % (tool, alias)}
    m = ctx["models"].get(routed)
    launch = m is not None and runner_of(m) not in (None, "agent") and \
        _unusable(ctx, routed) is None
    d_alias = host_alias(ctx["models"].get(default), host) \
        if default != routed else None
    if d_alias is not None:
        fb, fb_model = default, d_alias
        fb_text = "the default %s (%s %s)" % (default, tool, d_alias)
    else:
        fb, fb_model = None, HOST_DEFAULT[host]
        fb_text = ("the session's own model (%s %s)" % (tool, fb_model)
                   if fb_model else "the session's own model (leave the "
                   "Agent tool's model unset)")
    # The text follows the launch plan (launch_plan), which the PM acts
    # on: what a sub-agent would run on is said only as "would".
    plan = launch_plan(ctx, routed, host)
    if plan.get("fallback_from"):
        text = "%s is not available in this host: %s" % (routed, plan["why"])
    elif plan["how"] == "worker_launch":
        run = ("--runner %s" if " --runner " in plan["command"] else
               "(runner %s)") % plan["runner"]
        text = ("%s is not available in this host: run it with pm worker "
                "launch %s; as a sub-agent the task would run on %s"
                % (routed, run, fb_text))
    else:
        text = ("%s is not available in this host and can't start here "
                "(%s): the task stays ready; a sub-agent would run on %s, "
                "only if the user says so" % (routed, plan["why"], fb_text))
    return {"available": False, "model": None, "fallback": fb,
            "fallback_model": fb_model, "worker_launch": launch,
            "session_model": fb is None, "text": text}


# ---------------------------------------------------------------- size

_FILE_RE = re.compile(
    r"(?<![\w/.-])(?:[\w.-]+/)*[\w-]+\.(?:py|js|ts|css|html|md|json|sh|"
    r"toml|ya?ml|txt|sql|go|rs|rb|java|c|h)\b")


def size_facts(task):
    detail = task.get("detail") or ""
    return {"chars": len(detail),
            "subtasks": len(task.get("children") or []),
            "files": len(set(_FILE_RE.findall(detail)))}


def suggest_size(task):
    """A labelled estimate ``{size, why, facts}`` from the detail's
    length, the sub-task count and the files the detail names. Only a
    suggestion: routing never uses it."""
    f = size_facts(task)
    if f["chars"] >= 3000 or f["subtasks"] >= 4 or f["files"] >= 8:
        size = "L"
    elif f["chars"] < 600 and f["subtasks"] == 0 and f["files"] <= 2:
        size = "S"
    else:
        size = "M"
    why = "detail %s characters, %d sub-task%s, %d file%s named" % (
        "{:,}".format(f["chars"]), f["subtasks"],
        "" if f["subtasks"] == 1 else "s", f["files"],
        "" if f["files"] == 1 else "s")
    return {"size": size, "why": why, "facts": f}


# ---------------------------------------------------------------- how it starts

# docs/routing.md, "How a task starts"; docs/spikes/mixed-model-routing.md
# 3.1 to 3.4 and 3.6. Nothing here starts a program: a runner's program is
# looked up with shutil.which only (a login check is the launch's own).
HOWS = ("subagent", "worker_launch", "none")
SANDBOXES = ("none", "workspace-write", "read-only")


def runner_program(m, kind):
    """The program ``pm worker launch`` would start for runner ``kind`` of
    model row ``m``: ``options.command``'s first word, else the claude or
    codex program (``PM_CLAUDE_BIN``, ``PM_CODEX_BIN``); None when there
    is none to name."""
    import shlex
    from pmtool import worker_runtime  # imports cli
    cmd = (m.get("options") or {}).get("command")
    if cmd is not None:
        if isinstance(cmd, str):
            try:
                cmd = shlex.split(cmd)
            except ValueError:
                return None
        if isinstance(cmd, list) and cmd and isinstance(cmd[0], str) \
                and cmd[0].strip():
            return cmd[0]
        return None
    if kind == "claude":
        return worker_runtime.claude_bin()
    if kind == "codex":
        return worker_runtime.codex_bin()
    return None


def _found(ctx, program):
    """``shutil.which(program)``, once per program per :func:`load`."""
    import shutil
    seen = ctx.setdefault("_which", {})
    if program not in seen:
        seen[program] = shutil.which(program)
    return seen[program]


def _start(ctx, name, host, slug, other=False):
    """:func:`launch_plan` for model ``name`` itself (no fallback);
    ``other``: it is a fallback, so the command names it with --model."""
    out = {"how": "none", "runner": None, "command": None, "sandbox": None,
           "model": name, "host_model": None, "why": None}
    m = ctx["models"].get(name)
    if m is None:
        out["why"] = ("model %s is not registered (see pm model list)"
                      % name)
        return out
    if not m["enabled"]:
        out["why"] = "model %s is turned off" % name
        return out
    alias = host_alias(m, host)
    if alias is not None:
        out.update(how="subagent", host_model=alias,
                   why="%s runs as this host's own sub-agent (%s %s)"
                   % (name, HOST_TOOL[host], alias))
        return out
    kind = runner_of(m)
    forced = False
    if kind == "agent":
        if m.get("provider") != "anthropic" or host == "claude-code":
            out["why"] = ("no runner can run it here: %s has runner agent "
                          "(only a host's sub-agent tool runs it), and %s "
                          "has no name for it in this host"
                          % (name, host))
            return out
        kind, forced = "claude", True
    if kind not in ("claude", "codex", "command"):
        out["why"] = ("no runner can run it here: model %s has runner %r, "
                      "which pm worker launch doesn't know" % (name, kind))
        return out
    program = runner_program(m, kind)
    if program is None:
        out["why"] = ("no runner can run it here: model %s has runner %s "
                      "and no options.command" % (name, kind))
        return out
    label = os.path.basename(program) or program
    if _found(ctx, program) is None:
        out["why"] = ("the %s program is not on PATH" % label
                      if os.sep not in program else
                      "the %s program %s is not there" % (label, program))
        return out
    if kind == "codex":
        sandbox = (m.get("options") or {}).get("sandbox") or "none"
        if sandbox not in SANDBOXES:
            out["why"] = ("model %s options.sandbox must be none, "
                          "workspace-write or read-only" % name)
            return out
        out["sandbox"] = sandbox
    words = ["pm worker launch", slug or "<slug>"]
    if other:
        words += ["--model", name]
    if forced:
        words += ["--runner", "claude"]
    out.update(how="worker_launch", runner=kind,
               command=" ".join(words + ["--brief <file> --json"]))
    if forced:
        out["why"] = ("%s is an Anthropic model this host can't run as its "
                      "own sub-agent: pm worker launch runs it headless "
                      "with --runner claude" % name)
    else:
        out["why"] = ("%s has no sub-agent name in this host: pm worker "
                      "launch runs it on runner %s" % (name, kind))
    if out["sandbox"] in ("workspace-write", "read-only"):
        out["why"] += ("; sandbox %s: Codex keeps .git read-only there, so "
                       "this worker can't commit" % out["sandbox"])
    return out


def launch_plan(ctx, routed, host, slug=None):
    """How a task routed to model ``routed`` starts from ``host``:
    ``{how, runner, command, sandbox, why, model, host_model}`` and, after
    a fallback, ``fallback_from``. ``how``: ``subagent`` (the host's own
    sub-agent tool runs it: ``host_model`` is its name there),
    ``worker_launch`` (``command`` starts it on ``runner``) or ``none``
    (``why`` says why not). No silent fallback: only a model's
    ``options.fallback`` (set by the user) changes the answer, one level,
    and only when the routed model can't start; ``model`` is then the
    fallback and ``why`` says so."""
    own = _start(ctx, routed, host, slug)
    m = ctx["models"].get(routed)
    fb = ((m or {}).get("options") or {}).get("fallback")
    if own["how"] != "none" or m is None or not isinstance(fb, str) or \
            not fb.strip() or fb.strip() == routed:
        return own
    fb = fb.strip()
    alt = _start(ctx, fb, host, slug, other=True)
    why = "%s can't start (%s); falls back to %s (set by you on %s)" % (
        routed, own["why"], fb, routed)
    if alt["how"] == "none":
        why += ", which can't start either: %s" % alt["why"]
    alt.update(why=why, fallback_from=routed)
    return alt


def launch_text(launch, host):
    """One cell of ``pm route --sprint``: how the task starts."""
    if launch["how"] == "subagent":
        text = "sub-agent (%s %s)" % (HOST_TOOL[host], launch["host_model"])
    elif launch["how"] == "worker_launch":
        flags = []
        if launch.get("fallback_from"):
            flags.append("--model %s" % launch["model"])
        if " --runner " in launch["command"]:
            flags.append("--runner %s" % launch["runner"])
        text = ("pm worker launch " + " ".join(flags) if flags else
                "pm worker launch (runner %s)" % launch["runner"])
    elif launch.get("fallback_from"):
        return launch["why"]
    else:
        return "can't start: %s" % launch["why"]
    if launch.get("fallback_from"):
        text += ": " + launch["why"]
    return text


def sprint_plan(conn, project, sprint=None, host=None):
    """``pm route --sprint``: ``{project, sprint, host, tasks: [{slug,
    status, model, by, rule, why, launch}]}`` for every open task (not
    done) of ``sprint`` (default: the active one; ``*``: every sprint),
    in ``pm task list``'s order. ``host`` None: ``launch`` is None and
    each task has ``hosts: {host: launch}`` for all three. A fixed number
    of statements whatever the number of tasks."""
    if sprint == "*":
        name = None
    else:
        name = db.sprint_scope(conn, project, sprint or None)
        if name is None:
            raise ValueError("project %r has no active sprint: name one "
                             "(pm route --sprint NAME), or --sprint '*' for "
                             "every open task" % (project,))
    tasks = [t for t in db.list_tasks(conn, project)
             if t["status"] != "done" and (name is None or
                                           t.get("sprint") == name)]
    ctx = load(conn, project)
    rows = []
    for t in tasks:
        d = decide(ctx, t)
        row = {"slug": t["slug"], "status": t["status"], "model": d["model"],
               "by": d["by"], "rule": d["rule"], "why": d["why"]}
        if host:
            row["launch"] = launch_plan(ctx, d["model"], host, t["slug"])
        else:
            row["launch"] = None
            row["hosts"] = {h: launch_plan(ctx, d["model"], h, t["slug"])
                            for h in HOSTS}
        rows.append(row)
    return {"project": project, "sprint": name, "host": host, "tasks": rows}
