"""The PM-only commands, in one table the dispatcher consults
(``cli._main`` calls :func:`check` before every command; design in
``docs/hosts.md``, "Who may run what").

:data:`PM_ONLY` maps a command's handler (``module.function``, so it holds
whatever builds the parser) to a rule: who besides the PM session may run
it. :func:`check` also records the host session's heartbeat
(:func:`pmtool.hosts.touch`) and prints a demotion notice the session
hasn't seen. It never refuses the user (no agent marker), and with hosts
off (:func:`pmtool.hosts.active`: a test or temp database; never pm's real
one, whatever ``PM_HOSTS`` says) it does nothing at all.

``--force-pm`` (:func:`take_force_flag`, stripped from argv before the
parser sees it) lets a host session that is not the PM run a PM-only
command anyway, when the user's instruction allows it; it is logged
(``pm_force``). It does nothing for pm's own agents (leads, workers, the
request assistant) nor for a host's sub-agent (``PM_PARENT_SESSION``, or
a host's marker in ``hosts.SUBAGENT_MARKERS``, empty today; it runs what a
worker may): no user is there to allow it. Standard library only.
"""

from pmtool import hosts

FORCE_FLAG = "--force-pm"

SKILL_CLI = "pmtool.skill_cli."
SKILL_RUN_CMD = "pmtool.skill_run_cmd."
SKILL_SCHEDULE_CMD = "pmtool.skill_schedule_cmd."
SKILL_DRAFT_CMD = "pmtool.skill_draft_cmd."
SKILL_MARKERS = hosts.SKILL_MARKERS
TUI_HANDLER = "pmtool.tui_cli.cmd_tui"
USER_ONLY_TEXT = "Only you can change saved jobs."
TUI_USER_ONLY_TEXT = "Only you can run pm tui."
SOURCE_TRY_ONLY_TEXT = "Only you can try sources."
SOURCE_APPROVE_ONLY_TEXT = "The writer proposes; the PM approves."
SOURCE_SECRET_ONLY_TEXT = "Only you can manage source secrets."
SOURCE_PM_ONLY_TEXT = "Changing sources is for the PM or you."
_USER_ONLY_REFUSALS = {
    prefix + "cmd_" + command: message
    for prefix, commands, message in (
        (SKILL_CLI, ("add", "edit", "copy", "delete"), USER_ONLY_TEXT),
        (SKILL_RUN_CMD, ("run", "stop", "answer", "undo"), USER_ONLY_TEXT),
        (SKILL_SCHEDULE_CMD, ("set", "pause", "resume", "skip_next", "run_now",
                              "remove", "pause_all", "resume_all", "limit", "tick",
                              "install", "stop", "start", "uninstall"), USER_ONLY_TEXT),
        # A draft from your words: starting its assistant, answering it,
        # saving it as a job, stopping, retrying or discarding it.
        (SKILL_DRAFT_CMD, ("start", "answer", "save", "cancel", "retry",
                           "discard"), USER_ONLY_TEXT))
    for command in commands
}
_USER_ONLY_REFUSALS[TUI_HANDLER] = TUI_USER_ONLY_TEXT
_USER_ONLY_REFUSALS["pmtool.source_cli.cmd_try"] = SOURCE_TRY_ONLY_TEXT
_USER_ONLY_REFUSALS["pmtool.source_tools_cmd.cmd_secret"] = SOURCE_SECRET_ONLY_TEXT
USER_ONLY = frozenset(_USER_ONLY_REFUSALS)
USER_ONLY_TEXTS = tuple(dict.fromkeys(_USER_ONLY_REFUSALS.values()))
SOURCE_ASSISTANT_DENIED = frozenset({"propose", "approve", "secret", "try"})
SOURCE_ASSISTANT_TEXT = ("The request assistant files source-writing tasks. "
                      "The writer proposes, the PM reviews, and you enter secrets in a terminal.")
FIXED_REFUSALS = (*USER_ONLY_TEXTS, SOURCE_PM_ONLY_TEXT, SOURCE_APPROVE_ONLY_TEXT,
                  SOURCE_ASSISTANT_TEXT)
