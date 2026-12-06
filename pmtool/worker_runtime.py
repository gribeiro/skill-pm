"""``pm worker launch|ps|logs|stop``: run task workers on registered
models that Claude Code's Agent tool can't run (OpenAI, local servers,
any CLI). Standard library only.

A launch makes (or reuses) the task's worktree
``~/projects/.pm-worktrees/<project>/<slug>`` on branch ``pm/<slug>``,
writes the brief to a run directory next to the DB (never in the
worktree), and starts the model's **runner** detached with cwd = the
worktree and stdout+stderr in a transcript file. The runner runs under
:mod:`pmtool.worker_wrap`, which records its exit code. The run is
recorded as a ``run_start`` event with ``runner``, ``pid``,
``transcript``, ``brief_file``, ``worktree`` and ``format`` added.

Runner kinds (the model's ``runner`` column; ``""`` = by provider):

* ``agent`` - Claude Code's Agent tool (the seeded Claude models); not
  launched here.
* ``claude`` - ``claude -p <brief>`` headless, stream-json, dontAsk, a
  tight tool allow-list (default for provider ``anthropic``).
* ``codex`` - ``codex exec [--model ID] --cd WT --sandbox
  danger-full-access --json --skip-git-repo-check -`` with the brief on
  stdin (default for ``openai`` and ``openai-compatible``): no Codex
  sandbox, so the worker can commit; ``options.sandbox`` sets one
  (:mod:`pmtool.codex_sandbox`), and the launch then warns that the
  worker can't commit.
* ``command`` - the argv template in ``options.command`` (default for
  provider ``command``).

``options`` settings: ``command`` (argv list, or a string split like a
shell would, never run by one) overrides any kind's template;
placeholders ``{worktree} {brief_file} {brief} {model} {base_url}
{max_turns} {slug}``. ``stdin``: ``"brief"`` or ``"none"``. ``env``:
``{"api_key": NAME | [NAMES], "base_url": NAME | [NAMES]}``, the variables
the key and base URL go in. ``allow``: extra ``--allowedTools`` entries
(``claude``).

Tools a squad's type asks for (``needs: web``): a worker on a task of a
squad the user granted the tool gets exactly the tools the grant maps to
(:data:`pmtool.squad_grants.TOOLS`), as the squad's lead does: after
:data:`WORKER_TOOLS` in ``--tools`` and at the end of ``--allowedTools``
(:func:`granted_tools`). Without the grant it gets none and runs as
before; the dry run says which. Only the ``claude`` runner's own command
line takes them: ``codex`` and an ``options.command`` line have no such
flags, and the dry run says the grant isn't applied there.

**The API key reaches the child only through its environment**: never
argv, the brief, a file written here, the run record or an event. Dry
runs and records show env var *names* only.

State: ``<state>/workers/<project>/<slug>.json`` (the task's latest
launch) and ``<state>/workers/<project>/<slug>/run-<n>/`` (``brief.md``,
``transcript.log``, ``exit.json``), ``<state>`` as for squads. The wrapper
records completion without a PM session or board. A clean exit closes
the run as ``ok`` and hands committed work to the PM in Review. Other
exits close the run as ``failed`` and hand it back in progress.
``pm worker ps`` and ``pm recover`` also reconcile exits, including a
wrapper killed with no exit record. ``pm worker stop`` records
``abandoned``. No new event kinds.

Before the claim a ``codex`` launch checks the login (``codex login
status``); every launch has a time limit (``--max-minutes``,
``options.max_minutes``, default 90) that ``worker_wrap.py --deadline``
enforces: :mod:`pmtool.codex_preflight`.
"""

import json
import os
import re
import shlex
import shutil
import sys

from pmtool import cli, db, gitops, model_registry, paths, runs, secrets_store
from pmtool import transcript_mask
from pmtool import squad_runtime as sr

KINDS = ("agent", "claude", "codex", "command")
DEFAULT_KIND = {"anthropic": "claude", "openai": "codex",
                "openai-compatible": "codex", "command": "command"}
DEFAULT_MAX_TURNS = 200
WORKER_TOOLS = ("Bash", "Read", "Write", "Edit", "Glob", "Grep")
WRAP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "worker_wrap.py")
# Default env var names for the key and base URL, by provider; a model's
# options.env overrides them.
KEY_ENV = {"anthropic": ["ANTHROPIC_API_KEY"],
           "openai": ["OPENAI_API_KEY"],
           "openai-compatible": ["OPENAI_API_KEY"],
           "command": ["PM_WORKER_API_KEY"]}
BASE_ENV = {"anthropic": ["ANTHROPIC_BASE_URL"],
            "openai": ["OPENAI_BASE_URL"],
            "openai-compatible": ["OPENAI_BASE_URL"],
            "command": ["PM_WORKER_BASE_URL"]}
# codex exec authenticates with CODEX_API_KEY (its non-interactive docs).
KIND_KEY_ENV = {"codex": ["CODEX_API_KEY"]}
STOP_TEXT = {
    "error": "exited with an error",
    "interrupted": "ended by a signal",
    "killed": "gone without an exit record (killed or crashed)",
    "stopped": "stopped with pm worker stop",
    "max_turns": "stopped at the turn cap (pass a higher --max-turns)",
    "budget": "stopped at the budget cap",
    "time_limit": "stopped at the time limit",
}
FORMATS = ("stream-json", "codex-json", "text")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_PLACEHOLDER = re.compile(
    r"\{(worktree|brief_file|brief|model|base_url|max_turns|slug)\}")


def claude_bin():
    return sr.claude_bin()


def codex_bin():
    return os.environ.get("PM_CODEX_BIN") or "codex"


def explicit_var(m, kind):
    """The variable that names runner ``kind``'s binary for
    ``agent_guard.which`` (``PM_CLAUDE_BIN``, ``PM_CODEX_BIN``), or None
    when the model names its own command (the caller's choice)."""
    if (m.get("options") or {}).get("command") is not None or \
            kind not in ("claude", "codex"):
        return None
    return "PM_CLAUDE_BIN" if kind == "claude" else "PM_CODEX_BIN"


