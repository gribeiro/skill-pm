#!/usr/bin/env python3
"""Fill one host's column of docs/hosts-checklist.md from a trial's data.

    python3 scripts/host_trial_report.py --trial DIR --host HOST
        [--checklist FILE] [--out FILE] [--json]

DIR is a trial made by ``scripts/host_trial.sh`` (it has ``trial.json``).
HOST is ``codex``, ``antigravity`` or ``claude-code`` (default: the host
that holds the trial's PM role). The tool reads only the trial: its pm
database (opened read-only), its pm home, its git repository (``git log``)
and the transcripts its runs recorded. It refuses a database in your real
pm home (``~/.servicepm``, ``~/.claude/pm``).

For each checklist step it can see from outside the session it writes the
result into the host's column of the results table: ``works``, ``works
with limits: ...``, ``does not work: ...`` or ``not tried``. A step it
can't see (the board's look, the Claude-only rows, your real data) keeps
what the checklist says, and an observation of ``not tried`` never
replaces a filled cell. With ``--out`` the filled checklist is written
there; without it the host's rows are printed. ``--json`` prints every
observation with its evidence. Standard library only.
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import quote

HOSTS = ("claude-code", "codex", "antigravity")
LABELS = {"claude-code": "Claude Code", "codex": "Codex",
          "antigravity": "Antigravity"}
SESSION_VARS = {"claude-code": "CLAUDE_CODE_SESSION_ID",
                "codex": "CODEX_THREAD_ID",
                "antigravity": "ANTIGRAVITY_CONVERSATION_ID"}
INSTALL_FLAGS = {"claude-code": "--claude", "codex": "--codex",
                 "antigravity": "--antigravity"}

# (number, key, title): the rows of the checklist's results table, in
# order. tests/test_host_trial.py checks that the checklist has exactly
# these numbers and titles.
STEPS = (
    (1, "install", "Install the skill for this host"),
    (2, "skill", "The host finds the skill"),
    (3, "session", "The session id is recorded"),
    (4, "claim", "Orient and claim the PM role"),
    (5, "board", "Start the trial's board"),
    (6, "plan", "Plan a three-task sprint"),
    (7, "subagents", "Start workers as the host's sub-agents"),
    (8, "parent", "Sub-agents name their PM (PM_PARENT_SESSION)"),
    (9, "launch", "A worker on another model (pm worker launch)"),
    (10, "transcripts", "Transcripts attached to the runs"),
    (11, "cost", "The cost of the runs"),
    (12, "wait", "pm request wait wakes the session"),
    (13, "request", "A board request answered"),
    (14, "review", "Review each branch"),
    (15, "merge", "Merge into main"),
    (16, "close", "Close the sprint"),
    (17, "second", "A second session is refused the PM role"),
    (18, "shows", "The board shows the right host, role and runs"),
    (19, "squads", "Squad leads"),
    (20, "assistant", "The Ask the PM assistant"),
    (21, "owner", "The product owner (Roadmap)"),
    (22, "leak", "Nothing reached your real data"),
)
START, END = "<!-- results:start -->", "<!-- results:end -->"
COST_SCAN_BYTES = 8 * 1024 * 1024


class Refused(Exception):
    pass


# ------------------------------------------------------------ reading

def _homes():
    out = [os.path.expanduser("~")]
    try:
        import pwd
        out.append(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        pass
    out += [p for p in (os.environ.get("HOST_TRIAL_PROTECT") or ""
                        ).split(os.pathsep) if p.strip()]
    return [os.path.realpath(h) for h in out if h and h.startswith("/")]


def refuse_real(path):
    """Raise Refused when ``path`` is inside a real pm home."""
    real = os.path.realpath(path)
    for h in _homes():
        for sub in (".servicepm", os.path.join(".claude", "pm")):
            root = os.path.join(h, sub)
            if real == root or real.startswith(root + os.sep):
                raise Refused("refusing %s: it is in your real pm home (%s);"
                              " this tool reads trials only" % (path, root))


def load_trial(tdir):
    path = os.path.join(tdir, "trial.json")
    try:
        with open(path) as f:
            trial = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused("%s: no trial here (%s)" % (tdir, e))
    if trial.get("format") != "skillpm-host-trial":
        raise Refused("%s is not a trial made by host_trial.sh" % path)
    for key in ("pm_db", "pm_home", "dir"):
        refuse_real(trial[key])
    return trial


def connect_ro(path):
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect("file:%s?mode=ro" % quote(path), uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn, sql, args=()):
    if conn is None:
        return []
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    except sqlite3.Error:
        return []  # an older or newer schema: that table isn't there


def _data(row):
    try:
        return json.loads(row.get("data") or "{}")
    except ValueError:
        return {}


def _ts(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _minutes(a, b):
    a, b = _ts(a), _ts(b)
    if a is None or b is None:
        return None
    return round((b - a).total_seconds() / 60.0, 1)


def tilde(path):
    """``path`` with the HOME prefix written as ``~``."""
    home = os.path.expanduser("~").rstrip(os.sep)
    if path and home and (path == home or path.startswith(home + os.sep)):
        return "~" + path[len(home):]
    return path


def short(session):
    return (session or "")[:8]


def facts(trial):
    """Everything the observations read, gathered once."""
    conn = connect_ro(trial["pm_db"])
    p = trial["project"]
    f = {"trial": trial, "project": p}
    f["sessions"] = _rows(conn, "SELECT * FROM host_sessions WHERE"
                          " project = ? ORDER BY first_seen", (p,))
    roles = _rows(conn, "SELECT * FROM pm_roles WHERE project = ?", (p,))
    f["role"] = roles[0] if roles else None
    evs = _rows(conn, "SELECT * FROM events WHERE project = ? ORDER BY id",
                (p,))
    for e in evs:
        e["d"] = _data(e)
    f["events"] = evs
    f["sprints"] = _rows(conn, "SELECT * FROM sprints WHERE project = ?"
                         " ORDER BY position, id", (p,))
    f["tasks"] = _rows(conn, "SELECT * FROM tasks WHERE project = ?"
                       " ORDER BY created", (p,))
    f["requests"] = _rows(conn, "SELECT * FROM requests WHERE project = ?"
                          " ORDER BY id", (p,))
    msgs = _rows(conn, "SELECT m.* FROM request_messages m JOIN requests r"
                 " ON r.id = m.request_id WHERE r.project = ?"
                 " ORDER BY m.id", (p,))
    f["messages"] = msgs
    if conn is not None:
        conn.close()
    f["runs"] = pair_runs(evs)
    by_id = {t["id"]: t for t in f["tasks"]}
    for r in f["runs"]:
        r["slug"] = (by_id.get(r["task_id"]) or {}).get("slug") or "?"
    return f


def pair_runs(events):
    """``[{task_id, run, started, finished, outcome, verdict, model,
    routed_model, model_used, note, runner, transcript, archive, host}]``
    (``model_used``: the model the transcript names) from the run
    events (pmtool/runs.py keeps runs as events). ``host``: the host kind
    of the session that started the run (``events.host_session``, None in
    a database from before it existed or for the user)."""
    runs = []
    for e in events:
        d, tid = e["d"], e.get("task_id")
        if e["kind"] == "run_start":
            runs.append({"task_id": tid, "run": d.get("run"),
                         "started": e["ts"], "finished": None,
                         "outcome": None, "verdict": None,
                         "model": d.get("model"),
                         "routed_model": d.get("routed_model"),
                         "model_used": None,
                         "note": d.get("note"), "runner": d.get("runner"),
                         "transcript": d.get("transcript"),
                         "archive": None,
                         "host": (e.get("host_session") or "")
                         .partition(":")[0] or None})
        elif e["kind"] in ("run_transcript", "run_finish"):
            mine = [r for r in runs if r["task_id"] == tid]
            match = [r for r in mine if r["run"] == d.get("run")] or mine
            if not match:
                continue
            r = match[-1]
            if e["kind"] == "run_transcript":
                r["transcript"] = d.get("transcript") or r["transcript"]
                r["archive"] = d.get("archive") or r["archive"]
                r["model_used"] = d.get("model_used") or r["model_used"]
            else:
                r["finished"], r["outcome"] = e["ts"], d.get("outcome")
                r["verdict"] = d.get("verdict")
    return runs


# ------------------------------------------------------- observations

def W(text=""):
    return "works" + (": " + text if text else "")


def L(text):
    return "works with limits: " + text


def N(text):
    return "does not work: " + text


NOT_TRIED = "not tried"
NO_OPT_IN = "not tried: the real-agent opt-in was not given"


def _own_sessions(f, host):
    return [s for s in f["sessions"]
            if s["host"] == host and "/" not in s["session_id"]]


def _sub_sessions(f, host):
    return [s for s in f["sessions"]
            if s["host"] == host and "/" in s["session_id"]]


def _anything_ran(f):
    """True when something besides the setup wrote to the trial."""
    return bool(f["tasks"] or f["sprints"] or f["requests"])


def _sprint(f):
    """The trial's sprint: the one with the most tasks."""
    best, count = None, -1
    for s in f["sprints"]:
        n = sum(1 for t in f["tasks"] if t.get("sprint") == s["name"])
        if n > count:
            best, count = s, n
    return best