SKILL_INACTIVE = "This saved job run is no longer accepting commands."
# Delegated roles a saved job run must not carry along with its markers.
SKILL_CONFLICTS = ("PM_WORKER_TASK", "PM_REQUEST", hosts.ROADMAP_ENV,
                   hosts.INSIGHTS_ENV, hosts.SQUAD_ENV, hosts.PARENT_ENV,
                   hosts.DRAFT_ENV)


PM = "pm"                  # the PM session only
SOURCE_PM = "source-pm"    # an existing PM role, no implicit claim or override
PM_OR_LEAD = "pm-or-lead"  # also squad leads (for their own squad's work)
MERGE = "merge"            # leads: only --into squad/<their squad>

# handler -> (rule, the command as people type it, only when ...): "only
# when" names an option that must be given, or with "!" one that must not.
PM_ONLY = {
    "pmtool.source_cli.cmd_approve": (SOURCE_PM, "pm source approve", None),
    "pmtool.source_cli.cmd_add_folder": (SOURCE_PM, "pm source add-folder", None),
    "pmtool.source_cli.cmd_pause": (SOURCE_PM, "pm source pause", None),
    "pmtool.source_cli.cmd_resume": (SOURCE_PM, "pm source resume", None),
    "pmtool.source_cli.cmd_remove": (SOURCE_PM, "pm source remove", None),
    "pmtool.cli.cmd_merge": (MERGE, "pm merge", None),
    "pmtool.squad_merge.cmd_integrate": (PM, "pm squad integrate", None),
    "pmtool.cli.cmd_sprint_start": (PM, "pm sprint start", None),
    "pmtool.sprint_update_cli.cmd_sprint_close": (PM, "pm sprint close",
                                                None),
    "pmtool.squad_runtime.cmd_launch": (PM, "pm squad launch", None),
    "pmtool.squad_runtime.cmd_resume": (PM, "pm squad resume", None),
    "pmtool.squad_runtime.cmd_stop": (PM, "pm squad stop", None),
    "pmtool.request_cli.cmd_reply": (PM, "pm request reply", None),
    "pmtool.request_cli.cmd_ack": (PM, "pm request ack", None),
    "pmtool.request_cli.cmd_close": (PM, "pm request close", None),
    "pmtool.runs_cli.cmd_run_start": (PM_OR_LEAD, "pm run start", None),
    "pmtool.runs_cli.cmd_run_finish": (PM_OR_LEAD, "pm run finish", None),
    "pmtool.worker_runtime.cmd_launch": (PM_OR_LEAD, "pm worker launch",
                                         None),
    "pmtool.worker_runtime.cmd_stop": (PM_OR_LEAD, "pm worker stop", None),
    "pmtool.cli.cmd_recover": (PM_OR_LEAD, "pm recover --apply", "apply"),
    # A question to the user in Needs you (docs/needs-you.md).
    "pmtool.needs_ask_cli.cmd_ask": (PM_OR_LEAD, "pm task ask", None),
    # Routing rules are project settings: the user or the PM.
    "pmtool.route_cli.cmd_route": (PM, "pm route rule add/update/remove/"
                                       "move", "rule_write"),
    # Registering Codex's models changes where tasks can go: like a rule.
    "pmtool.model_discover_cli.cmd_discover": (
        PM, "pm model discover codex --register", "register"),
    # Approved roadmap goals become sprints: the PM's (docs/roadmap.md).
    "pmtool.roadmap_cli.cmd_planned": (PM, "pm roadmap planned", None),
    "pmtool.roadmap_cli.cmd_ack": (PM, "pm roadmap ack", None),
    # Why worker slots stay free (pmtool/idle_slots.py).
    "pmtool.slots_hold_cli.cmd_hold": (PM, "pm pm hold", None),
    # Moving the install to a new version is the user's (docs/releasing.md);
    # the PM runs it only when the user asks. --check only reads.
    "pmtool.update_cli.cmd_update": (PM, "pm update", "!check"),
    "pmtool.stale_run_cli.cmd_alive": (PM_OR_LEAD, "pm run alive", None),
    # Worker slots per model are project settings (pmtool/model_slots.py);
    # listing them (no count given) is for anyone.
    "pmtool.model_slots_cli.cmd_slots": (PM, "pm project slots MODEL N|-",
                                         "count"),
}