# ---------------------------------------------------------------- paths

def worker_dir(project):
    return os.path.join(paths.state_dir(), "workers", project)


def state_file(project, slug):
    return os.path.join(worker_dir(project), slug + ".json")


def run_dir(project, slug, run):
    return os.path.join(worker_dir(project), slug, "run-%d" % run)


def worktree_path(project, slug):
    from pmtool import gc  # gc imports cli; keep the import lazy
    return os.path.join(gc.default_root(project), slug)


def read_state(project, slug):
    return sr.read_json(state_file(project, slug))


def write_state(project, slug, data):
    sr.write_json(state_file(project, slug), data)


# ---------------------------------------------------------------- runner

def runner_kind(m, override=None):
    """The runner kind for model row ``m`` (``override`` wins)."""
    kind = override or m.get("runner") or DEFAULT_KIND.get(m["provider"])
    if kind not in KINDS:
        raise ValueError("model %r has runner %r; pm worker knows %s (set "
                         "it with `pm model update %s --runner KIND`)"
                         % (m["name"], kind, ", ".join(KINDS), m["name"]))
    if kind == "agent":
        raise cli.PMError(
            "model %r runs through the host's sub-agent tool (runner "
            "agent; in Claude Code, the Agent tool): start its worker with "
            "that tool, or pass --runner claude to run it headless through "
            "the claude program" % m["name"])
    return kind


def _template(m, kind, allowed, tools=()):
    """``(argv template, stdin)`` for ``kind``; ``options.command``
    overrides the template. ``tools``: the tools a granted need of the
    task's squad's type adds (:func:`granted_tools`), for the ``claude``
    template only; none, and the line is what it always was."""
    opts = m.get("options") or {}
    cmd = opts.get("command")
    stdin = {"codex": "brief"}.get(kind, "none")
    if cmd is not None:
        if isinstance(cmd, str):
            try:
                cmd = shlex.split(cmd)
            except ValueError as e:
                raise ValueError("model %r options.command: %s"
                                 % (m["name"], e))
        if not (isinstance(cmd, list) and cmd
                and all(isinstance(a, str) for a in cmd) and cmd[0]):
            raise ValueError("model %r options.command must be a non-empty "
                             "list of strings" % m["name"])
        tpl = list(cmd)
    elif kind == "claude":
        tools = [t for t in tools or () if t not in WORKER_TOOLS]
        tpl = [claude_bin(), "-p", "{brief}", "--model", "{model}",
               "--max-turns", "{max_turns}", "--output-format",
               "stream-json", "--verbose", "--permission-mode", "dontAsk",
               "--strict-mcp-config", "--tools",
               ",".join(list(WORKER_TOOLS) + tools),
               "--allowedTools"] + list(allowed) + [
                   t for t in tools if t not in allowed]
    elif kind == "codex":
        # No sandbox unless the model sets one (pmtool/codex_sandbox.py);
        # no --model without a model id: Codex then uses its own default.
        from pmtool import codex_sandbox
        tpl = [codex_bin(), "exec"] + (
            ["--model", "{model}"] if m.get("model_id") else []) + [
            "--cd", "{worktree}", "--sandbox",
            codex_sandbox.flag(codex_sandbox.setting(m)), "--json",
            "--skip-git-repo-check", "-"]
    else:
        raise ValueError("model %r has runner command but no command: set "
                         "one with `pm model update %s --option "
                         "'command=[\"my-agent\", \"--prompt-file\", "
                         "\"{brief_file}\"]'`" % (m["name"], m["name"]))
    stdin = opts.get("stdin", stdin)
    if stdin not in ("brief", "none"):
        raise ValueError("model %r options.stdin must be \"brief\" or "
                         "\"none\"" % m["name"])
    return tpl, stdin


def allow_list(extra=()):
    """The ``claude`` runner's ``--allowedTools``: the squad's tight Bash
    patterns (git, pm) plus the file tools. No entry for the project's
    test command: the worker runs it with ``pm test <worktree>``
    (the note above :func:`squad_runtime.allow_list`)."""
    out = list(sr._BASH_ALLOW["tight"])
    out += [t for t in WORKER_TOOLS if t != "Bash"]
    for a in extra or ():
        if not isinstance(a, str) or not a.strip():
            continue
        a = a.strip()
        if any(f in a for f in sr.FORBIDDEN_FLAGS):
            raise ValueError("refusing allow entry %r" % a)
        if a not in out:
            out.append(a)
    return out


def granted_tools(type_info):
    """The tools a worker on a task of a squad gets from the user's grants
    (``type_info``: the squad's type summary, ``squad_type_use.
    for_worker``; None for no squad): exactly what the granted needs map
    to (``grants.adds``), [] when nothing is needed or granted."""
    if not type_info or not type_info.get("usable"):
        return []
    return list((type_info.get("grants") or {}).get("adds") or [])


def tools_applied(m, kind):
    """Does this runner's command line take :func:`granted_tools`? Only
    the ``claude`` template's (not ``codex``, not ``options.command``)."""
    return kind == "claude" and (m.get("options") or {}).get(
        "command") is None


def fill(tpl, values):
    """Substitute placeholders in each argv element in one pass (so text
    in a value is never substituted again)."""
    return [_PLACEHOLDER.sub(lambda mt: values[mt.group(1)], a) for a in tpl]


def _names(m, opt, defaults):
    env = (m.get("options") or {}).get("env") or {}
    if not isinstance(env, dict):
        raise ValueError("model %r options.env must be an object"
                         % m["name"])
    names = env.get(opt, defaults)
    if isinstance(names, str):
        names = [names] if names else []
    if not isinstance(names, list) or not all(
            isinstance(n, str) and _ENV_NAME.match(n) for n in names):
        raise ValueError("model %r options.env.%s must be env var names"
                         % (m["name"], opt))
    return list(names)