def _sprint_tasks(f):
    s = _sprint(f)
    if s is None:
        return []
    return [t for t in f["tasks"] if t.get("sprint") == s["name"]]


def o_install(f, host):
    trial = f["trial"]
    ic = trial.get("install_check") or {}
    real = (trial.get("real_links") or {}).get(host) or {}
    state = real.get("state") or "not checked"
    if ic.get("rc") not in (0, None) or not ic.get(host):
        return N("install.sh in the trial's own HOME exited %s (see %s)"
                 % (ic.get("rc"), ic.get("log")))
    if state.startswith("linked"):
        return W("install.sh made the link in the trial's HOME; %s is %s"
                 % (tilde(real.get("path")), state))
    if _own_sessions(f, host):
        return L("install.sh made the link in the trial's HOME, but %s is"
                 " %s: the host found the skill another way"
                 % (tilde(real.get("path")), state))
    return ("not tried: %s is %s; run ./install.sh %s from the main"
            " checkout" % (tilde(real.get("path")), state,
                           INSTALL_FLAGS[host]))


def o_skill(f, host):
    if _own_sessions(f, host):
        return W("a %s session ran pm on the trial" % LABELS[host])
    if _anything_ran(f):
        return L("pm commands reached the trial (%d tasks), but no %s"
                 " session was recorded (step 3)"
                 % (len(f["tasks"]), LABELS[host]))
    return NOT_TRIED