# PM-only commands that belong to no project: `pm update` moves the install
# every project on this computer shares. Where pm finds no project to check
# the role in (a folder that is no project, or a project with no row), a
# host session may run one only if it is the PM of some project here
# (:func:`_outside_a_project`); elsewhere a missing project lets a command
# through, to report it itself.
INSTALL_WIDE = ("pmtool.update_cli.cmd_update",)

# The roadmap's product owner run (``PM_ROADMAP``, docs/roadmap.md) only
# proposes: it may read the board and run ``pm roadmap`` (whose commands
# check the rest: say, ask, item add|update; never approve or plan), and
# nothing else, so it never creates sprints or tasks. Checked whether or
# not hosts are on.
OWNER_PREFIX = "pmtool.roadmap_cli."
OWNER_READS = (  # handler names: tests/test_roadmap.py names each command
    "pmtool.milestone_cli.cmd_status",          # pm status
    "pmtool.cli.cmd_orient", "pmtool.cli.cmd_next", "pmtool.cli.cmd_log",
    "pmtool.cli.cmd_project_show", "pmtool.cli.cmd_project_list",
    "pmtool.cli.cmd_task_list",
    "pmtool.comment_cli.cmd_task_show",         # pm task show
    "pmtool.milestone_cli.cmd_sprint_list",     # pm sprint list
    "pmtool.sprint_update_cli.cmd_sprint_show",  # pm sprint show
    "pmtool.milestone_cli.cmd_list", "pmtool.milestone_cli.cmd_show",
    "pmtool.kb_cli.cmd_list", "pmtool.kb_cli.cmd_show",
    "pmtool.kb_cli.cmd_search", "pmtool.kb_cli.cmd_brief",
    SKILL_CLI + "cmd_list", SKILL_CLI + "cmd_show",
    SKILL_RUN_CMD + "cmd_history", SKILL_RUN_CMD + "cmd_result",
    SKILL_SCHEDULE_CMD + "cmd_show", SKILL_SCHEDULE_CMD + "cmd_history",
    SKILL_SCHEDULE_CMD + "cmd_status",
    "pmtool.source_cli.cmd_list", "pmtool.source_cli.cmd_status", "pmtool.source_cli.cmd_show",
    "pmtool.hosts_cli.cmd_pm_status",
)

# The Insights analyst run (``PM_INSIGHTS``, docs/insights-store.md) only
# writes insights into its own run: it may read the project and run the
# Insights store's commands (pmtool.insights_store_cmd, whose commands
# check the rest: add, say, done for the analyst; never a reaction), and
# nothing else, so it never files, changes or approves anything. Checked
# whether or not hosts are on. insights-analyst-run may widen the reads.
ANALYST_PREFIX = "pmtool.insights_store_cmd."
ANALYST_READS = OWNER_READS + (  # tests/test_insights_store.py names them
    "pmtool.insights_cli.cmd_insights",         # pm insights (findings)
    "pmtool.stats_cli.cmd_stats",               # pm stats
    "pmtool.triage_cli.cmd_list",               # pm triage list
    # pm insights answer: the session pm started for a question answers it
    # (insights-dialogue; the command checks the question is its own).
    "pmtool.insights_ask_cmd.cmd_answer",
)

# The assistant that writes a saved job draft (``PM_SKILL_DRAFT``,
# docs/skill-board.md, "Draft a saved job from words") only proposes: it
# may read its draft and the saved jobs and record questions or a draft
# (pmtool.skill_draft checks it is that draft's run), and nothing else, so
# it never saves, runs or changes a job, files tasks or starts anything.
# Checked whether or not hosts are on.
DRAFTER_COMMANDS = (  # tests/test_skill_draft.py names each command
    SKILL_DRAFT_CMD + "cmd_show", SKILL_DRAFT_CMD + "cmd_ask",
    SKILL_DRAFT_CMD + "cmd_propose",
    SKILL_CLI + "cmd_list", SKILL_CLI + "cmd_show",
)