def child_env(conn, m, kind, extra):
    """``(env, set_names, dropped, has_key)``. ``env`` is the parent's
    environment minus the Claude session's variables (as squad leads),
    plus PM_DB/PM_HOME, ``extra`` and the model's base URL and API key in
    their variables. Only names are returned besides ``env``."""
    env, overrides, dropped = sr.lead_env()
    names = set(overrides) | set(extra)
    env.update(extra)
    prov = m["provider"]
    if m.get("base_url"):
        for n in _names(m, "base_url", BASE_ENV.get(prov, [])):
            env[n] = m["base_url"]
            names.add(n)
    key_names = _names(m, "api_key",
                       KEY_ENV.get(prov, []) + KIND_KEY_ENV.get(kind, []))
    key = model_registry.resolve_key(conn, m["name"])
    if key:
        for n in key_names:
            env[n] = key
            names.add(n)
    return env, sorted(names), dropped, bool(key)


def build(ctx, m, kind, slug, worktree, brief_file, brief, max_turns,
          tools=()):
    """``(argv, shown_argv, stdin)``: ``shown_argv`` has the brief text
    replaced by a pointer to its file (what records and dry runs show).
    ``tools``: :func:`granted_tools` (the ``claude`` template only)."""
    allowed = allow_list((m.get("options") or {}).get("allow") or ())
    tpl, stdin = _template(m, kind, allowed, tools)
    values = {"worktree": worktree, "brief_file": brief_file,
              "brief": brief, "model": m.get("model_id") or m["name"],
              "base_url": m.get("base_url") or "",
              "max_turns": str(max_turns), "slug": slug}
    argv = fill(tpl, values)
    shown = fill(tpl, dict(values, brief="<brief: %s>" % brief_file))
    for a in argv:
        if any(f in a for f in sr.FORBIDDEN_FLAGS):
            raise ValueError("refusing to pass %r to the runner" % a)
    return argv, shown, stdin


# ---------------------------------------------------------------- liveness

def wrapper_check(pid):
    """Whether ``pid`` is a running worker_wrap process (guards pid reuse):
    True, False, or None when ``ps`` gave no answer (it failed, timed out,
    or printed only ``(Python)``: :func:`squad_runtime.ps_command`). None
    means "check again", never "dead": read as dead, a busy machine
    failed a running worker's run as lost."""
    if not pid or not sr.pid_exists(pid):
        return False
    state, cmd = sr.ps_command(pid)
    if state == "unknown":
        return None
    return state == "ok" and "worker_wrap" in cmd and "<defunct>" not in cmd


def wrapper_alive(pid, unknown=True):
    """:func:`wrapper_check` as a bool: when it can't be checked, returns
    ``unknown`` (default True: a busy machine must not make a live worker
    look dead; pass False before signalling a process you must be sure
    of)."""
    alive = wrapper_check(pid)
    return unknown if alive is None else alive


BUSY_TEXT = ("couldn't check whether worker %s (pid %s) is still running: "
             "ps failed or timed out (the machine may be busy); nothing was "
             "signalled, try again")


def running_text(slug, pid):
    """What a refusal says about worker ``slug`` (wrapper ``pid``): it is
    running, it may be (``ps`` gave no answer: refuse, never assume it
    ended), or None when it has ended."""
    alive = wrapper_check(pid)
    if alive is None:
        return ("pm worker %s may be running (pid %s; ps gave no answer, "
                "try again)" % (slug, pid))
    return "pm worker %s is running (pid %s)" % (slug, pid) if alive else None


def _exit_info(st):
    return sr.read_json(st["exit_file"]) if st.get("exit_file") else {}


def stop_reason(st, ex, totals=None):
    """Why an ended worker ended, if not a clean exit 0; else None."""
    if st.get("stopped"):
        return "stopped"
    if ex and ex.get("deadline"):
        return "time_limit"
    if totals and totals.get("stop_reason") in ("max_turns", "budget"):
        return totals["stop_reason"]
    if not ex:
        return "killed"
    if ex.get("signal") or ex.get("signals_received"):
        return "interrupted"
    if ex.get("returncode") != 0:
        return "error"
    return None


def _totals(st):
    if st.get("format") != "stream-json":
        return None
    return sr.session_totals(st.get("transcript"))


def refresh(ctx, slug, st=None):
    """Reconcile a recorded exit, or a wrapper that went away without one."""
    st = read_state(ctx.project, slug) if st is None else st
    if not st:
        return {}
    st["alive"] = False
    if st.get("status") != "running":
        return st
    ex = _exit_info(st)
    if not ex or st.get("stopped"):
        check = wrapper_check(st["pid"]) if st.get("pid") else False
        if check is not False:
            st["alive"] = True
            if check is None:
                st["liveness"] = "unknown"
            return st
        # The wrapper may have written its exit while we checked its pid.
        ex = _exit_info(st)
    reason = stop_reason(st, ex, _totals(st))
    st.update({"status": "exited" if reason is None else "failed",
               "exit_code": ex.get("returncode"), "signal": ex.get("signal"),
               "ended": ex.get("ended") or db.now(), "stop_reason": reason})
    if reason == "error":
        from pmtool import codex_preflight, transcript_mask
        st["error"] = codex_preflight.last_error(
            st.get("transcript"), st.get("format"),
            transcript_mask.model_keys(ctx.conn))
        if st["error"]:
            st["error"] = _redact(ctx.conn, st.get("model"),
                                  [st["error"]])[0]
    from pmtool import workers_ended
    st["commits"] = workers_ended.commits(ctx.conn, ctx.project, st, slug)
    note = (_success_note(st["commits"]) if reason is None
            else "pm worker: " + exit_text(st))
    outcome = ("ok" if reason is None else
               "abandoned" if reason == "stopped" else "failed")
    st["run_closed"] = _close_run(ctx, slug, st, outcome, note)
    _save(ctx, slug, st)
    return st


