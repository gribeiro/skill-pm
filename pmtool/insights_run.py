"""The Insights analyst run (docs/insights-store.md, section 13; design
note docs/design/insights-2.md, sections 5.3 and 5.5).

A headless ``claude -p`` session that reads the project and writes three
to five conclusions about it with ``pm insights add``, each checked by
:mod:`pmtool.insights_check` before it is stored. It is started like the
roadmap's product owner (:mod:`pmtool.roadmap_run`: ``assistant.build_argv``
with the assistant's model, the wrapper, exit records, a launch claim of
kind ``insights``, a state file and a transcript), with ``PM_AGENT=1
PM_INSIGHTS=<run id>`` so that :mod:`pmtool.pm_gate` and
:func:`pmtool.insights_store.caller` give it the analyst's rights only:
the reads of ``pm_gate.ANALYST_READS`` and ``pm insights add|say|done|fail``
for its own run. It never files, changes or approves anything.

Starts (:func:`start`): ``pm insights write`` (you or the PM), ``POST
/api/insights/<project>/run`` (the board's Look again), and ``pm sprint
close`` when ``insights.auto`` is on (:func:`after_close`). One run per
project: the store refuses a second running run, and the launch claim
covers the moment between the check and the start.

Delivery is settled from the reader's side (:func:`reconcile`, called by
every read of the runs: ``pm insights show|runs|write``, ``GET
/api/insights/<project>/current|runs|run``, the next start). The store's
``running`` row is written before anything is spawned, so a start that
dies before it reports is still there for the next reader, who records
why it ended: :data:`REASONS`. The page shows the newest finished run;
a failed run keeps nothing (the store deletes its insights).

Bookkeeping: ``<state>/insights/<project>.json`` (session, pid, log, exit
record per run id); no migration. Standard library only.
"""

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid

from pmtool import assistant, db, gitlinks, launch_claim, prefs, state_file
from pmtool import insights_store as st
from pmtool import squad_runtime as sr
from pmtool import worker_runtime as wr

PROMPT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "templates", "insights_analyst_prompt.md")
EXAMPLE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "templates", "insights_analyst_example.json")

# Project prefs (no migration): ``pm prefs set insights.auto false``.
AUTO_KEY = "insights.auto"            # start a run at every sprint close
BUDGET_KEY = "insights.budget_usd"    # the run's cost cap
TURNS_KEY = "insights.max_turns"      # the run's turn cap
DEFAULT_BUDGET_USD = 2.0
DEFAULT_MAX_TURNS = 40
# PM_INSIGHTS_AUTO=0 turns the sprint-close start off for the process
# (tests/__init__.py sets it: no test may start a real claude by closing a
# sprint).
AUTO_ENV = "PM_INSIGHTS_AUTO"
GRACE_S = 60      # a run with no process recorded this long after it began
STATE_KEEP = 30   # runs remembered in the state file
DATA_MAX = 400000  # characters of reference data (the prompt is one argv)

# What the analyst reads, in the order it is told to (the activity line
# the page shows while it runs comes from ``pm insights say``).
ACTIVITIES = ("Reading the findings", "Reading the sprint figures",
              "Reading the knowledge base", "Reading QA reports, N of M",
              "Reading the code", "Checking insight N", "Finishing")

OFF = ("The analyst uses the assistant, which is turned off for this "
       "project (assistant.enabled in Settings > Assistant).")
REASONS = {
    "missing": "it runs through Claude Code's claude command for now, "
               "and claude wasn't found on the board server's PATH "
               "(install Claude Code or set PM_CLAUDE_BIN)",
    "start": "it could not be started: {detail}",
    "refused": "it was not started: {detail}",
    "never_ran": "it was started but its process never ran (the pm that "
                 "started it stopped first)",
    "startup": "it stopped as it started, before reading anything: "
               "{detail}",
    "crash": "it stopped with an error: {detail}",
    "turns": "it reached its limit of {max_turns} turns",
    "budget": "it reached its budget of ${budget}",
    "no_report": "the analyst stopped before it finished: it ended "
                 "without pm insights done",
    "lost": "its process ended without finishing (it may have been "
            "stopped, or the computer restarted)",
    "all_dropped": "every insight it wrote was dropped: their figures "
                   "could not be checked ({n} dropped)",
}