def o_session(f, host):
    own = _own_sessions(f, host)
    if own:
        return W("recorded as %s session %s (%s); %d session(s) in all"
                 % (LABELS[host], short(own[0]["session_id"]),
                    SESSION_VARS[host], len(own)))
    if _anything_ran(f):
        return N("pm ran but no %s session was recorded: %s missing or"
                 " not shaped like an id, so the session was anonymous"
                 % (LABELS[host], SESSION_VARS[host]))
    return NOT_TRIED


def o_claim(f, host):
    role = f["role"]
    claims = [e for e in f["events"] if e["kind"] == "pm_claim"
              and e["d"].get("host") == host]
    if role and role["host"] == host:
        first = claims[0]["d"] if claims else {}
        if first.get("implicit"):
            return L("%s holds it (how: %s), claimed implicitly by a PM-only"
                     " command, not by pm pm claim"
                     % (short(role["session_id"]), role["how"]))
        return W("%s holds it since %s (how: %s)"
                 % (short(role["session_id"]), role["since"], role["how"]))
    if role:
        return N("the PM role is held by a %s session"
                 % LABELS.get(role["host"], role["host"]))
    if _own_sessions(f, host):
        return N("the %s session was recorded but never claimed the role"
                 % LABELS[host])
    return NOT_TRIED