def _success_note(count):
    if count is None:
        return ("worker ended (exit 0): could not count commits: "
                "look at its worktree")
    if count == 0:
        return "worker ended without a commit: look at its worktree"
    return "worker ended (exit 0, %d commit%s): ready for review" % (
        count, "" if count == 1 else "s")


def _close_run(ctx, slug, st, outcome, note=None):
    """Close the matching open run and hand off its card in one write."""
    from pmtool import run_handoff, transcripts

    conn, project = ctx.conn, ctx.project
    with db.write_tx(conn):
        task = db.get_task(conn, project, slug)
        if task is None:
            return None
        latest = runs.list_runs(conn, project, slug)[-1:]
        if not latest or latest[0]["run"] != st.get("run"):
            return None
        run = latest[0]
        current = read_state(project, slug)
        if current.get("run") == st.get("run") and current.get("stopped"):
            # A stop request may have arrived after refresh read the state.
            st.update(status="failed", stop_reason="stopped", stopped=True)
            st.pop("error", None)
            outcome, note = "abandoned", None
        if run["finished"] is not None:
            # A concurrent refresh may have committed before saving state.
            return run["run"] if (run["verdict"] or "").startswith(
                "pm worker: ") else None
        verdict = "pm worker: " + (note if outcome == "ok" else exit_text(st))
        runs.finish_run(conn, project, slug, outcome, verdict=verdict,
                        archive=False)
        if note is not None and not run_handoff.moved_since_start(conn, task):
            status = "review" if outcome == "ok" and st.get("commits") else \
                "in_progress"
            run_handoff.move(conn, project, task, run["run"], status, note)
        if outcome == "ok":
            # A model Codex's catalog gave is verified by its first exit 0.
            from pmtool import codex_models
            try:
                codex_models.mark_verified(conn, st.get("model"))
            except Exception:  # noqa: BLE001 - it must not stop the refresh
                pass
    if run.get("transcript"):
        transcripts.archive_run(conn, project, task, run)
    return run["run"]


def _save(ctx, slug, st):
    with db.write_tx(ctx.conn):
        if read_state(ctx.project, slug).get("run") == st.get("run"):
            write_state(ctx.project, slug, {k: v for k, v in st.items()
                                            if k not in ("alive", "liveness")})


def exit_text(st):
    """How an ended worker ended, e.g. ``exited 0``, ``exited with an
    error (exit 3): "<the runner's last error line>"`` or ``stopped at
    the time limit (90 minutes)``. For a ``codex`` run whose error names
    its model id it ends with the hint to run model discovery."""
    reason = st.get("stop_reason")
    if not reason:
        return "exited 0"
    text = STOP_TEXT.get(reason, reason)
    if reason == "time_limit":
        from pmtool import codex_preflight
        return text + (" (%s)" % codex_preflight.minutes_text(
            st["max_minutes"]) if st.get("max_minutes") else "")
    if st.get("exit_code") not in (None, 0):
        text += " (exit %s)" % st["exit_code"]
    if reason == "error" and st.get("error"):
        from pmtool import codex_preflight
        text += ': "%s"' % st["error"]
        if st.get("runner") == "codex" and codex_preflight.names_model(
                st["error"], st.get("model_id")):
            text += "; " + codex_preflight.DISCOVER_HINT
    return text


def recover_info(ctx, slug):
    """For ``pm recover``: None if the task has no pm worker, else
    ``{alive, status, pid, run, exit_code, stop_reason, transcript, model,
    runner, run_closed}``."""
    st = refresh(ctx, slug)
    if not st:
        return None
    return {k: st.get(k) for k in ("alive", "status", "pid", "run",
                                   "exit_code", "stop_reason", "transcript",
                                   "model", "runner", "run_closed")}


# ---------------------------------------------------------------- commands

def _read_brief(args):
    if args.brief:
        with open(os.path.expanduser(args.brief), encoding="utf-8") as f:
            text = f.read()
    elif sys.stdin is None or sys.stdin.isatty():
        raise ValueError("no brief: pass --brief FILE or pipe it on stdin")
    else:
        text = sys.stdin.read()
    if not text.strip():
        raise ValueError("the brief is empty")
    return text