# Commands that never touch the database for the heartbeat: `pm home`
# must run while a home migration is unfinished.
NO_HEARTBEAT = ("pmtool.home_cli.",)
# `pm pm claim`: its own answer replaces a pending demotion notice.
CLAIM = "pmtool.hosts_cli.cmd_pm_claim"


class Refused(ValueError):
    """A PM-only command refused for this session (exit 2, as any
    ValueError)."""


def take_force_flag(argv):
    """``(argv without --force-pm, given)``: only tokens before a ``--``
    separator count, so a text argument after one is left alone."""
    out, given, literal = [], False, False
    for a in argv:
        if not literal and a == "--":
            literal = True
        elif not literal and a == FORCE_FLAG:
            given = True
            continue
        out.append(a)
    return out, given


def pm_only_text():
    """Every PM-only command as people type it, from :data:`PM_ONLY`."""
    return ", ".join(spec[1] for spec in PM_ONLY.values())


def handler_name(func):
    """``module.function`` for a command's handler, the key of every table
    of handlers (:data:`PM_ONLY`, the owner's and analyst's reads,
    ``cli._READS``, ``needs_pm``, ``squad_reach``). The module is the one
    pm's package names, however pm was started: a pmtool file loaded under
    another name (``__main__`` for ``python3 -m pmtool.cli``, or ``cli``
    with pmtool/ on sys.path) is named by where it is (:func:`_module_of`),
    so no way of starting pm can step around the gate."""
    module = getattr(func, "__module__", None) or "?"
    if module != "pmtool" and not module.startswith("pmtool."):
        module = _module_of(func) or module
    return "%s.%s" % (module, getattr(func, "__name__", "?"))


def _module_of(func):
    """The ``pmtool.*`` name of the file that defines ``func``, or None when
    it is not one of pm's own files (a plugin's handler keeps its name)."""
    import inspect
    import os
    try:
        path = os.path.realpath(inspect.unwrap(func).__code__.co_filename)
        root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    except (AttributeError, TypeError, ValueError, OSError):
        return None
    rel = os.path.relpath(path, root)
    if not rel.endswith(".py") or rel.startswith(os.pardir) or \
            not rel.startswith("pmtool" + os.sep):
        return None
    parts = rel[:-3].split(os.sep)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def rule_for(args):
    """``(rule, command)`` when ``args`` is a PM-only command as given
    (a dry run, ``pm recover`` without ``--apply`` or ``pm update
    --check`` is not), else None."""
    spec = PM_ONLY.get(handler_name(getattr(args, "func", None)))
    if spec is None:
        return None
    rule, command, only_when = spec
    if getattr(args, "dry_run", False):
        return None
    if only_when and only_when.startswith("!"):
        if getattr(args, only_when[1:], False):
            return None
    elif only_when and not getattr(args, only_when, False):
        return None
    return rule, command


def _project(ctx):
    try:
        return ctx.project
    except Exception:
        return None


def _known(ctx, project):
    """Has ``project`` a row (a plain folder's own name may not)?"""
    return ctx.conn.execute("SELECT 1 FROM projects WHERE name = ?",
                            (project,)).fetchone() is not None


def fixed_pm_refusal(rule, command):
    """The wording for PM-only rules that use a fixed refusal."""
    if rule != SOURCE_PM:
        return None
    if command == "pm source approve":
        return SOURCE_APPROVE_ONLY_TEXT
    return SOURCE_PM_ONLY_TEXT