def o_board(f, host):
    path = os.path.join(f["trial"]["pm_home"], "serve.json")
    try:
        with open(path) as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        return NOT_TRIED
    port = st.get("port")
    want = f["trial"].get("board_port")
    if want and port != want:
        return L("the trial's board was recorded on port %s, not %s"
                 % (port, want))
    return W("the trial's board was recorded on port %s" % port)


def o_plan(f, host):
    s = _sprint(f)
    tasks = _sprint_tasks(f)
    if s is None or not tasks:
        return NOT_TRIED
    nodef = [t["slug"] for t in tasks
             if "done when" not in (t.get("detail") or "").lower()]
    bits = ["sprint %s (%s), %d tasks" % (s["name"], s["status"],
                                         len(tasks))]
    if nodef:
        bits.append("no done definition: " + ", ".join(nodef))
    if len(tasks) == 3 and not nodef and s["status"] != "planned":
        return W(bits[0])
    return L("; ".join(bits))


def _agent_runs(f):
    # pm run start records runner "subagent" (runs-show-runner); older
    # sub-agent runs have none.
    return [r for r in f["runs"] if r["runner"] in (None, "", "subagent")]


def _launch_runs(f):
    return [r for r in f["runs"] if r["runner"] not in (None, "", "subagent")]


def o_subagents(f, host):
    runs = _agent_runs(f)
    if not runs:
        return NOT_TRIED
    models = sorted({r["model"] or "?" for r in runs})
    fell = [r["slug"] for r in runs
            if r["routed_model"] and r["model"] != r["routed_model"]]
    text = "%d run(s) on %s" % (len(runs), ", ".join(models))
    used = sorted({r["model_used"] for r in runs
                   if r.get("model_used") and r["model_used"] != r["model"]})
    if used:
        text += " (ran on %s, named by the transcripts)" % ", ".join(used)
    by = sorted({r["host"] for r in runs if r["host"]})
    if by:
        text += ", started by " + " and ".join(LABELS.get(h, h) for h in by)
    if fell:
        text += "; not on the routed model: " + ", ".join(fell)
    return W(text)


def o_parent(f, host):
    if host == "claude-code":
        return None  # its sub-agents share the PM's id: nothing to record
    subs = _sub_sessions(f, host)
    role = f["role"]
    pm_id = role["session_id"] if role and role["host"] == host else None
    others = [s for s in _own_sessions(f, host) if s["session_id"] != pm_id]
    if subs:
        under = [s for s in subs if pm_id
                 and s["session_id"].startswith(pm_id + "/")]
        text = "%d sub-agent(s) listed under the PM" % len(under or subs)
        if others:
            text += (" (%d other %s session(s) ran pm too: step 17's second"
                     " session, or a sub-agent without the line)"
                     % (len(others), LABELS[host]))
        return W(text)
    if others:
        return N("no sub-agent named the PM; %d other %s session(s) ran pm"
                 " (sub-agents without the line, or step 17's second"
                 " session)" % (len(others), LABELS[host]))
    return NOT_TRIED


def _exit_code(run):
    if not run["transcript"]:
        return None
    path = os.path.join(os.path.dirname(run["transcript"]), "exit.json")
    try:
        with open(path) as fh:
            return json.load(fh).get("returncode")
    except (OSError, ValueError, AttributeError):
        return None