def cmd_launch(ctx, args):
    proj = ctx.require_project()
    t = cli._get_task(ctx, args.slug)
    slug = t["slug"]
    if t["status"] == "done":
        raise cli.PMError("task %s is done" % slug)
    if t.get("owner") == "you":
        raise cli.PMError("task %s is owned by you (the user is holding it)"
                          % slug)
    # A squad lead runs workers for its own squad's tasks only, within the
    # squad's max_workers (pmtool/pm_gate.py, lead_worker_refusal).
    lead = _lead_check(ctx, t, args.dry_run)
    if t.get("squad"):
        # As pm squad launch: an archived squad's work waits for a restore.
        from pmtool import squads
        sq = squads.get_squad(ctx.conn, ctx.project, t["squad"])
        if sq and sq["archived"]:
            raise cli.PMError("task %s belongs to squad %s, and %s"
                              % (slug, sq["name"],
                                 squads.archived_text(sq["name"])))
    # The task's routed model (pmtool.routing) unless --model says another;
    # the run records both.
    from pmtool import runs_cli
    routed, route_extra = runs_cli.routed_extra(ctx, t)
    name = args.model or routed["model"] or proj.get("worker_model") or \
        "opus"
    m = model_registry.get(ctx.conn, name)
    instead = None
    if not args.model and not args.runner:
        # A Codex lead can't use a host's sub-agent tool: such a task runs
        # on the lead's own model (pmtool/squad_lead_codex.py).
        from pmtool import squad_lead_codex
        instead = squad_lead_codex.worker_model_for_lead(m)
        if instead:
            name, m = instead, model_registry.get(ctx.conn, instead)
            route_extra = dict(route_extra, lead_model=instead)
    if not m["enabled"]:
        raise cli.PMError("model %r is disabled (pm model enable %s)"
                          % (name, name))
    kind = runner_kind(m, args.runner)
    # The codex template's sandbox (a bad value is refused here, before
    # any worktree, claim or run); None for other runners.
    sandbox = sandbox_setting(m, kind)
    max_turns = args.max_turns if args.max_turns is not None \
        else DEFAULT_MAX_TURNS
    if max_turns < 1:
        raise ValueError("--max-turns must be at least 1")
    # Every runner's time limit (pmtool/codex_preflight.py), checked before
    # anything is made.
    from pmtool import codex_preflight
    max_minutes = codex_preflight.max_minutes(
        m, getattr(args, "max_minutes", None))
    brief = _read_brief(args)

    st = refresh(ctx, slug)
    if st.get("alive"):
        raise cli.PMError("a worker for %s is already running (pid %s); "
                          "stop it with `pm worker stop %s`"
                          % (slug, st["pid"], slug))
    run_list = runs.list_runs(ctx.conn, ctx.project, slug)
    open_runs = [r for r in run_list if r["finished"] is None]
    if open_runs and not args.force and not args.dry_run:
        raise ValueError(
            "task %r has an unfinished run #%d (started %s); finish it with "
            "`pm run finish` or pass --force to abandon it"
            % (slug, open_runs[-1]["run"], open_runs[-1]["started"]))
    n = len(run_list) + 1
    root = gitops.main_worktree(ctx.repo_root())
    base = cli._base_branch(ctx, root)
    branch = t["branch"] or "pm/" + slug
    wt = gitops.worktree_for_branch(root, branch) or \
        worktree_path(ctx.project, slug)
    rdir = run_dir(ctx.project, slug, n)
    brief_file = os.path.join(rdir, "brief.md")
    transcript = os.path.join(rdir, "transcript.log")
    exit_file = os.path.join(rdir, "exit.json")
    extra = {"PM_WORKER_TASK": slug, "PM_WORKER_RUN": str(n),
             "PM_WORKER_BRIEF": brief_file,
             "PM_WORKER_MODEL": m.get("model_id") or m["name"]}
    env, env_set, dropped, has_key = child_env(ctx.conn, m, kind, extra)
    opts = m.get("options") or {}
    fmt = opts.get("format") or (
        {"claude": "stream-json", "codex": "codex-json"}.get(kind, "text")
        if "command" not in opts else "text")
    if fmt not in FORMATS:
        raise ValueError("model %r options.format must be \"stream-json\", "
                         "\"codex-json\" or \"text\"" % m["name"])
    # The runner's executable (argv[0] doesn't depend on the brief).
    argv0 = build(ctx, m, kind, slug, wt, brief_file, brief, max_turns)[0][0]
    exe = shutil.which(argv0)

    # Write the kb_brief event with the run start after spawning the worker.
    from pmtool import kb_brief, squad_type_use
    # The worker text of the task's squad's type, framed (nothing for no
    # squad or a build squad; refused when pm can't use the type), after
    # the knowledge base's brief, so nothing in a type's text can pose as
    # that brief's heading and keep it out.
    type_block, type_info = squad_type_use.for_worker(ctx.conn, ctx.project,
                                                      t, root)
    # The tools the user granted the squad, as its lead gets them; none
    # for a runner whose command line has no tool flags (said in a dry
    # run).
    granted = granted_tools(type_info)
    tools = granted if tools_applied(m, kind) else []

    sizes = {}
    built_brief = None

    def remember_brief(_conn, _project, data):
        nonlocal built_brief
        built_brief = data

    def with_knowledge(log):
        knowledge = "" if kb_brief.HEADING in brief else kb_brief.for_prompt(
            ctx.conn, ctx.project, "worker", task=slug, run=n,
            no_plugins=bool(getattr(ctx.args, "no_plugins", False)), log=log,
            on_brief=remember_brief)
        known = kb_brief.inject(brief, knowledge)
        full = squad_type_use.inject_worker(known, type_block)
        sizes.update(kb=len(known) - len(brief), type=len(full) - len(known))
        return full

    def describe(full, wt):
        type_chars = sizes["type"]
        argv, shown, stdin = build(ctx, m, kind, slug, wt, brief_file, full,
                                   max_turns, tools)
        info = {"slug": slug, "run": n, "model": m["name"], "runner": kind,
                "routed_model": route_extra["routed_model"],
                "routed_by": route_extra["routed_by"],
                "argv": shown, "cwd": wt, "worktree": wt, "branch": branch,
                "base": base, "brief_file": brief_file,
                "transcript": transcript, "stdin": stdin, "env_set": env_set,
                "env_dropped": dropped, "has_key": has_key, "format": fmt,
                "kb_chars": sizes["kb"],
                "type": type_info, "type_chars": type_chars,
                "tools_added": list(tools), "sandbox": sandbox,
                "max_minutes": max_minutes}
        if sandbox is not None:
            from pmtool import codex_sandbox
            warn = codex_sandbox.warning(sandbox, wt)
            if warn:
                info["warning"] = warn
        return argv, shown, stdin, info

    if args.dry_run:
        argv, shown, stdin, info = describe(with_knowledge(False), wt)
        info["dry_run"] = True
        info["exe_found"] = exe is not None
        lines = ["argv: " + shlex.join(shown),
                 "cwd: %s%s" % (wt, "" if os.path.isdir(wt) else
                                " (would be created: %s from %s)"
                                % (branch, base)),
                 "stdin: " + ("the brief file" if stdin == "brief"
                              else "/dev/null"),
                 "env set (names only): " + " ".join(env_set),
                 "brief: %s" % brief_file, "transcript: %s" % transcript]
        if dropped:
            lines.append("env dropped: " + ", ".join(dropped))
        if not has_key:
            lines.append("note: no API key for model %s (pm model set-key "
                         "%s%s)" % (m["name"], m["name"],
                                    ", or set " + m["api_key_env"]
                                    if m.get("api_key_env") else ""))
        if exe is None:
            lines.append("note: runner executable %r not found" % argv0)
        lines.extend(launch_sandbox_lines(m, kind, sandbox, wt))
        lines.append("time limit: %s (--max-minutes)"
                     % codex_preflight.minutes_text(max_minutes))
        if type_info:
            lines.append("squad type: %s; %s" % (
                type_info["name"], "adds %d characters to the brief"
                % info["type_chars"] if info["type_chars"] else
                "adds nothing to the brief"))
            line = tools_line(t["squad"], type_info, granted, tools, kind)
            if line:
                lines.append(line)
        return info, "\n".join(lines)
    from pmtool import model_slots  # a model's own slots: refused when full
    # Saved job runs hold slots too: settle the ones that ended first.
    from pmtool import skill_runtime
    skill_runtime.reconcile(ctx.conn, ctx.project)
    model_slots.check(ctx.conn, ctx.project, m["name"], slug)
    # The real launch resolves it again through the agent guard: a
    # default-named claude or codex is not started from a temp home or a
    # worktree's code (pmtool/agent_guard.py).
    from pmtool import agent_guard
    exe = agent_guard.which(argv0, explicit_var(m, kind))
    if lead is not None and not lead.get("squad"):
        # A lead with no PM_SQUAD never starts a worker; refused here,
        # after the agent guard, so its refusal of an agent's own
        # PM_ALLOW_REAL_AGENT=1 is the one said (_lead_check).
        from pmtool import pm_gate
        raise cli.PMError(pm_gate.lead_worker_refusal(lead, slug,
                                                      t.get("squad")))
    if exe is None:
        raise cli.PMError("runner executable %r not found on PATH (model "
                          "%s, runner %s)" % (argv0, m["name"], kind))
    if codex_preflight.needs_login_check(m, kind, has_key):
        # Not logged in: refused before any claim, worktree or run.
        codex_preflight.check_login(m, exe, env)
    if sandbox is not None:
        # Said first, before anything is made: a sandboxed codex worker
        # can't commit (pmtool/codex_sandbox.py).
        from pmtool import codex_sandbox
        warn = codex_sandbox.warning(sandbox, wt)
        if warn:
            print("pm: warning: " + warn, file=sys.stderr, flush=True)
    # The "starting" claim (pmtool.launch_claim): of two launches at once,
    # one goes on to the worktree, the brief and the spawn; the other is
    # refused here, before it creates or logs anything.
    from pmtool import launch_claim

    def still_free(conn):
        now = runs.list_runs(conn, ctx.project, slug)
        if len(now) != len(run_list):
            return ("a worker for %s was launched by another pm process "
                    "meanwhile (run #%d); nothing was started. Check `pm "
                    "worker ps`" % (slug, now[-1]["run"]))
        # This check and the reservation in the claim share a write
        # transaction. The claim holds the slot while the runner starts.
        model_slots.check(conn, ctx.project, m["name"], slug)
        if lead is not None:
            return lead_slots_refusal(conn, ctx.project, lead, slug, m, fmt)
        return None
    with launch_claim.held(ctx.conn, ctx.project, "worker", slug,
                           still_free, model=m["name"]):
        # Plugin vetoes (before_run_start hooks), as for `pm run start`.
        from types import SimpleNamespace
        from pmtool.plugins import boot
        boot.before_run_start(ctx, t, SimpleNamespace(
            model=m["name"], note=args.note, force=args.force))

        made = gitops.ensure_worktree(root, branch, wt, base)
        wt = made["path"]
        full = with_knowledge(True)
        argv, shown, stdin, info = describe(full, wt)
        os.makedirs(rdir, exist_ok=True)
        with open(brief_file, "w", encoding="utf-8") as f:
            f.write(full)
        start_head = gitops.run_git(wt, "rev-parse", "HEAD")
        from pmtool import worker_complete
        finish = [sys.executable, "-I", worker_complete.__file__, ctx.project,
                  slug, str(n), paths.state_dir(), str(db.db_path()),
                  os.path.expanduser("~")]
        wrap = [sys.executable, "-I", WRAP, "--finish", json.dumps(finish),
                "--deadline",
                str(codex_preflight.deadline_seconds(max_minutes)),
                exit_file,
                brief_file if stdin == "brief" else "-", "--",
                exe] + argv[1:]
        try:
            pid = sr._spawn(wrap, wt, transcript, transcript, env)
        finally:
            env = None
        db.update_task(ctx.conn, ctx.project, slug, status="in_progress",
                       owner="worker", branch=branch)
        rec = {"runner": kind, "pid": pid, "transcript": transcript,
               "brief_file": brief_file, "worktree": wt, "format": fmt,
               "argv": shown, "env_set": env_set}
        rec.update(route_extra)
        if lead is not None and lead.get("squad"):
            # Counted against its lead's cost cap (pmtool/lead_cost_cap.py).
            rec["lead_squad"] = lead["squad"]
        with db.write_tx(ctx.conn):
            started = runs.start_run(
                ctx.conn, ctx.project, slug, model=m["name"],
                note=args.note, force=args.force, extra=rec,
                default_note="pm worker launch (%s)" % kind)
            if built_brief is not None:
                kb_brief.log_brief(ctx.conn, ctx.project, built_brief)
            st = {"slug": slug, "run": started["run"], "model": m["name"],
                  "runner": kind, "pid": pid, "status": "running",
                  "started": db.now(), "transcript": transcript,
                  "brief_file": brief_file, "exit_file": exit_file,
                  "worktree": wt, "branch": branch, "start_head": start_head,
                  "argv": shown,
                  "env_set": env_set, "format": fmt, "max_turns": max_turns,
                  "max_minutes": max_minutes,
                  "model_id": m.get("model_id") or ""}
            write_state(ctx.project, slug, st)
        info.update(pid=pid, run=started["run"],
                    created_worktree=made["created_worktree"],
                    created_branch=made["created_branch"])
        text = ("launched worker %s on %s: pid %d, run #%d, runner %s\n"
                "  worktree: %s\n  transcript: %s"
                % (slug, m["name"], pid, started["run"], kind, wt,
                   transcript))
        if instead:
            info["lead_model"] = instead
            text += ("\n  on your own model %s: its routed model %s runs "
                     "only through a host's sub-agent tool"
                     % (instead, route_extra.get("routed_model")))
        if sandbox is not None:
            from pmtool import codex_sandbox
            shown_lines = codex_sandbox.lines(sandbox) if \
                sandbox == codex_sandbox.DEFAULT else ["sandbox: " + sandbox]
            text += "".join("\n  " + x for x in shown_lines)
        return info, text