def check(ctx, args, force=False, environ=None):
    """Before a command runs: the heartbeat, a demotion notice, and the
    PM-only gate. Raises :class:`Refused`; anything else that goes wrong
    here lets the command run (it must not stop work)."""
    role = hosts.role_of(environ)
    if role == "assistant" and getattr(args, "source_cmd", None) in SOURCE_ASSISTANT_DENIED:
        raise Refused(SOURCE_ASSISTANT_TEXT)
    rule = rule_for(args)
    if rule and rule[0] == SOURCE_PM:
        refusal = fixed_pm_refusal(*rule)
        if force:
            raise Refused(refusal)
        return require_source_pm(ctx.conn, refusal=refusal, environ=environ)
    if force and rule is None:
        raise Refused("%s only applies to PM-only commands (%s)"
                      % (FORCE_FLAG, pm_only_text()))
    name = handler_name(getattr(args, "func", None))
    if role == "skill":
        # cli.main hands a saved job run to its own gate before the parser
        # (check_skill); one that got here anyway gets nothing.
        raise Refused(SKILL_INACTIVE)
    if name in USER_ONLY and role != "user":
        raise Refused(_USER_ONLY_REFUSALS[name])
    if role == "user":
        return None  # the user is never recorded, never refused
    if role == "owner":
        return _owner(args, rule)
    if role == "analyst":
        return _analyst(args, rule)
    if role == "drafter":
        return _drafter(args, rule)
    if not hosts.active(environ):
        return None
    # Only now the session ids: checking one compiles the masker's
    # patterns, which a test or temp database (hosts off) never needs.
    actor = hosts.detect(environ)
    if hosts.ignored_off(environ):
        hosts.warn("%s=0 is ignored: this is pm's real database, where the "
                   "PM role is always enforced" % hosts.ENABLE_ENV)
    try:
        return _check(ctx, args, rule, actor, force)
    except Refused:
        raise
    except Exception as e:  # a broken gate must not stop work
        hosts.warn("couldn't check the PM role (%s: %s); running the command"
                   " anyway" % (type(e).__name__, e))
        return None


def require_source_pm(conn, *, project=None, refusal=SOURCE_PM_ONLY_TEXT, environ=None):
    """Require a current PM role or the user, with no implicit claim or override."""
    role = hosts.role_of(environ)
    if role == "user":
        return "user"
    if role == "host" and not hosts.names_parent(environ):
        actor = hosts.detect(environ)
        if actor["session"]:
            if project is not None:
                holder = hosts.get_role(conn, project)
                if holder and (holder["host"], holder["session"]) == (actor["host"], actor["session"]):
                    return "pm"
            elif conn.execute("SELECT 1 FROM pm_roles WHERE host = ? AND session_id = ?",
                              (actor["host"], actor["session"])).fetchone():
                return "pm"
    raise Refused(refusal)


def check_skill(environ=None):
    """``(run, segment, token)`` from a saved job run's markers, or
    :class:`Refused` (:data:`SKILL_INACTIVE`): incomplete markers, no
    ``PM_AGENT=1``, a delegated role beside them, a malformed run id,
    segment or token. Called by :mod:`pmtool.skill_commands` before it
    opens the database; the token itself is checked there, against the
    run's stored digest. These checks catch mistakes in an ordinary pm
    call (docs/skill-board.md, section 4); they are not a security
    boundary against the account that runs the model."""
    import os
    import re
    env = os.environ if environ is None else environ
    values = [env.get(name) for name in SKILL_MARKERS]
    if any(v is None for v in values) or env.get("PM_AGENT") != "1" or \
            any(env.get(name) for name in SKILL_CONFLICTS):
        raise Refused(SKILL_INACTIVE)
    run, segment, token = values
    if not re.fullmatch(r"[1-9][0-9]{0,17}", run) or \
            segment not in ("1", "2") or \
            not re.fullmatch(r"[0-9a-f]{64}", token):
        raise Refused(SKILL_INACTIVE)
    return int(run), int(segment), token