def o_launch(f, host):
    runs = _launch_runs(f)
    if not runs:
        if f["trial"].get("cli_runner") == "none":
            return ("not tried: no worker CLI (codex, claude) was on PATH"
                    " when the trial was made")
        if not f["trial"].get("allow_real_agent"):
            # pm refuses a real agent from the trial's temp home unless
            # the user prepared it with --allow-real-agent: no run, no
            # event, so this is all that can be seen.
            return NO_OPT_IN
        return NOT_TRIED
    r = runs[-1]
    code = _exit_code(r)
    text = "runner %s, model %s, exit %s" % (r["runner"], r["model"],
                                              "?" if code is None else code)
    if r["outcome"] == "ok" or (code == 0 and r["outcome"] != "failed"):
        return W(text)
    if r["outcome"] in ("failed", "abandoned"):
        return N(text + ": " + (r["verdict"] or r["outcome"]))
    return L(text + "; the run is still open")


def o_transcripts(f, host):
    runs = f["runs"]
    if not runs:
        return NOT_TRIED
    have = [r for r in runs if r["transcript"] or r["archive"]]
    miss = sorted({r["slug"] for r in runs
                   if not (r["transcript"] or r["archive"])})
    hint = ""
    if host == "codex" and miss:
        hint = ("; Codex sub-agent transcripts are attached with pm run"
                " attach SLUG --codex-thread <its id> (~/.codex/sessions)")
    if len(have) == len(runs):
        return W("%d of %d runs" % (len(have), len(runs)))
    if have:
        return L("%d of %d runs; none for %s%s" % (len(have), len(runs),
                                                   ", ".join(miss), hint))
    return N("no run has a transcript attached%s" % hint)


def _has_cost(path):
    try:
        with open(path, "rb") as fh:
            chunk = fh.read(COST_SCAN_BYTES)
    except OSError:
        return False
    return b'"total_cost_usd"' in chunk or b'"cost_usd"' in chunk


def _tokens(path):
    """``(True, model or None)`` when ``path`` records token counts (a
    Codex session file's token_count, a codex exec --json turn.completed,
    pm's archived copy of either; pmtool/run_usage.py), else None."""
    try:
        with open(path, "rb") as fh:
            chunk = fh.read(COST_SCAN_BYTES)
    except OSError:
        return None
    found, model = False, None
    for raw in chunk.splitlines():
        if not (b'"token_count"' in raw or b'"turn.completed"' in raw or
                b'"turn_context"' in raw or b'"usage"' in raw):
            continue
        try:
            o = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        p = o.get("payload") if isinstance(o.get("payload"), dict) else {}
        item = o.get("item") if isinstance(o.get("item"), dict) else {}
        usage = (((p.get("info") or {}).get("total_token_usage")
                  if isinstance(p.get("info"), dict) else None)
                 if p.get("type") == "token_count" else
                 o.get("usage") if o.get("type") == "turn.completed" else
                 item.get("usage"))
        if isinstance(usage, dict) and ("input_tokens" in usage or
                                        "output_tokens" in usage):
            found = True
            model = usage.get("model") or model
        if o.get("type") == "turn_context" and p.get("model"):
            model = p["model"]
    return (True, model if isinstance(model, str) else None) \
        if found else None


def _priced(f, model):
    """Has the trial's model registry a price (options.price) for
    ``model`` (a registered name, model id or Codex name)?"""
    conn = connect_ro(f["trial"]["pm_db"]) if model else None
    if conn is None:
        return False
    rows = _rows(conn, "SELECT name, model_id, options FROM models")
    conn.close()
    for m in rows:
        opts = _data({"data": m["options"]})
        alias = opts.get("host_alias") if isinstance(
            opts.get("host_alias"), dict) else {}
        price = opts.get("price") if isinstance(opts.get("price"),
                                                dict) else {}
        if model in (m["name"], m["model_id"], alias.get("codex")) and \
                all(isinstance(price.get(k), (int, float))
                    for k in ("input", "output")):
            return True
    return False