def _lead_check(ctx, t, dry_run=False):
    """For a squad lead (:func:`pmtool.hosts.detect`): refuse a task
    outside its squad, or a launch past the squad's ``max_workers``
    (:func:`pmtool.pm_gate.lead_worker_refusal`); returns the lead's actor
    (checked again under the launch claim), or None for anyone else.

    A lead with no ``PM_SQUAD`` is refused by a dry run here, and by a
    real launch in :func:`cmd_launch` just after the agent guard
    (``agent_guard.which``): the guard's refusal of an agent that set
    ``PM_ALLOW_REAL_AGENT=1`` itself must not be pre-empted."""
    from pmtool import hosts, pm_gate
    if hosts.role_of() != "lead":
        return None
    actor = hosts.detect()
    if not actor.get("squad") and not dry_run:
        return actor
    why = pm_gate.lead_worker_refusal(actor, t["slug"], t.get("squad"))
    if why is None and not dry_run:
        why = lead_slots_refusal(ctx.conn, ctx.project, actor, t["slug"])
    if why:
        raise cli.PMError(why)
    return actor


def lead_slots_refusal(conn, project, actor, slug, m=None, fmt=None):
    """:func:`pmtool.pm_gate.lead_worker_refusal` with the lead's squad's
    open runs (other than ``slug``'s) and its ``max_workers``, then a
    Codex lead's cost cap (:func:`pmtool.lead_cost_cap.worker_refusal`:
    spent; with the worker's registry row ``m`` and log format ``fmt``, a
    worker whose cost pm can't count)."""
    from pmtool import lead_cost_cap, model_slots, pm_gate, squads
    sq = squads.get_squad(conn, project, actor["squad"])
    if sq is None:
        return None
    busy = [r["slug"] for r in model_slots.open_runs(conn, project)
            if r.get("squad") == sq["name"] and r["slug"] != slug]
    why = pm_gate.lead_worker_refusal(actor, slug, sq["name"], busy,
                                      sq["max_workers"])
    if why is None and actor.get("role") == "lead":
        why = lead_cost_cap.worker_refusal(conn, project, sq["name"], slug,
                                           m, fmt)
    return why