def _check(ctx, args, rule, actor, force):
    name = handler_name(getattr(args, "func", None))
    if actor["role"] == "host" and actor.get("parent") and \
            not name.startswith(NO_HEARTBEAT):
        # PM_PARENT_SESSION: a sub-agent acts for a recorded session; a
        # host's marker (hosts.SUBAGENT_MARKERS): for the session whose id
        # it shares.
        project = _project(ctx)
        # Where pm finds no project for an install-wide command there is
        # no record to check the parent in: _outside_a_project decides.
        if project and not (name in INSTALL_WIDE and
                            not _known(ctx, project)):
            actor = hosts.resolve(ctx.conn, project, actor)
            if actor.get("parent_error"):
                hosts.warn("%s is ignored: %s; this session counts as "
                           "itself" % (hosts.PARENT_ENV,
                                       actor["parent_error"]))
    if actor["role"] in ("host", "subagent") and \
            not name.startswith(NO_HEARTBEAT):
        project = _project(ctx)
        if project:
            notice = hosts.touch(ctx.conn, project, actor)
            if notice and name != CLAIM:
                # `pm pm claim` says itself where the session stands (won,
                # or refused and why): a notice before it would contradict
                # a claim it wins.
                hosts.warn(hosts.fmt_notice(project, notice))
    if rule is None:
        return None
    rule, command = rule
    if actor["role"] != "host":
        return _delegate(args, rule, command, actor)
    project = _project(ctx)
    if not project or not _known(ctx, project):
        if name in INSTALL_WIDE:
            return _outside_a_project(ctx, args, rule, command, actor, force)
        return None  # nothing to coordinate (the command reports it)
    role = hosts.get_role(ctx.conn, project)
    if role and role["host"] == actor["host"] and \
            role["session"] == actor["session"]:
        return "pm"
    if not actor["session"]:
        if role is None:
            return None  # anonymous, and nobody is the PM: as before
        reason = ("this %s session has no session id (%s is not set), so "
                  "it can't be the PM" % (hosts.LABELS[actor["host"]],
                                          hosts.SESSION_ENVS[actor["host"]]))
        from pmtool import claim_refusals
        claim_refusals.log(ctx.conn, project, actor["host"], None, role,
                           reason, True)
    else:
        res = hosts.claim(ctx.conn, project, actor, implicit=True)
        if res["won"]:
            hosts.warn("this session is now the PM of %s (%s)%s" % (
                project, hosts._HOW.get(res["how"], res["how"]),
                "; %s is no longer the PM" % hosts.label(
                    res["replaced"]["host"], res["replaced"]["session"])
                if res["replaced"] else ""))
            return "claimed"
        role = res["pm"] or role
        reason = res["reason"]
    if force:
        hosts.log_forced(ctx.conn, project, actor, command, role)
        hosts.warn("%s: running it although this session is not the PM "
                   "(%s; logged)" % (FORCE_FLAG, reason))
        return "forced"
    raise Refused(
        "`%s` is for the PM of %s, and this session is not the PM: %s. Work "
        "as a worker or observer (read state, comment, file triage), or tell"
        " the user; `pm pm status` shows who is the PM. The user can change "
        "it (Settings > Project > Preferred PM, or `pm pm release` in a "
        "terminal). If the user told you to run this anyway, add %s (it is "
        "logged)." % (command, project, reason, FORCE_FLAG))


def _outside_a_project(ctx, args, rule, command, actor, force):
    """An :data:`INSTALL_WIDE` command run by a host session where pm finds
    no project: the role is per project and there is none here to check or
    claim, so the session must be the PM of some project on this computer
    (it could run the command from that project anyway). A sub-agent is
    refused as it is in a project (it acts for its parent, with a worker's
    rights); ``--force-pm`` is logged under no project."""
    p = actor.get("parent")
    if p and "error" not in p:
        # No project to check PM_PARENT_SESSION against: it is a sub-agent
        # whatever session it names, and may run what a worker may.
        return _delegate(args, rule, command, dict(actor, role="subagent"))
    if p:
        hosts.warn("%s is ignored: %s; this session counts as itself"
                   % (hosts.PARENT_ENV, p["error"]))
    if actor["session"]:
        rows = ctx.conn.execute(
            "SELECT project FROM pm_roles WHERE host = ? AND session_id = ?"
            " ORDER BY project", (actor["host"], actor["session"])).fetchall()
        if rows:
            return "pm"
        reason = "this session is the PM of no project on this computer"
    else:
        reason = ("this %s session has no session id (%s is not set), so it "
                  "is the PM of no project" % (
                      hosts.LABELS[actor["host"]],
                      hosts.SESSION_ENVS[actor["host"]]))
    if force:
        hosts.log_forced(ctx.conn, "", actor, command, None)
        hosts.warn("%s: running it although this session is not a PM (%s; "
                   "logged)" % (FORCE_FLAG, reason))
        return "forced"
    raise Refused(
        "`%s` changes pm for every project on this computer, so it is for a "
        "project's PM, and pm finds no project here to check the role in: "
        "%s. Run it from the folder of the project where this session is the"
        " PM (or with -p PROJECT), or tell the user. If the user told you to"
        " run this anyway, add %s (it is logged)." % (command, reason,
                                                     FORCE_FLAG))


