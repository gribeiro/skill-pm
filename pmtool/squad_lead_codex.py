"""A squad's lead on Codex: ``pm squad launch|resume|stop`` run the lead
as a headless ``codex exec`` session when its model is a Codex one
(task squad-lead-on-codex; docs/hosts.md, "Squad leads on Codex").

**Which host.** The lead's model is ``pm squad launch --model``, else the
squad's lead-model setting (``pm squad update NAME --lead-model M``, the
squad page's Lead model; a project pref ``squad.<name>.lead_model``, no
migration), else the squad's ``worker_model``, as before. A model whose
registry row runs on the ``codex`` runner (``runner`` set, or provider
``openai``/``openai-compatible``: :data:`pmtool.worker_runtime.
DEFAULT_KIND`) gives a Codex lead; every other name runs ``claude -p`` as
it always did. A resume keeps the host its session was started on.

**The same path as a Codex worker** (:mod:`pmtool.worker_runtime`): the
binary through the agent guard (``PM_CODEX_BIN``), the login check
(:mod:`pmtool.codex_preflight`), the model's key in ``CODEX_API_KEY``
(``worker_runtime.child_env``), no Codex sandbox unless the model sets one
(:mod:`pmtool.codex_sandbox`, the user's decision), the model id from the
registry only, the time limit enforced by ``worker_wrap.py --deadline``,
the ``codex exec --json`` log read for tokens and cost
(:mod:`pmtool.run_usage`). The lead runs under the same wrapper as a
Claude lead, with ``--then`` running the after-run wake.

**What differs from a Claude lead** (:func:`limits_text`): Codex has no
system-prompt flag, so the lead's rules follow its prompt (stdin, from a
prompt file next to its log); it has no session id chosen by pm, so pm's
own id names the lead's logs and the Codex thread id is read from the
log's ``thread.started`` line, and a resume is ``codex exec ... resume
THREAD -``; it has no cost cap and no turn cap of its own, so pm holds
the lead to its ``--budget`` (or a QA squad's QA cap) itself
(:mod:`pmtool.lead_cost_cap`: the wrapper checks what the run spent and
stops the lead at the cap), and the time limit (``--max-minutes``) stops
a lead that runs too long.

**Its workers** start with ``pm worker launch`` (the PM's own way of
running a Codex worker), which a lead may run only for its own squad's
tasks and within the squad's ``max_workers`` (:func:`pmtool.pm_gate.
lead_worker_refusal`); a task routed to a model only a host's sub-agent
tool runs goes to the lead's own model (``PM_LEAD_MODEL``,
:func:`worker_model_for_lead`). It waits for them with ``pm worker wait
--squad NAME`` (:mod:`pmtool.worker_wait`), so it doesn't end its turn
while one runs. Standard library only.
"""

import json
import os

PREFIX, SUFFIX = "squad.", ".lead_model"
HOST_CLAUDE, HOST_CODEX = "claude", "codex"
HOST_LABELS = {HOST_CLAUDE: "Claude Code", HOST_CODEX: "Codex"}
FORMAT = "codex-json"
GUARD_ENV = "PM_CODEX_BIN"
# Set in a Codex lead's environment: the model its workers fall back to
# when a task's routed model runs only through a host's sub-agent tool.
LEAD_MODEL_ENV = "PM_LEAD_MODEL"


def key(squad):
    """The pref that holds squad ``squad``'s lead model."""
    return PREFIX + squad + SUFFIX


# ---------------------------------------------------------------- setting

def _value(raw):
    from pmtool.storage import load_json
    v = load_json(raw, None)
    return v.strip() if isinstance(v, str) and v.strip() else None


def stored(conn, project, squad):
    """Squad ``squad``'s lead-model setting, or None (none set)."""
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND"
                       " project = ? AND key = ?",
                       (project, key(squad))).fetchone()
    return None if row is None else _value(row[0])


LIKE = PREFIX + "%" + SUFFIX  # every squad's lead-model pref