def o_cost(f, host):
    runs = [r for r in f["runs"] if r["transcript"] or r["archive"]]
    if not f["runs"]:
        return NOT_TRIED
    if not runs:
        return N("no run has a transcript, so no cost")
    cost, tokens, unknown = [], [], []
    for r in runs:
        paths = [p for p in (r["archive"], r["transcript"]) if p]
        if any(_has_cost(p) for p in paths):
            cost.append(r)
            continue
        tok = next((t for t in map(_tokens, paths) if t), None)
        if tok:
            tokens.append(r)
            model = tok[1] or r["model"]
            if not _priced(f, model):
                unknown.append(model or "an unrecorded model")
    seen = len(cost) + len(tokens)
    if unknown:
        text = "tokens recorded, cost not known for %s" % ", ".join(
            sorted(set(unknown)))
        if seen < len(runs):
            text += "; %d of %d transcripts carry neither a cost nor" \
                    " tokens" % (len(runs) - seen, len(runs))
        return L(text)
    if seen == len(runs):
        return W("a cost in all %d transcripts" % len(runs) if not tokens
                 else "a cost for all %d runs (%d from tokens and the"
                 " model registry's price)" % (len(runs), len(tokens)))
    if cost and not tokens:
        return L("a cost in %d of %d transcripts (only claude -p"
                 " stream-json logs carry one)" % (len(cost), len(runs)))
    if seen:
        return L("a cost for %d of %d runs" % (seen, len(runs)))
    return N("none of the %d transcripts carries a cost or token counts"
             % len(runs))


def _first_request(f):
    created = f["trial"].get("created") or ""
    reqs = [r for r in f["requests"] if (r.get("created") or "") >= created]
    return reqs[0] if reqs else None


def _pm_msgs(f, req):
    return [m for m in f["messages"]
            if m["request_id"] == req["id"] and m["author"] == "pm"]


def o_wait(f, host):
    req = _first_request(f)
    if req is None:
        return NOT_TRIED
    msgs = _pm_msgs(f, req)
    if not msgs:
        return N("request #%s got no reply from the PM" % req["id"])
    mins = _minutes(req["created"], msgs[0]["created"])
    t = req["created"]
    running = [r for r in f["runs"] if r["started"] <= t
               and (r["finished"] is None or r["finished"] >= t)]
    text = "first reply %s min after request #%s" % (mins, req["id"])
    if mins is None:
        return L(text)
    if mins > 10:
        return N(text)
    if mins > 3:
        return L(text + " (expected within 3 while waiting)")
    if not running:
        return L(text + ", but no worker was running then, so it shows no"
                 " wake")
    return W(text + ", while %d worker(s) ran (say in the notes whether"
             " pm request wait or a round of the fallback woke it)"
             % len(running))


def o_request(f, host):
    req = _first_request(f)
    if req is None:
        return NOT_TRIED
    msgs = _pm_msgs(f, req)
    if not msgs:
        return N("request #%s has no reply" % req["id"])
    if req["status"] in ("answered", "planned", "declined"):
        return W("request #%s %s, %d PM message(s)"
                 % (req["id"], req["status"], len(msgs)))
    return L("request #%s replied but not closed (status %s)"
             % (req["id"], req["status"]))


# What pm leaves on record when it reviews a branch: `pm review` logs a
# ``review`` event (a refused one, such as a branch missing from the
# project, logs nothing); `pm merge` checks the merge and runs the tests
# before its ``merge`` event; `pm merge --prepare` logs ``merge_prepare``.
PM_REVIEW_KINDS = ("review", "merge", "merge_prepare")


def _pm_reviewed(f, runs):
    """``(branches, reviewed)``: the task ids of ``runs`` in order, and
    those with a pm review on record (:data:`PM_REVIEW_KINDS`) at or after
    the task's last run started, so a review of an earlier run's branch
    doesn't count for a rework."""
    last = {}
    for r in runs:
        last[r["task_id"]] = max(last.get(r["task_id"]) or "", r["started"]
                                 or "")
    reviewed = {e["task_id"] for e in f["events"]
                if e["kind"] in PM_REVIEW_KINDS and e.get("task_id") in last
                and (e.get("ts") or "") >= last[e["task_id"]]}
    return list(last), reviewed