def _owner(args, rule):
    """The product owner run: :data:`OWNER_READS` and ``pm roadmap``
    (but not its PM-only ``planned``); anything else is refused."""
    name = handler_name(getattr(args, "func", None))
    if rule is not None:
        raise Refused("`%s` is for the PM, and this is the product owner "
                      "run: it proposes sprint goals (pm roadmap say, ask, "
                      "item add, item update) and the user approves them"
                      % rule[1])
    if name.startswith(OWNER_PREFIX) or name in OWNER_READS:
        return "owner"
    raise Refused("the product owner run only proposes: it may read the "
                  "board (pm status, pm task list|show, pm sprint "
                  "list|show, pm kb search|show) and use pm roadmap say, "
                  "ask, item add and item update. It never creates "
                  "sprints or tasks: the PM does that once the user "
                  "approves a goal")


def _analyst(args, rule):
    """The Insights analyst run: :data:`ANALYST_READS` and the Insights
    store's commands; anything else is refused."""
    name = handler_name(getattr(args, "func", None))
    if rule is not None:
        raise Refused("`%s` is for the PM, and this is the Insights analyst "
                      "run: it writes conclusions (pm insights add, say, "
                      "done) and the user decides what to do with them"
                      % rule[1])
    if name.startswith(ANALYST_PREFIX) or name in ANALYST_READS:
        return "analyst"
    raise Refused("the Insights analyst run only reads and writes "
                  "insights: it may read the project (pm insights, pm "
                  "stats, pm task list|show, pm sprint list|show, pm kb "
                  "search|show, pm triage list) and use pm insights add, "
                  "say and done (and pm insights answer, for a question "
                  "it was started to answer). It never files, changes or "
                  "approves anything")


def _drafter(args, rule):
    """A saved job draft's assistant: :data:`DRAFTER_COMMANDS` only."""
    name = handler_name(getattr(args, "func", None))
    if rule is None and name in DRAFTER_COMMANDS:
        return "drafter"
    raise Refused("the saved job drafting assistant only writes a draft: it "
                  "may read its draft and the saved jobs (pm skill draft "
                  "show, pm skill list|show) and use pm skill draft ask and "
                  "propose. It never saves, runs or changes a saved job, "
                  "files tasks or starts anything: the user saves the draft")


# A squad lead's `pm worker launch` and `pm worker stop` (PM_OR_LEAD
# above): only its own squad's tasks, and a launch only while the squad
# runs fewer than its max_workers (task squad-lead-on-codex: a Codex lead
# starts its workers this way). Checked by pmtool/worker_runtime.py, which
# has the task and the squad's open runs; the words are here.
LEAD_NO_SQUAD = ("`{command} {slug}` is refused: this squad lead has no "
                 "PM_SQUAD, so pm can't tell which squad's tasks it may "
                 "start (pm squad launch sets it)")
LEAD_OTHER_SQUAD = ("`{command} {slug}` is refused: task {slug} belongs to "
                    "{owner}, and this squad lead runs workers only for "
                    "squad {mine}'s tasks")
LEAD_NO_CODEX_PAGE = ("The codex command is not installed on this computer "
                      "(or the board can't find it), so the lead can't run. "
                      "Install Codex, restart the board, then try again.")
LEAD_SLOTS_FULL = ("`pm worker launch {slug}` is refused: squad {mine} "
                   "already runs {count} of its {max} workers ({busy}); "
                   "wait for one to end (pm worker wait --squad {mine})")

# A Codex lead's cost cap (pmtool/lead_cost_cap.py, task
# codex-lead-cost-cap): pm counts what the lead's run spent (its own
# tokens at the registry's price plus the workers it launched) and refuses
# its further worker launches at the cap; a worker whose cost pm can't
# count is refused under a cap too; a capped launch on a model with no
# price is refused (only the user may run it with no cost cap).
LEAD_OVER_CAP = ("`pm worker launch {slug}` is refused: squad {mine}'s lead "
                 "has spent {spent} of its {budget} budget this run (its own "
                 "tokens and its workers' cost), so pm stops it and starts "
                 "no more of its workers")