def sandbox_setting(m, kind):
    """Model ``m``'s codex sandbox (pmtool/codex_sandbox.py) when ``kind``
    is ``codex`` and its template is used, else None. ValueError for a bad
    ``options.sandbox`` on a codex model."""
    if kind != "codex":
        return None
    from pmtool import codex_sandbox
    value = codex_sandbox.setting(m)  # refused even under options.command
    return None if (m.get("options") or {}).get("command") is not None \
        else value


def launch_sandbox_lines(m, kind, sandbox, wt):
    """The dry run's lines about the codex runner: its sandbox, and that
    --max-turns has no codex flag."""
    if kind != "codex":
        return []
    from pmtool import codex_sandbox
    if sandbox is None:
        return ["note: options.command replaces the codex command line; "
                "options.sandbox is not applied"]
    return codex_sandbox.lines(sandbox, wt) + [
        "note: --max-turns does not apply to the codex runner"]


def tools_line(squad, type_info, granted, tools, kind):
    """The dry run's line about the tools the squad's type asks for, or
    None when it asks for none."""
    g = (type_info or {}).get("grants") or {}
    if not g.get("needed"):
        return None
    if tools:
        return ("tools you granted squad %s add %s"
                % (squad, ", ".join(tools)))
    if granted:
        return ("tools you granted squad %s (%s) are not added: runner %s's "
                "command line has no tool flags" % (squad, ", ".join(granted),
                                                    kind))
    cmds = " and ".join("`pm squad grant %s %s`" % (squad, x)
                        for x in g["missing"])
    return ("the type of squad %s asks for %s access, not granted: the worker "
            "runs without it (%s, run by you in a terminal, grants it)"
            % (squad, ", ".join(g["missing"]), cmds))


ROW_KEYS = ("slug", "run", "model", "runner", "status", "pid", "alive",
            "exit_code", "signal", "stop_reason", "started", "ended",
            "worktree", "branch", "transcript", "brief_file", "format",
            "run_closed", "max_minutes", "error")


def _row(ctx, slug):
    st = refresh(ctx, slug)
    row = {k: st.get(k) for k in ROW_KEYS}
    row["alive"] = bool(st.get("alive"))
    row["liveness"] = st.get("liveness") or "checked"
    totals = _totals(st)
    row["turns"] = totals["turns"] if totals else None
    row["cost_usd"] = totals["cost_usd"] if totals else None
    row["tokens"] = None
    if totals is None and st.get("runner") == "codex":
        # codex exec --json records tokens, no cost (pmtool/run_usage.py).
        from pmtool import run_usage
        usage = run_usage.scan(st.get("transcript"))
        if usage:
            row["tokens"] = run_usage.describe(ctx.conn, usage,
                                               st.get("model"))
            row["cost_usd"] = row["tokens"]["cost_usd"]
    return row