_LOCK = threading.RLock()
_HELD = threading.local()


# ---------------------------------------------------------------- settings

def _number(v, default, whole=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return default
    if whole and not isinstance(v, int):
        return default
    return v


def settings(conn, project):
    """``{enabled, auto, model, max_turns, budget_usd}``: the assistant's
    switch and model (``assistant.enabled``, ``assistant.model``), this
    run's caps (``insights.max_turns``, default 40; ``insights.budget_usd``,
    default 2) and whether a sprint close starts it (``insights.auto``,
    default on). Bad values fall back to the defaults."""
    a = assistant.settings(conn, project)
    p = prefs.get_prefs(conn, project)
    return {"enabled": a["enabled"],
            "auto": p.get(AUTO_KEY, True) is not False,
            "model": a["model"],
            "max_turns": _number(p.get(TURNS_KEY), DEFAULT_MAX_TURNS, True),
            "budget_usd": float(_number(p.get(BUDGET_KEY),
                                        DEFAULT_BUDGET_USD))}


def budget_text(budget):
    return ("%.2f" % budget).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- state

def _dir():
    return os.path.join(sr.state_dir(), "insights")


def _base(project):
    if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", project):
        return project
    return hashlib.sha1(project.encode("utf-8")).hexdigest()


def _state_path(project):
    return os.path.join(_dir(), _base(project) + ".json")


def read_state(project):
    """``{"runs": {"<run id>": {...}}}``: what the launcher knows about each
    run (session, pid, log, err, exit_file, started, caps, settled)."""
    s = state_file.read_json(_state_path(project))
    if not isinstance(s.get("runs"), dict):
        s["runs"] = {}
    return s


def write_state(project, data):
    runs = data.get("runs") or {}
    if len(runs) > STATE_KEEP:
        for k in sorted(runs, key=int)[:-STATE_KEEP]:
            runs.pop(k, None)
    state_file.write_json(_state_path(project), data)


def launch_info(project, run_id):
    """The launcher's record of run ``run_id`` (``{session, log, err,
    pid, max_turns, budget_usd, ...}``), or None."""
    return read_state(project)["runs"].get(str(run_id))


@contextlib.contextmanager
def _state_lock(project):
    held = getattr(_HELD, "keys", None)
    if held is None:
        held = _HELD.keys = set()
    if project in held:
        yield
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not on macOS or Linux
        yield
        return
    os.makedirs(_dir(), exist_ok=True)
    with open(os.path.join(_dir(), _base(project) + ".lock"), "a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        held.add(project)
        try:
            yield
        finally:
            held.discard(project)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _put(project, rid, **fields):
    with _state_lock(project):
        s = read_state(project)
        rec = s["runs"].setdefault(str(rid), {})
        rec.update(fields)
        write_state(project, s)
        return rec


# ---------------------------------------------------------------- inputs

def _cut(text, n):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n] + " [cut]"


def _sprints_text(conn, project):
    out = []
    for s in db.list_sprints(conn, project):
        out.append("- %s (%s; started %s, closed %s): %s" % (
            s["name"], s["status"], s.get("started") or "-",
            s.get("closed") or "-", _cut(s.get("goal") or "no goal", 300)))
    return out or ["(none yet)"]


STAT_FIELDS = ("done", "total", "rework_rate", "success_rate", "runs",
               "finished_runs", "ok_runs", "reworked", "duplicates",
               "avg_cycle_seconds")


def _stats_text(conn, project):
    from pmtool import stats
    data = stats.stats(conn, project, "*")
    out = ["(the fields of pm stats --sprint all --json: a `stat` receipt "
           "names one as `measure` and gives each sprint's value as written"
           " here; rates are shares from 0 to 1, write them as 3.2% or "
           "0.032)"]
    rows = [(g["name"] or "unscheduled", g) for g in data["sprints"]]
    rows.append(("all", data["totals"]))
    for name, g in rows:
        out.append("- %s: %s" % (name, ", ".join(
            "%s %s" % (k, "-" if g.get(k) is None else g[k])
            for k in STAT_FIELDS)))
    return out


def _findings_text(conn, project):
    from pmtool import findings
    data = findings.findings(conn, project, window="all", cap=None)
    out = []
    for f in data["findings"]:
        ev = f.get("evidence") or {}
        trail = (ev.get("trail") or {}).get("items") or []
        line = {"id": f["id"], "question": f.get("question"),
                "sentence": f.get("sentence"), "counts": ev.get("counts"),
                "tasks": ev.get("tasks"), "kb": ev.get("kb")}
        if trail:
            line["trail"] = trail
        out.append(json.dumps(line, ensure_ascii=False, sort_keys=True))
    return out or ["(none: the engine found nothing)"], len(data["findings"])


def _kb_text(conn, project, summary_cut=600, text_cut=240):
    from pmtool import kb
    entries = kb.list_entries(conn, project)
    out = []
    for e in sorted(entries, key=lambda x: x["created"] or ""):
        full = kb.get_entry(conn, project, e["slug"])
        c = full["counts"]
        out.append("### %s (%s; tags %s; added %s, updated %s)" % (
            e["slug"], e["kind"], ", ".join(e["tags"]) or "none",
            e["created"], e["updated"]))
        out.append("title: " + _cut(e["title"], 200))
        if e["summary"]:
            out.append("summary: " + _cut(e["summary"], summary_cut))
        if full["attempts"]:
            out.append("attempts: %d (%s)" % (len(full["attempts"]), ", ".join(
                "%d %s" % (c[k], k) for k in ("worked", "mixed", "failed",
                                              "unknown", "pending")
                if c.get(k)) + ("; %d claimed, not yet observed" % c["claimed"]
                                if c.get("claimed") else "")))
        for a in full["attempts"]:
            p = a.get("provenance") or {}
            out.append("  %d. %s by %s%s: %s" % (
                a["seq"], a["created"], p.get("author") or "?",
                ", task %s" % p["task"] if p.get("task") else "",
                _cut(a["change"], text_cut)))
            for o in a["outcomes"]:
                same = abs(_ts(o["created"]) - _ts(a["created"])) <= 60
                out.append("     outcome %s, %s by %s at %s (%s)%s" % (
                    o["status"], o.get("check") or kb.basis_label(o),
                    (o.get("provenance") or {}).get("author") or "?",
                    o["created"], "same minute as the attempt"
                    if same else "later", ": " + _cut(o["observed"], text_cut)
                    if o.get("observed") else ""))
    return out or ["(empty)"], len(entries)


def _ts(iso):
    """Seconds since the epoch of a UTC ISO time (0 when unreadable)."""
    import calendar
    try:
        return float(calendar.timegm(time.strptime(str(iso)[:19],
                                                   "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError):
        return 0.0


def _git(repo, *args):
    try:
        p = subprocess.run(["git", "-C", repo] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


def head_commit(repo):
    """The commit the analyst reads (and the check reads files at)."""
    if not repo:
        return None
    out = _git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    return out.strip() if out and out.strip() else None


def _qa_text(repo, commit):
    if not repo or not commit:
        return ["(no repository: there are no QA reports to read)"], 0
    names = (_git(repo, "ls-tree", "-r", "--name-only", commit, "--",
                  "docs/qa/") or "").split("\n")
    names = sorted(n for n in names if n.endswith(".md") and
                   os.path.basename(n).lower() != "readme.md")
    out = []
    for n in names:
        body = _git(repo, "show", "%s:%s" % (commit, n)) or ""
        lines = body.split("\n")
        head = next((x.lstrip("# ").strip() for x in lines
                     if x.startswith("#")), "")
        out.append("- %s (%d lines): %s" % (n, len(lines), _cut(head, 160)))
    return out or ["(none under docs/qa/)"], len(names)


def _previous_text(conn, project):
    v = st.show(conn, project)
    run = v["run"]
    if run is None:
        return ["(none: this is the first run)"]
    out = ["Run #%d, finished %s: %d insight%s%s." % (
        run["id"], run["ended"], len(v["insights"]),
        "" if len(v["insights"]) == 1 else "s",
        ", %d dropped by the check" % run["dropped"] if run["dropped"]
        else "")]
    from pmtool.insights_store_cmd import plain
    for i in v["insights"]:
        state = i["state"]
        if i["acted"]:
            state += "; acted on: " + ", ".join(
                "%s %s" % (a["by"], a["ref"] or "") for a in i["acted"])
        out.append("")
        out.append("%d. [%s] %s (%s)" % (i["rank"], i["key"], i["headline"],
                                         state))
        out.append("   facts: " + plain(i["facts"]))
        if i["why"]:
            out.append("   why: " + plain(i["why"]))
        if i["change"]:
            out.append("   change: " + plain(i["change"]))
        if i["trend"]:
            out.append("   trend: " + json.dumps(i["trend"],
                                                 ensure_ascii=False,
                                                 sort_keys=True))
        # What the user asked about it (insights-dialogue): their doubts
        # are evidence of what the conclusion left unclear.
        for q in i.get("thread") or []:
            out.append("   the user asked: " + " ".join(q["text"].split()))
            if q["answer"]:
                out.append("   you answered: " + plain(q["answer"]["text"]))
            elif q["failure"]:
                out.append("   (no answer shown: %s)" % (
                    "the check refused it twice" if q["failure"]["kind"] ==
                    "refused" else q["failure"]["reason"]))
    return out


def reference_data(conn, project, repo=None, commit=None):
    """``(text, sources)``: everything pm hands the analyst as data (inside
    the prompt's one fence), and the counts of the page sentence."""
    from pmtool import insights_reactions
    findings, n_findings = _findings_text(conn, project)
    kb_lines, n_kb = _kb_text(conn, project)
    if sum(len(x) + 1 for x in kb_lines) > DATA_MAX // 2:
        # A large knowledge base: shorter texts (pm kb show has them all).
        kb_lines, n_kb = _kb_text(conn, project, 200, 100)
    qa_lines, n_qa = _qa_text(repo, commit)
    sprints = db.list_sprints(conn, project)
    out = ["# Project %s, as pm read it on %s%s" % (
        project, db.now(), " (repository commit %s)" % commit if commit
        else " (no repository)")]
    out += ["", "## What the user told the analyst (pm insights memory)", ""]
    out.append(insights_reactions.memory_text(conn, project).rstrip("\n"))
    out += ["", "## The previous run's insights (what the page shows now)"]
    out += _previous_text(conn, project)
    out += ["", "## Sprints (in order)"] + _sprints_text(conn, project)
    out += ["", "## Sprint figures (pm stats, every sprint)"]
    out += _stats_text(conn, project)
    out += ["", "## Findings, uncapped (pm insights --all --json), one per "
                "line"] + findings
    out += ["", "## Knowledge base: every entry, its attempts and outcomes "
                "with their times (pm kb show SLUG has the full text)"]
    out += kb_lines
    out += ["", "## QA reports in the repository (read them with Read)"]
    out += qa_lines
    text = "\n".join(out)
    if len(text) > DATA_MAX:
        # The prompt is one argument: keep it well under the system's limit.
        text = text[:DATA_MAX] + ("\n[the rest is cut: read it with pm "
                                  "insights --all --json, pm kb show and pm "
                                  "insights memory]")
    sources = {"sprints": len(sprints), "qa_reports": n_qa,
               "kb_entries": n_kb, "findings": n_findings}
    return text, sources


def _fence(body):
    runs = [len(m) for m in re.findall(r"`+", body)]
    return "`" * max(4, max(runs or [0]) + 1)


def example_text():
    """The one checked example insight the prompt carries, as JSON."""
    with open(EXAMPLE_FILE, encoding="utf-8") as f:
        return json.dumps(json.load(f), indent=1, ensure_ascii=False)


def render_prompt(conn, project, run, data, cfg):
    """The analyst's prompt for ``run`` (the store's run dict) around
    ``data`` (:func:`reference_data`'s text). The data is put in last, so
    a placeholder inside it is never filled."""
    with open(PROMPT_FILE, encoding="utf-8") as f:
        template = f.read()
    fence = _fence(data)
    text = (template.replace("{{PROJECT}}", project)
            .replace("{{RUN}}", str(run["id"]))
            .replace("{{COMMIT}}", run.get("commit") or "(none)")
            .replace("{{MAX_TURNS}}", str(cfg["max_turns"]))
            .replace("{{BUDGET}}", budget_text(cfg["budget_usd"]))
            .replace("{{FENCE_LEN}}", str(len(fence)))
            .replace("{{EXAMPLE}}", example_text()))
    head, _, tail = text.partition("{{DATA}}")
    return head.replace("{{FENCE}}", fence) + data + \
        tail.replace("{{FENCE}}", fence)


ALLOWED_COMMANDS = ("insights", "stats", "kb list", "kb show", "kb search",
                    "task list", "task show", "sprint list", "sprint show",
                    "triage list", "status")


def allowed_tools(project):
    """``--allowedTools``: Bash only for ``pm -p PROJECT <a read>`` and
    ``pm insights`` (pm_gate checks every command again), and Read, Glob,
    Grep. No Write, no Edit, no other command."""
    out = []
    for c in ALLOWED_COMMANDS:
        out += ["Bash(pm -p %s %s *)" % (project, c),
                "Bash(pm -p %s %s)" % (project, c)]
    return out + ["Read", "Glob", "Grep"]


def build_argv(prompt, sid, cfg, project):
    argv = assistant.build_argv(prompt, sid, {
        "model": cfg["model"], "max_turns": cfg["max_turns"],
        "budget_usd": cfg["budget_usd"]}, "insights-%s" % project)
    i = argv.index("--allowedTools")
    argv = argv[:i + 1] + allowed_tools(project)
    for a in argv:
        if any(f in a for f in sr.FORBIDDEN_FLAGS):
            raise ValueError("refusing to pass %r to claude" % a)
    return argv


def _env(db_path, run_id):
    env = assistant.env_for(db_path)
    # Only the analyst's marker: never another run's.
    for k in ("PM_REQUEST", "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_SQUAD",
              "PM_REQUEST_ID", "PM_ROADMAP", st.ENV,
              "PM_INSIGHTS_QUESTION"):
        env.pop(k, None)
    env[st.ENV] = str(run_id)
    return env


# ---------------------------------------------------------------- start

def _paths(project, rid, sid):
    base = os.path.join(_dir(), "%s-%s-%s" % (_base(project), rid, sid))
    return base + ".jsonl", base + ".err", base + ".exit.json"


def _fail(conn, project, run, key, **fmt):
    """Fail ``run`` with the plain reason ``key``; None if it is not
    running any more (it reported meanwhile)."""
    reason = REASONS[key].format(**fmt)
    try:
        r = st.fail_run(conn, project, run["id"], reason[:st.REASON_MAX],
                        by=_launcher(run))
    except (ValueError, db.Conflict):
        return None
    _put(project, run["id"], settled=True, failure=key)
    return r


def _launcher(run):
    """Who the launcher acts for when it records a run's end: whoever
    started it."""
    return run.get("by") if run.get("by") in (st.YOU, st.PM) else st.YOU


def start(conn, project, kind="manual", sprint=None, by=st.YOU, hint=None,
          db_path=None):
    """Start the analyst on ``project``; returns the store's run (state
    ``running``, or ``failed`` when it could not be started: the reason
    says why). Raises ValueError (the assistant is off, a bad sprint),
    :class:`db.Conflict` (a run is running, or another pm is starting
    one), KeyError (unknown project), :class:`insights_store.Refused`."""
    from pmtool.storage import require_project
    with _LOCK:
        require_project(conn, project)
        cfg = settings(conn, project)
        if not cfg["enabled"]:
            raise ValueError(OFF)
        reconcile(conn, project)
        repo = gitlinks.repo_for(conn, project, hint)
        commit = head_commit(repo)
        with launch_claim.held(conn, project, "insights", project,
                               _still_free(project)):
            data, sources = reference_data(conn, project, repo, commit)
            # The pending record: written before anything is spawned, so
            # a start that dies from here on is the next reader's to
            # settle (reconcile, "never_ran").
            run = st.start_run(conn, project, kind=kind, sprint=sprint,
                               by=by, model=cfg["model"], sources=sources,
                               commit=commit)
            return _spawn(conn, project, run, data, cfg, repo, db_path)


def _still_free(project):
    def check(conn):
        r = st.running_run(conn, project)
        if r is not None:
            return ("the analyst is already running (run #%d, started %s)"
                    % (r["id"], r["started"]))
        return None
    return check


def _spawn(conn, project, run, data, cfg, repo, db_path):
    sid = str(uuid.uuid4())
    log, err, exit_file = _paths(project, run["id"], sid)
    os.makedirs(_dir(), exist_ok=True)
    cwd = repo or _dir()
    _put(project, run["id"], session=sid, log=log, err=err,
         exit_file=exit_file, pid=None, t=time.time(), started=run["started"],
         cwd=cwd, max_turns=cfg["max_turns"], budget_usd=cfg["budget_usd"],
         model=cfg["model"], commit=run["commit"], by=run["by"])
    try:
        prompt = render_prompt(conn, project, run, data, cfg)
        argv = build_argv(prompt, sid, cfg, project)
    except Exception as e:  # noqa: BLE001 - said on the run
        return _fail(conn, project, run, "start", detail=str(e)) or run
    from pmtool import agent_guard
    try:
        exe = agent_guard.which(argv[0], agent_guard.CLAUDE_ENV)
    except agent_guard.Refused as e:
        return _fail(conn, project, run, "refused", detail=str(e)) or run
    if exe is None:
        return _fail(conn, project, run, "missing") or run
    wrap = [sys.executable, "-I", wr.WRAP, exit_file, "-", "--",
            exe] + argv[1:]
    try:
        pid = sr._spawn(wrap, cwd, log, err, _env(db_path, run["id"]))
    except Exception as e:  # noqa: BLE001 - said on the run
        return _fail(conn, project, run, "start", detail=str(e)) or run
    _put(project, run["id"], pid=pid)
    try:
        return st.update_run(conn, project, run["id"], by=_launcher(run),
                             session=sid)
    except Exception:  # noqa: BLE001 - the run is started; the session id
        return st.get_run(conn, project, run["id"])  # is in the state file


# ---------------------------------------------------------------- settle

def _alive(rec):
    return assistant._running(dict(rec, done=False))


def _log_events(rec):
    return list(sr._events(assistant._lines(rec.get("log"))))


def reconcile(conn, project, now=None):
    """Settle the project's runs from the reader's side (idempotent, also
    across processes, under the state file's lock): a running run whose
    process ended without ``pm insights done`` or ``fail`` is failed with
    the reason (:data:`REASONS`), a run whose process was never recorded
    is failed after :data:`GRACE_S`, and a finished run's cost and turns
    are recorded. Returns the running run, or None. Never raises for a
    run it can't read (the next reader tries again)."""
    try:
        with _LOCK, _state_lock(project):
            _settle(conn, project, now)
    except (KeyError, ValueError, db.Conflict, OSError):
        pass
    return st.running_run(conn, project)


def _settle(conn, project, now):
    s = read_state(project)
    run = st.running_run(conn, project)
    if run is not None:
        rec = s["runs"].get(str(run["id"]))
        if rec is None or not rec.get("pid"):
            began = (rec or {}).get("t") or _ts(run["started"])
            if (time.time() if now is None else now) - began >= GRACE_S:
                _fail(conn, project, run, "never_ran")
        elif not _alive(rec):
            _ended(conn, project, run, rec)
    # Cost and turns of runs that ended (done by the analyst, or failed).
    s = read_state(project)
    for k, rec in sorted(s["runs"].items(), key=lambda kv: int(kv[0])):
        if rec.get("recorded") or not rec.get("pid") or _alive(rec):
            continue
        try:
            r = st.get_run(conn, project, int(k))
        except KeyError:
            continue
        if r["state"] == "running":
            continue
        tot = sr.session_totals(rec["log"]) if rec.get("log") else {}
        fields = {}
        if tot.get("cost_usd") is not None:
            fields["cost_usd"] = float(tot["cost_usd"])
        if tot.get("turns"):
            fields["turns"] = int(tot["turns"])
        if fields:
            st.update_run(conn, project, r["id"], by=_launcher(r), **fields)
        _put(project, r["id"], recorded=True, settled=True)


def _ended(conn, project, run, rec):
    """The run's process ended and the run is still ``running``: why."""
    ex = assistant._exit_info(rec)
    code = ex.get("returncode")
    events = _log_events(rec)
    summary = None
    for ev in events:
        if ev.get("type") == "result":
            summary = sr._result_summary(ev)
    stop = sr.stop_reason(summary)
    init = any(ev.get("type") == "system" and ev.get("subtype") == "init"
               for ev in events)
    detail = _detail(ex, rec)
    if stop == "max_turns":
        return _fail(conn, project, run, "turns",
                     max_turns=rec.get("max_turns") or DEFAULT_MAX_TURNS)
    if stop == "budget":
        return _fail(conn, project, run, "budget", budget=budget_text(
            rec.get("budget_usd") or DEFAULT_BUDGET_USD))
    if summary is None:
        if not ex:
            return _fail(conn, project, run, "lost")
        if not init:
            return _fail(conn, project, run, "startup", detail=detail)
        return _fail(conn, project, run, "crash", detail=detail)
    if stop is not None:
        return _fail(conn, project, run, "crash", detail=detail if (
            code or ex.get("signal")) else "%s (%s)" % (
                summary.get("subtype"), summary.get("terminal_reason")))
    return _fail(conn, project, run, "no_report")


def _detail(ex, rec):
    """``exit status 3: the last line it wrote on stderr``."""
    line = assistant.exit_line(ex)
    tail = [x.strip() for x in assistant._err_tail(rec.get("err")).split(
        "\n") if x.strip()]
    if tail:
        line += ": " + tail[-1][:300]
    return line


def finish_text(run):
    """What ``pm insights done`` says (and does) for a run whose every
    insight the check dropped: it fails with :data:`REASONS`
    ``all_dropped`` instead, so the previous insights stay on the page."""
    return REASONS["all_dropped"].format(n=run["dropped"])


# ---------------------------------------------------------------- views

def state(conn, project):
    """``{run, latest, launch}`` after settling: the newest finished run,
    the newest run in any state, and the launcher's record of the latest
    (``{session, log, max_turns, budget_usd, model}``) for "Open the
    log"."""
    reconcile(conn, project)
    runs = st.list_runs(conn, project, limit=1)
    latest = runs[0] if runs else None
    rec = launch_info(project, latest["id"]) if latest else None
    return {"latest": latest, "launch": _public(rec)}


def _public(rec):
    if not rec:
        return None
    return {k: rec.get(k) for k in ("session", "log", "max_turns",
                                    "budget_usd", "model")}


def wait(conn, project, run_id, seconds):
    """Read the run (settling it) until it is no longer running or
    ``seconds`` pass; returns the run."""
    deadline = time.monotonic() + seconds
    while True:
        reconcile(conn, project)
        r = st.get_run(conn, project, run_id)
        if r["state"] != "running" or time.monotonic() >= deadline:
            return r
        time.sleep(0.2)


# ---------------------------------------------------------------- close

def after_close(conn, project, sprint, by, hint=None, db_path=None):
    """After ``pm sprint close``: start a run (kind ``close``) when
    ``insights.auto`` is on. Returns ``{"run": run}``, ``{"off": why}``
    or ``{"error": why}``; never raises (a failed start never fails the
    close)."""
    try:
        if os.environ.get(AUTO_ENV, "").strip() == "0":
            return {"off": "%s=0" % AUTO_ENV}
        cfg = settings(conn, project)
        if not cfg["auto"]:
            return {"off": "%s is off" % AUTO_KEY}
        if not cfg["enabled"]:
            return {"off": OFF}
        return {"run": start(conn, project, kind="close", sprint=sprint,
                             by=by, hint=hint, db_path=db_path)}
    except Exception as e:  # noqa: BLE001 - a warning in the close output
        return {"error": str(e.args[0]) if isinstance(e, KeyError) and
                e.args else str(e)}


def close_text(res):
    """The line ``pm sprint close`` adds."""
    if "run" in res:
        r = res["run"]
        refused = REASONS["refused"].split("{")[0]
        if r["state"] == "failed" and (r["reason"] or "").startswith(refused):
            return ("  insights: not started: %s (pm insights write starts "
                    "them)" % r["reason"][len(refused):])
        if r["state"] == "failed":
            return ("warning: insights were not written: the analyst "
                    "stopped before it finished: %s (pm insights write "
                    "tries again)" % r["reason"])
        return ("  insights: the analyst is writing insights about the "
                "project (run #%d); they replace the Insights page's when "
                "it finishes (pm insights show)" % r["id"])
    if "error" in res:
        return ("warning: insights were not started: %s (pm insights write "
                "starts them)" % res["error"])
    return None