def is_key(k):
    """Whether prefs key ``k`` is a squad's lead-model setting."""
    return isinstance(k, str) and k.startswith(PREFIX) and \
        k.endswith(SUFFIX) and len(k) > len(PREFIX) + len(SUFFIX)


def parse_all(rows):
    """``{squad: lead model}`` from ``(key, value)`` prefs rows."""
    out = {}
    for k, v in rows:
        name, value = k[len(PREFIX):-len(SUFFIX)], _value(v)
        if name and value:
            out[name] = value
    return out


def stored_all(conn, project):
    """``{squad: lead model}`` for every squad of ``project`` with a
    setting, in one statement (the board reads every squad's with its
    other squad state: pmtool/squad_actions.py, _board_state)."""
    return parse_all(conn.execute(
        "SELECT key, value FROM prefs WHERE scope = 'project' AND"
        " project = ? AND key LIKE ?", (project, LIKE)))


def set_lead_model(conn, project, squad, name):
    """Store ``name`` as squad ``squad``'s lead model (an enabled model of
    the registry, checked as ``worker_model`` is); None, ``""`` or ``-``
    clears it (the lead then runs on the squad's worker model). Returns
    the stored value or None. A running lead keeps its model: the setting
    is read by the next launch."""
    from pmtool import prefs
    value = check(conn, name)
    if value is None:
        prefs.unset_pref(conn, "project", key(squad), project)
        return None
    prefs.set_pref(conn, "project", key(squad), value, project)
    return value


def check(conn, name):
    """``name`` as a lead model to store (None: clear the setting), or
    ValueError: not an enabled model of the registry, or one no lead can
    run on (:func:`host_of`)."""
    from pmtool import db
    if name is None or (isinstance(name, str) and name.strip() in ("", "-")):
        return None
    try:
        value = db.check_worker_model(name, conn)
    except ValueError as e:
        raise ValueError(str(e).replace("worker_model", "lead model")
                         .replace("worker model", "lead model"))
    host_of(conn, value)
    return value


def forget(conn, project, squad):
    """Drop a removed squad's setting."""
    from pmtool import prefs
    prefs.unset_pref(conn, "project", key(squad), project)


def lead_model(conn, project, sq, flag=None):
    """The model a launch of squad ``sq`` runs its lead on: ``flag``, else
    the setting, else the squad's ``worker_model``."""
    return flag or stored(conn, project, sq["name"]) or sq["worker_model"]


# ---------------------------------------------------------------- host

def host_of_row(m):
    """``codex`` for a registry row on the codex runner, else ``claude``."""
    from pmtool import worker_runtime as wr
    if m is None:
        return HOST_CLAUDE
    kind = m.get("runner") or wr.DEFAULT_KIND.get(m.get("provider"))
    return HOST_CODEX if kind == HOST_CODEX else HOST_CLAUDE


def host_of(conn, name):
    """``(host, model row or None)`` for lead model ``name``: ``codex``
    with its registry row when the row runs on the codex runner, else
    ``claude`` (a name the registry doesn't know runs ``claude --model
    NAME``, as before). ValueError for a disabled codex model, or one
    whose ``options.command`` replaces Codex's command line: pm can't run
    a lead through it."""
    from pmtool import model_registry
    try:
        m = model_registry.get(conn, name)
    except (KeyError, ValueError):
        return HOST_CLAUDE, None
    if host_of_row(m) != HOST_CODEX:
        return HOST_CLAUDE, m
    if (m.get("options") or {}).get("command") is not None:
        raise ValueError("model %r replaces Codex's command line "
                         "(options.command): a squad lead runs only on "
                         "Claude Code or Codex's own codex exec" % name)
    if not m.get("enabled", True):
        raise ValueError("model %r is disabled (pm model enable %s)"
                         % (name, name))
    return HOST_CODEX, m


# ---------------------------------------------------------------- argv

def codex_bin():
    from pmtool import worker_runtime
    return worker_runtime.codex_bin()