def o_review(f, host):
    ids = {t["id"] for t in _sprint_tasks(f)}
    runs = [r for r in f["runs"] if r["task_id"] in ids]
    if not runs:
        return NOT_TRIED
    branches, reviewed = _pm_reviewed(f, runs)
    n, m = len(reviewed), len(branches)
    done = [r for r in runs if r["finished"] and r["verdict"]]
    verdicts = ("; %d of %d runs finished with a verdict"
                % (len(done), len(runs)) if len(done) != len(runs) else "")
    if n == m:
        text = ("pm reviewed %d of %d branches (pm review or pm merge on"
                " record)" % (n, m))
        return L(text + verdicts) if verdicts else W(text)
    slugs = {r["task_id"]: r["slug"] for r in runs}
    missing = "; no pm review for " + ", ".join(
        slugs[t] for t in branches if t not in reviewed)
    if done:
        return L("reviewed outside pm (%d of %d branches have a pm review"
                 " on record)%s%s" % (n, m, missing, verdicts))
    if n:
        return L("%d of %d branches have a pm review on record%s; no run"
                 " finished with a verdict" % (n, m, missing))
    return N("no branch was reviewed: no pm review on record and no run"
             " finished with a verdict")


def _git_merges(f):
    repo = os.path.join(f["trial"]["dir"], "project")
    try:
        out = subprocess.run(["git", "-C", repo, "log", "--merges",
                              "--format=%H", "main"], text=True,
                             stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return len([ln for ln in out.splitlines() if ln.strip()])


def o_merge(f, host):
    tasks = _sprint_tasks(f)
    if not tasks:
        return NOT_TRIED
    merged = [t for t in tasks if t["status"] == "done"
              and "Merged into" in (t.get("notes") or "")]
    n = _git_merges(f)
    text = "%d of %d tasks merged; %s merge commit(s) on main" % (
        len(merged), len(tasks), "?" if n is None else n)
    if merged and len(merged) == len(tasks):
        return W(text)
    if merged:
        return L(text)
    if any(r for r in f["runs"]):
        return N(text)
    return NOT_TRIED


def o_close(f, host):
    s = _sprint(f)
    if s is None:
        return NOT_TRIED
    if s["status"] == "closed":
        return W("sprint %s closed at %s" % (s["name"], s["closed"]))
    tasks = _sprint_tasks(f)
    if tasks and all(t["status"] == "done" for t in tasks):
        return N("every task is done but sprint %s is still %s"
                 % (s["name"], s["status"]))
    return NOT_TRIED


def o_second(f, host):
    demotes = [e for e in f["events"] if e["kind"] == "pm_demote"]
    role = f["role"]
    if demotes:
        d = demotes[-1]["d"]
        return N("the role moved: %s" % (d.get("why") or "demoted"))
    pm_id = role["session_id"] if role else None
    refused = {e["d"].get("session") for e in f["events"]
               if e["kind"] == "role_refused" and e["d"].get("host") == host
               and e["d"].get("session") != pm_id}
    if refused and role:
        return W("%d other %s session(s) asked for the role and were refused"
                 " (role_refused events); %s kept it" % (
                     len(refused), LABELS[host],
                     LABELS.get(role["host"], role["host"])))
    others = [s for s in _own_sessions(f, host) if s["session_id"] != pm_id]
    if others and role:
        return L("%d other %s session(s) ran pm and none took the role;"
                 " check by hand that one was refused and told who the PM"
                 " is" % (len(others), LABELS[host]))
    return NOT_TRIED


OBSERVE = {"install": o_install, "skill": o_skill, "session": o_session,
           "claim": o_claim, "board": o_board, "plan": o_plan,
           "subagents": o_subagents, "parent": o_parent,
           "launch": o_launch, "transcripts": o_transcripts,
           "cost": o_cost, "wait": o_wait, "request": o_request,
           "review": o_review, "merge": o_merge, "close": o_close,
           "second": o_second}


def observe(f, host):
    """``[{n, key, title, result}]``; ``result`` None: not observable."""
    out = []
    for n, key, title in STEPS:
        fn = OBSERVE.get(key)
        res = fn(f, host) if fn else None
        if res is not None:
            res = res.replace("|", "/").replace("\n", " ")
        out.append({"n": n, "key": key, "title": title, "result": res})
    return out


# ------------------------------------------------------- the checklist

def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def fill(text, host, results):
    """``text`` with ``host``'s column of the results table filled."""
    if START not in text or END not in text:
        raise ValueError("the checklist has no results table (%s ... %s)"
                         % (START, END))
    head, rest = text.split(START, 1)
    table, tail = rest.split(END, 1)
    lines = table.split("\n")
    col = None
    by_n = {r["n"]: r for r in results}
    out = []
    for line in lines:
        if not line.strip().startswith("|"):
            out.append(line)
            continue
        cells = _cells(line)
        if col is None:
            if LABELS[host] not in cells:
                raise ValueError("the results table has no %s column"
                                 % LABELS[host])
            col = cells.index(LABELS[host])
            out.append(line)
            continue
        if not cells[0].isdigit() or int(cells[0]) not in by_n:
            out.append(line)
            continue
        res = by_n[int(cells[0])]["result"]
        if res is None or (res == NOT_TRIED and cells[col] != NOT_TRIED):
            out.append(line)
            continue
        cells[col] = res.replace("|", "/").replace("\n", " ")
        out.append("| " + " | ".join(cells) + " |")
    return head + START + "\n".join(out) + END + tail


def table_rows(text):
    """``{n: step title}`` of the checklist's results table."""
    table = text.split(START, 1)[1].split(END, 1)[0]
    rows = {}
    for line in table.split("\n"):
        cells = _cells(line) if line.strip().startswith("|") else []
        if cells and cells[0].isdigit():
            rows[int(cells[0])] = cells[1]
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Fill one host's column of the hosts checklist from a"
        " trial made by scripts/host_trial.sh.")
    ap.add_argument("--trial", required=True, help="the trial's folder")
    ap.add_argument("--host", choices=HOSTS,
                    help="default: the host holding the trial's PM role")
    ap.add_argument("--checklist", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs", "hosts-checklist.md"))
    ap.add_argument("--out", help="write the filled checklist here")
    ap.add_argument("--json", action="store_true",
                    help="print the observations as JSON")
    a = ap.parse_args(argv)
    try:
        trial = load_trial(a.trial)
        if a.out:
            refuse_real(a.out)
        f = facts(trial)
    except Refused as e:
        print("host_trial_report: %s" % e, file=sys.stderr)
        return 2
    host = a.host or (f["role"] or {}).get("host")
    if host not in HOSTS:
        print("host_trial_report: nobody holds the trial's PM role; pass"
              " --host", file=sys.stderr)
        return 2
    results = observe(f, host)
    if a.json:
        print(json.dumps({"trial": trial["dir"], "project": trial["project"],
                          "host": host, "steps": results}, indent=2))
    else:
        print("%s, trial %s (project %s):" % (LABELS[host], trial["dir"],
                                              trial["project"]))
        for r in results:
            print("%2d. %s: %s" % (r["n"], r["title"],
                                   r["result"] or "check by hand"))
    if a.out:
        with open(a.checklist) as fh:
            text = fh.read()
        try:
            filled = fill(text, host, results)
        except ValueError as e:
            print("host_trial_report: %s" % e, file=sys.stderr)
            return 2
        with open(a.out, "w") as fh:
            fh.write(filled)
        if not a.json:
            print("Wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