def fmt_row(r):
    bits = [r["status"], "run #%s" % r["run"], r["model"], r["runner"]]
    if r["pid"] and r.get("liveness") == "unknown":
        bits.append("pid %s unknown (ps failed; kept as running, checked "
                    "again next time)" % r["pid"])
    elif r["pid"]:
        bits.append("pid %s %s" % (r["pid"], "alive" if r["alive"]
                                   else "dead"))
    if r["exit_code"] is not None:
        bits.append("exit %s" % r["exit_code"])
    line = "%s  (%s)" % (r["slug"], "; ".join(str(b) for b in bits))
    if r["stop_reason"]:
        line += "\n  %s" % STOP_TEXT.get(r["stop_reason"], r["stop_reason"])
        if r["stop_reason"] == "time_limit" and r.get("max_minutes"):
            from pmtool import codex_preflight
            line += " (%s)" % codex_preflight.minutes_text(r["max_minutes"])
        if r.get("error"):  # the runner's words: quoted for an agent
            from pmtool import ref_fence
            line += ": " + ref_fence.quote(r["error"], 200, plain='"%s"')
    if r["turns"] is not None:
        line += "\n  session: %s turns, $%s" % (r["turns"], r["cost_usd"])
    if r.get("tokens"):
        line += "\n  %s" % r["tokens"]["text"]
    line += "\n  transcript: %s" % r["transcript"]
    return line


def _slugs(project):
    try:
        names = os.listdir(worker_dir(project))
    except OSError:
        return []
    return sorted(n[:-5] for n in names if n.endswith(".json"))


def cmd_ps(ctx, args):
    ctx.require_project()
    rows = [_row(ctx, s) for s in _slugs(ctx.project)]
    rows = [r for r in rows if r["slug"]]
    text = "\n".join(fmt_row(r) for r in rows) or "no workers"
    return {"project": ctx.project, "workers": rows}, text


def _require_state(ctx, slug):
    ctx.require_project()
    slug = cli._get_task(ctx, slug)["slug"]
    st = refresh(ctx, slug)
    if not st:
        raise cli.PMError("task %s has no pm worker (pm worker launch %s)"
                          % (slug, slug))
    return slug, st


def cmd_stop(ctx, args):
    slug, st = _require_state(ctx, args.slug)
    from pmtool import hosts, pm_gate
    if hosts.role_of() == "lead":  # its own squad's workers only
        why = pm_gate.lead_worker_refusal(
            hosts.detect(), slug, db.get_task(ctx.conn, ctx.project,
                                              slug).get("squad"),
            command="pm worker stop")
        if why:
            raise cli.PMError(why)
    pid = st.get("pid")
    out = {"slug": slug, "pid": pid, "run": st.get("run"), "signals": []}
    if st.get("alive"):
        if st.get("liveness") == "unknown":
            # Never signal a group whose command line wasn't read.
            raise cli.PMError(BUSY_TEXT % (slug, pid))
        with db.write_tx(ctx.conn):
            ended = bool(_exit_info(st))
            if not ended:
                st["stopped"] = True
                _save(ctx, slug, st)
        if ended:
            st = refresh(ctx, slug)
    if not st.get("alive"):
        out.update(was_running=False, status=st.get("status"),
                   stop_reason=st.get("stop_reason"))
        return out, "worker %s was not running (%s)" % (slug, st["status"])
    gone, out["signals"] = sr.terminate(pid, kill=os.killpg)
    if not gone:
        raise cli.PMError("worker pid %s did not exit after %s"
                          % (pid, ", ".join(out["signals"])))
    ex = _exit_info(st)
    st.update({"status": "failed", "stop_reason": "stopped",
               "exit_code": ex.get("returncode"), "signal": ex.get("signal"),
               "ended": ex.get("ended") or db.now(), "alive": False})
    st["run_closed"] = _close_run(ctx, slug, st, "abandoned")
    _save(ctx, slug, st)
    out.update(was_running=True, status="failed", stop_reason="stopped",
               exit_code=st["exit_code"], run_closed=st["run_closed"])
    return out, "stopped worker %s (pid %s, %s)%s" % (
        slug, pid, " then ".join(out["signals"]),
        "; run #%s abandoned" % st["run_closed"] if st["run_closed"]
        else "")


def _redact(conn, model, lines):
    try:
        key = model_registry.resolve_key(conn, model) if model else None
    except (KeyError, OSError, ValueError):
        key = None
    if not key:
        return lines
    return [secrets_store.redact(x, key) for x in lines]


def cmd_logs(ctx, args):
    slug, st = _require_state(ctx, args.slug)
    log = st.get("transcript")
    if not log or not os.path.exists(log):
        raise cli.PMError("no transcript for worker %s yet" % slug)
    if args.lines < 1:
        raise ValueError("--lines must be at least 1")
    raw = sr._tail_lines(log)
    lines = raw
    if not args.raw and st.get("format") == "stream-json":
        lines = sr.summarize(raw) or raw
    elif not args.raw and st.get("format") == "codex-json":
        from pmtool import codex_preflight
        lines = codex_preflight.summarize(raw) or raw
    # Masked as one text before the last N are taken (a key block may
    # cross that cut, or the start of the tail read).
    lines = transcript_mask.mask_lines(
        _redact(ctx.conn, st.get("model"), lines),
        transcript_mask.model_keys(ctx.conn))[-args.lines:]
    from pmtool import ref_fence  # the worker's words: fenced for an agent
    return ({"slug": slug, "run": st.get("run"), "transcript": log,
             "raw": bool(args.raw), "lines": lines},
            ref_fence.block("Worker %s's transcript, last %d line(s)"
                            % (slug, len(lines)), "\n".join(lines),
                            "what the worker and its tools wrote")
            if lines else "(transcript is empty)")