def build_argv(m, cwd, thread=None):
    """The lead's ``codex exec`` command line, its prompt on stdin
    (``-``). ``thread``: the Codex thread to resume. ``--model`` only with
    the registry's model id (none: Codex's own default); the sandbox is
    the model's setting (``none`` by default: no Codex sandbox), as for a
    Codex worker (``worker_runtime._template``)."""
    from pmtool import codex_sandbox
    from pmtool import squad_runtime as sr
    argv = [codex_bin(), "exec"]
    if m.get("model_id"):
        argv += ["--model", m["model_id"]]
    argv += ["--cd", cwd, "--sandbox",
             codex_sandbox.flag(codex_sandbox.setting(m)), "--json",
             "--skip-git-repo-check"]
    if thread:
        argv += ["resume", thread]
    argv.append("-")
    for a in argv:
        if any(f in a for f in sr.FORBIDDEN_FLAGS):
            raise ValueError("refusing to pass %r to codex" % a)
    return argv


def prompt_path(project, name, sid, n):
    """Run ``n``'s prompt file (the lead's stdin), next to its log."""
    from pmtool import squad_runtime as sr
    return os.path.join(sr.squad_dir(project), "%s-%s-%d.prompt.md"
                        % (name, sid, n))


def write_prompt(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def prompt(head, rules):
    """The text on the lead's stdin: what it is to do, then its rules
    (what a Claude lead gets as its system prompt)."""
    return head.rstrip() + "\n\n" + rules.strip() + "\n"


# ---------------------------------------------------------------- rules

# The Codex lead's first paragraph (a Claude lead's is
# squad_runtime.LEAD_RULES): how it starts and waits for its workers.
CODEX_RULES = (
    "## Your rules as a headless squad lead (squad {name})\n\n"
    "You run as a `codex exec` session that pm started; it ends when your "
    "turn ends, and nothing re-invokes you while your workers run. Start "
    "each worker with `pm worker launch SLUG --brief FILE --note "
    "\"...\"` (write the brief to a file outside the repository first): "
    "it runs on the task's routed model in its own worktree, only for "
    "your squad's tasks and within its max_workers (pm refuses anything "
    "else), and keeps running if your session ends. Don't use Codex "
    "sub-agents for task work. Then wait with `pm worker wait --squad "
    "{name}` (give that command a timeout of at least {timeout} seconds): "
    "it returns when one of your squad's workers ends, or after {wait} "
    "seconds with exit 1 (run it again). Review and merge each finished "
    "worker, start the next ones, and repeat until nothing is ready. "
    "Never end your turn while one of your workers is running. Before "
    "finishing, run `pm squad show {name} --json` and confirm no task of "
    "your squad is in progress (`rollup.in_progress` is empty). Write to "
    "the task store only through `pm`; never call the board's HTTP API, "
    "and tell your workers the same. {messages}")


def rules_head(name, messages):
    from pmtool import worker_wait
    return CODEX_RULES.format(name=name, messages=messages,
                              wait=worker_wait.DEFAULT_TIMEOUT,
                              timeout=worker_wait.DEFAULT_TIMEOUT + 60)


def routing_line(picks, squad):
    """The Codex lead's routing line (a Claude lead's names the Agent
    tool): ``pm worker launch`` takes the routed model by itself."""
    return (" Your squad's open tasks and their routed models: %s. `pm "
            "worker launch SLUG` starts each on its routed model; a model "
            "that runs only through a host's sub-agent tool runs on your "
            "own model instead, and the launch says so. `pm next --squad "
            "%s --json` carries routed_model for tasks added later."
            % ("; ".join(picks), squad or "NAME"))


# ---------------------------------------------------------------- workers

def worker_model_for_lead(m, environ=None):
    """For ``pm worker launch`` run by a Codex lead: the model to run a
    task on when its routed model ``m`` runs only through a host's
    sub-agent tool (runner ``agent``), which a headless ``codex exec``
    can't use: the lead's own model (:data:`LEAD_MODEL_ENV`). None when
    the routed model has a runner of its own, or the caller is no Codex
    lead."""
    from pmtool import hosts
    env = os.environ if environ is None else environ
    lead = (env.get(LEAD_MODEL_ENV) or "").strip()
    if not lead or hosts.role_of(env) != "lead":
        return None
    return lead if (m.get("runner") or "") == "agent" else None


# ---------------------------------------------------------------- the log

def _events(path, offset=0):
    try:
        with open(path, "rb") as f:
            f.seek(int(offset or 0))
            data = f.read()
    except (OSError, ValueError, TypeError):
        return
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            yield ev


def thread_id(path):
    """The Codex thread id the lead's log names (its last
    ``thread.started``), or None. Only an id shaped like a session id."""
    found = None
    for ev in _events(path):
        if ev.get("type") == "thread.started" and \
                isinstance(ev.get("thread_id"), str):
            found = ev["thread_id"]
    if not found:
        return None
    from pmtool import text_mask
    try:
        return text_mask.check_session_id("Codex thread id", found)
    except ValueError:
        return None


_THREADS = {}


def log_thread(path):
    """:func:`thread_id`, cached by the log's size and modification time
    (the board asks on every poll)."""
    try:
        s = os.stat(path)
    except (OSError, TypeError):
        return None
    k = (s.st_size, s.st_mtime_ns)
    hit = _THREADS.get(path)
    if hit is not None and hit[0] == k:
        return hit[1]
    if len(_THREADS) > 256:
        _THREADS.clear()
    _THREADS[path] = (k, thread_id(path))
    return _THREADS[path][1]


def took_a_turn(path, offset=0):
    """Whether the log has, after byte ``offset``, an item the lead
    completed (a message, a command, an edit): it read its prompt."""
    return any(ev.get("type") == "item.completed" for ev in
               _events(path, offset))


_USAGE = {}


def usage(conn, path, model, models=None):
    """``{tokens, cost_usd, text}`` of the lead's log (every run of its
    session appends to it), or None when it records no tokens. The cost
    is known only from the registry's price (:mod:`pmtool.run_usage`).
    The log's counts are cached by its size and modification time."""
    from pmtool import run_usage
    try:
        s = os.stat(path)
        k = (s.st_size, s.st_mtime_ns)
    except (OSError, TypeError):
        return None
    hit = _USAGE.get(path)
    if hit is not None and hit[0] == k:
        u = hit[1]
    else:
        u = run_usage.scan(path)
        if len(_USAGE) > 256:
            _USAGE.clear()
        _USAGE[path] = (k, u)
    if not u:
        return None
    d = run_usage.describe(conn, u, model, models)
    return {"tokens": {k: d.get(k) for k in run_usage.KEYS},
            "cost_usd": d.get("cost_usd"), "text": d.get("text")}


def stop_reason(ex):
    """Why a Codex lead's run ended, from its exit record ``ex`` (its log
    has no ``result`` line): ``budget`` when pm stopped it at its cost cap
    (a Claude lead's reason at its ``--max-budget-usd``), ``error`` at the
    time limit or a failing exit, ``interrupted`` for a signal, else
    None."""
    if not ex:
        return None
    if ex.get("cost_cap"):
        return "budget"     # pm stopped it at its cost cap (lead_cost_cap)
    if ex.get("deadline"):
        return "error"
    if ex.get("signal") or any(ex.get("signals_received") or ()):
        return "interrupted"
    if ex.get("returncode") not in (None, 0):
        return "error"
    return None


# ---------------------------------------------------------------- words

def limits_text(st):
    """The plain sentence on what pm enforces on a Codex lead (the squad
    page, ``pm squad ps``, the launch), or None for a Claude lead."""
    if (st or {}).get("host") != HOST_CODEX:
        return None
    from pmtool import codex_preflight
    from pmtool import squad_runtime as sr
    mins = st.get("max_minutes")
    limit = (" (%s)" % codex_preflight.minutes_text(mins) if mins else "")
    if st.get("budget") is None:
        return ("This lead runs on Codex with no cost cap: pm stops it only "
                "at its time limit%s." % limit)
    from pmtool import lead_cost_cap
    return ("This lead runs on Codex: pm stops it at its budget of %s a run "
            "(its own tokens at the registry's price plus its workers' "
            "cost, checked every %d seconds) or at its time limit%s."
            % (sr.budget_text(st["budget"]), lead_cost_cap.CHECK_EVERY,
               limit))


def summary(conn, project, sq, st, setting=None, models=None):
    """The lead's host facts for the squad page and ``pm squad ps``:
    ``{host, host_label, model, model_id, thread, log, max_minutes,
    usage, limits, setting, next_model, next_host, next_host_label}``,
    plus ``spend`` (:func:`pmtool.lead_cost_cap.spend`) for a Codex lead
    with a cost cap.
    ``setting``: the lead-model setting; ``models``: ``{name: row}`` of
    the registry (both read when ``models`` is None); ``next_*``: what the
    next launch runs on."""
    from pmtool import squad_runtime as sr
    if models is None:
        from pmtool import models as mstore
        setting = stored(conn, project, sq["name"])
        models = {m["name"]: m for m in mstore.list_models(conn)}
    host = st.get("host") or (HOST_CLAUDE if st.get("session") else None)
    log = sr.lead_log(project, sq, st) if st else None
    nxt = setting or sq.get("worker_model")
    nxt_host = host_of_row(models.get(nxt)) if nxt else None
    out = {"host": host, "host_label": HOST_LABELS.get(host),
           "model": st.get("model"), "model_id": st.get("model_id") or None,
           "thread": st.get("thread") or (
               log_thread(log) if host == HOST_CODEX else None), "log": log,
           "max_minutes": st.get("max_minutes"), "usage": None,
           "limits": limits_text(st), "setting": setting,
           "next_model": nxt, "next_host": nxt_host,
           "next_host_label": HOST_LABELS.get(nxt_host)}
    if host == HOST_CODEX:
        out["usage"] = usage(conn, log, st.get("model"), models.values())
        if st.get("budget") is not None:
            from pmtool import lead_cost_cap
            out["spend"] = lead_cost_cap.spend(conn, project, sq["name"], st)
    return out


def summaries(conn, project, sqs, settings=None, registry=None):
    """:func:`summary` for each squad of ``sqs``, ``{name: ...}``: two
    statements whatever their number (the settings, the registry), one
    when either ``settings`` or ``registry`` was read already (none when
    both were read)."""
    from pmtool import models as mstore
    from pmtool import squad_runtime as sr
    if settings is None:
        settings = stored_all(conn, project)
    if registry is None:
        registry = mstore.list_models(conn)
    models = {m["name"]: m for m in registry}
    choices = [{"name": n, "host": host_of_row(m),
                "label": HOST_LABELS[host_of_row(m)]}
               for n, m in sorted(models.items()) if m.get("enabled")]
    return {sq["name"]: dict(summary(conn, project, sq,
                                     sr.read_state(project, sq["name"]),
                                     settings.get(sq["name"]), models),
                             choices=choices,
                             worker_model=sq.get("worker_model"))
            for sq in sqs}


def ps_lines(s):
    """``pm squad ps``'s lines about a lead's host: its model, tokens and
    limits for a Codex lead, and the next launch's host when it differs."""
    out = []
    if s.get("host") == HOST_CODEX:
        line = "host: Codex, model %s" % s.get("model")
        if s.get("model_id"):
            line += " (%s)" % s["model_id"]
        if s.get("thread"):
            line += ", thread %s" % s["thread"]
        out.append(line)
        if s.get("usage"):
            out.append(s["usage"]["text"])
        out.append(s["limits"])
        if s.get("spend"):
            out.append(s["spend"]["text"])
    if s.get("next_host") and s["next_host"] != (s.get("host") or
                                                 HOST_CLAUDE):
        out.append("next launch: %s on %s" % (s["next_model"],
                                              s["next_host_label"]))
    return out