LEAD_WORKER_UNPRICED = ("`pm worker launch {slug}` is refused: it would run "
                        "on model {model}, whose cost pm can't count ({why}),"
                        " and squad {mine}'s lead runs under a cost cap of "
                        "{budget}; route the task to a priced model, or "
                        "leave it for the PM")
CAP_UNPRICED = ("squad {name} wasn't {verb}: its lead would run on Codex "
                "model {model}, which has no price in the model registry, "
                "so pm can't hold it to its cost cap of {budget}; set the "
                "price with `pm model update {model} --option 'price="
                "{{\"input\": N, \"cached_input\": N, \"output\": N}}'` (US "
                "dollars per million tokens){tail}")
CAP_UNPRICED_USER = (", or run it yourself in a terminal with --no-budget "
                     "and --max-minutes N for no cost cap, stopped only at "
                     "that time limit")
CAP_UNPRICED_AGENT = (", or ask the user: only the user, at a terminal, may "
                      "run it with no cost cap ({why})")
CAP_UNPRICED_NO_LIMIT = ("squad {name} wasn't {verb}: model {model} has no "
                         "price, so with --no-budget this Codex lead would "
                         "have no cost cap, and that needs an explicit time "
                         "limit too: pass --max-minutes N")


def lead_worker_refusal(actor, slug, task_squad, busy=None,
                        max_workers=None, command="pm worker launch"):
    """Why squad lead ``actor`` (:func:`pmtool.hosts.detect`) may not run
    ``command`` on task ``slug`` of squad ``task_squad`` (None: the
    supervisor's): a task outside its squad, or (``busy``: the slugs of
    its squad's other open runs) a launch with ``max_workers`` of them
    already running. None when it may, and for anyone not a lead."""
    if actor.get("role") != "lead":
        return None
    mine = actor.get("squad")
    if not mine:
        return LEAD_NO_SQUAD.format(command=command, slug=slug)
    if task_squad != mine:
        owner = ("squad %s" % task_squad) if task_squad else \
            "the supervisor (no squad)"
        return LEAD_OTHER_SQUAD.format(command=command, slug=slug,
                                       owner=owner, mine=mine)
    if busy is not None and max_workers is not None and \
            len(busy) >= max_workers:
        return LEAD_SLOTS_FULL.format(slug=slug, mine=mine, count=len(busy),
                                      max=max_workers,
                                      busy=", ".join(busy))
    return None


def _delegate(args, rule, command, actor):
    """A process pm started: a lead may run its squad's share, nobody
    else (no --force-pm: no user is there to allow it)."""
    if actor["role"] == "subagent":
        p = actor["parent"]
        raise Refused(
            "`%s` is for the PM, and this is a sub-agent of %s (%s): it "
            "may run what a pm worker run may. Report to the session that "
            "started you instead (it records runs and merges)"
            % (command, hosts.label(p["host"], p["session"]),
               hosts.why_sub(p)))
    who = {"lead": "a squad lead", "worker": "a pm worker run",
           "assistant": "the request assistant",
           "owner": "the product owner run",
           "analyst": "the Insights analyst run",
           "drafter": "the saved job drafting assistant"}[actor["role"]]
    if actor["role"] == "lead":
        if rule == PM_OR_LEAD:
            return "lead"
        if rule == MERGE:
            into = getattr(args, "into", None) or ""
            mine = actor.get("squad")
            if into.startswith("squad/") and not getattr(args, "prepare",
                                                         False) and \
                    (mine is None or into == "squad/" + mine):
                return "lead"
            if into.startswith("squad/") and mine:
                raise Refused("`pm merge --into %s` is refused: this squad "
                              "lead merges only into squad/%s" % (into, mine))
            raise Refused("`pm merge` into the base branch is for the PM: "
                          "%s merges with `pm merge SLUG --into squad/NAME`"
                          " and the supervisor integrates" % who)
    raise Refused("`%s` is for the PM, and this is %s: report to the PM "
                  "instead (a comment on the task, or an escalation task)"
                  % (command, who))

