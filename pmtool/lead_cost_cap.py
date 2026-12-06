"""A Codex squad lead's cost cap, enforced by pm (task codex-lead-cost-cap;
docs/hosts.md, "Squad leads on Codex").

Codex has no ``--max-budget-usd``, so pm holds a Codex lead to its cap
(``pm squad launch|resume --budget``, else a QA squad's project QA cap,
:func:`pmtool.qa.lead_budget`) itself, from facts it already has, with
no model in the loop:

**What counts.** What the lead's current run spent: its own tokens, read
from its ``codex exec --json`` log after the byte offset where this run
started (``turn.completed`` counts, :mod:`pmtool.run_usage`), priced from
the model registry (``options.price``); plus the cost of every worker
this lead launched during this run (``pm worker launch`` run by a lead
records ``lead_squad`` on the run's ``run_start`` event; the runs of
squad NAME's lead since this run started are this run's, since a squad
has one lead at a time): a Claude worker's ``total_cost_usd``, a Codex
worker's tokens at its model's price. A running Claude worker counts what
its log has said so far.

**This run.** A Claude lead's ``--max-budget-usd`` holds for one
``claude -p`` process, so a resume (or a wake) starts again from zero:
here too, a run is one launch, resume or wake of the lead, and its budget
is the one that run was started with (:func:`pmtool.squad_runtime._budget`).

**Who notices.** The wrapper pm already runs around the lead
(``worker_wrap.py``, which holds its time limit) runs
``pmtool/lead_cost_check.py`` every :data:`CHECK_EVERY` seconds while the
lead runs; at the cap it stops the lead as at the time limit (its process
group, SIGTERM then SIGKILL) and the exit record says ``cost_cap``, which
gives the stop reason ``budget``, a Claude lead's words for it. So the
cap holds within :data:`CHECK_EVERY` seconds whether or not anyone runs a
command, the board is open or the lead cooperates. ``pm worker launch``
by the lead checks the same sum first, and refuses at the cap
(:data:`pmtool.pm_gate.LEAD_OVER_CAP`). Workers already running keep
running (a launched worker has its own session, as when the lead is
stopped by hand); their cost still counts in what the run spent.

**Prices.** A capped launch on a Codex model with no price is refused
(:data:`pmtool.pm_gate.CAP_UNPRICED`); only the user, at a terminal, may
run it with ``--no-budget`` and an explicit ``--max-minutes``. A capped
lead's worker on a model whose cost pm can't count is refused
(:data:`pmtool.pm_gate.LEAD_WORKER_UNPRICED`). Standard library only.
"""

import json
import os
import sys

CHECK_EVERY = 30.0      # seconds between the wrapper's checks
CHECK_STOP = 3          # worker_wrap.CHECK_STOP: "stop the runner"
CHECK_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "lead_cost_check.py")


def usd(v):
    """``$1.25`` (at most 4 decimals)."""
    return "$" + ("%.4f" % (v or 0)).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- prices

def priced(conn, model):
    """Whether registry model ``model`` has a price (:mod:`run_usage`)."""
    from pmtool import run_usage
    return run_usage.find_price(conn, model)[1] is not None


def worker_unpriced(conn, m, fmt):
    """Why pm can't count the cost of a worker on registry row ``m`` with
    log format ``fmt``, or None when it can."""
    if fmt == "stream-json":
        return None         # Claude records its cost
    if fmt == "codex-json":
        return None if priced(conn, m["name"]) else \
            "no price in the model registry"
    return "its runner records no cost or tokens"


# ---------------------------------------------------------------- spend

def current_run(st, exit_file=None):
    """The lead's run record (``st["runs"]``): the one whose exit record
    is ``exit_file``, else the latest; None when there is none."""
    runs = [r for r in (st.get("runs") or []) if isinstance(r, dict)]
    if exit_file is not None:
        runs = [r for r in runs if r.get("exit_file") == exit_file]
    return runs[-1] if runs else None


def lead_cost(conn, st, run):
    """``(usd, tokens)`` of the lead's own tokens in run ``run``: its log
    after the run's offset, at its model's price (usd None: no price)."""
    from pmtool import run_usage
    from pmtool import squad_lead_codex as lc
    tally = run_usage.Tally()
    for ev in lc._events(st.get("log"), run.get("offset") or 0):
        tally.feed(ev)
    u = tally.usage()
    if not u:
        return 0.0, None
    d = run_usage.describe(conn, u, st.get("model"))
    return d["cost_usd"], {k: d[k] for k in run_usage.KEYS}


def worker_runs(conn, project, squad, since):
    """The ``run_start`` data of the workers squad ``squad``'s lead
    launched since ``since`` (a timestamp), with ``slug``: one statement."""
    rows = conn.execute(
        "SELECT t.slug, e.data FROM events e JOIN tasks t ON t.id ="
        " e.task_id WHERE e.project = ? AND e.kind = 'run_start' AND"
        " e.ts >= ? AND json_valid(e.data) AND"
        " json_extract(e.data, '$.lead_squad') = ? ORDER BY e.id",
        (project, since, squad)).fetchall()
    out = []
    for slug, raw in rows:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(dict(d, slug=slug))
    return out


def worker_cost(conn, d):
    """What worker run ``d`` (its ``run_start`` data) has cost so far, or
    None when pm can't count it."""
    path, fmt = d.get("transcript"), d.get("format")
    if fmt == "stream-json":
        from pmtool import squad_runtime as sr
        return sr.session_totals(path).get("cost_usd") or 0.0
    if fmt == "codex-json":
        from pmtool import run_usage
        u = run_usage.scan(path)
        if not u:
            return 0.0
        return run_usage.describe(conn, u, d.get("model"))["cost_usd"]
    return None


def spend(conn, project, squad, st=None, exit_file=None):
    """What the current run of squad ``squad``'s Codex lead spent against
    its cap: ``{budget, spent, lead_usd, workers_usd, workers, unknown,
    since, over, text}`` (``unknown``: the slugs of workers pm can't
    count, or ``lead`` for the lead itself), or None when the lead is not
    a capped Codex lead (``st``: its state file, read when None;
    ``exit_file``: the run to count, default the latest)."""
    from pmtool import squad_lead_codex as lc
    from pmtool import squad_runtime as sr
    st = sr.read_state(project, squad) if st is None else st
    budget = st.get("budget")
    if st.get("host") != lc.HOST_CODEX or budget is None:
        return None
    run = current_run(st, exit_file)
    if run is None or not run.get("started"):
        return None
    lead_usd = lead_cost(conn, st, run)[0]
    unknown = [] if lead_usd is not None else ["lead"]
    workers, total = 0, 0.0
    for d in worker_runs(conn, project, squad, run["started"]):
        c = worker_cost(conn, d)
        workers += 1
        if c is None:
            unknown.append(d["slug"])
        else:
            total += c
    spent = round((lead_usd or 0.0) + total, 6)
    out = {"budget": budget, "spent": spent,
           "lead_usd": lead_usd, "workers_usd": round(total, 6),
           "workers": workers, "unknown": unknown, "since": run["started"],
           "over": spent >= budget}
    out["text"] = spend_text(out)
    return out


def spend_text(s):
    """"This run spent $0.42 of its $20 budget ($0.30 the lead's tokens,
    $0.12 its 2 workers)." (pm squad ps, the squad's page)"""
    text = "This run spent %s of its %s budget (%s the lead's tokens, %s " \
        "its %d worker%s)" % (usd(s["spent"]), usd(s["budget"]),
                              usd(s["lead_usd"]), usd(s["workers_usd"]),
                              s["workers"], "" if s["workers"] == 1 else "s")
    if s["unknown"]:
        text += "; not counted: %s" % ", ".join(s["unknown"])
    return text + "."


# ---------------------------------------------------------------- refusals

def worker_refusal(conn, project, squad, slug, m=None, fmt=None):
    """For ``pm worker launch SLUG`` run by squad ``squad``'s lead: why it
    is refused under the lead's cost cap (spent at or past it; with ``m``
    and ``fmt``, a worker whose cost pm can't count), or None."""
    from pmtool import pm_gate
    s = spend(conn, project, squad)
    if s is None:
        return None
    if s["over"]:
        return pm_gate.LEAD_OVER_CAP.format(slug=slug, mine=squad,
                                            spent=usd(s["spent"]),
                                            budget=usd(s["budget"]))
    why = worker_unpriced(conn, m, fmt) if m is not None else None
    if why:
        return pm_gate.LEAD_WORKER_UNPRICED.format(
            slug=slug, model=m["name"], why=why, mine=squad,
            budget=usd(s["budget"]))
    return None


def launch_refusal(conn, name, model, budget, would_be, max_minutes_flag,
                   verb="launched"):
    """The price check of a Codex lead's launch, resume or wake on
    registry model ``model``: None when it may run; else the refusal.
    ``budget``: this run's cap (None: none); ``would_be``: the cap it
    would have but for ``--no-budget`` (a QA squad's cap, a stored one;
    None: none); ``max_minutes_flag``: ``--max-minutes`` as given (None:
    not given). Only the user, at a terminal, runs such a lead uncapped,
    and only with an explicit time limit."""
    from pmtool import pm_gate, plugin_trust, ref_fence
    if budget is None and would_be is None:
        return None
    if priced(conn, model):
        return None
    why = plugin_trust.trust_problem()
    if budget is None and why is None:
        if max_minutes_flag is None:
            return pm_gate.CAP_UNPRICED_NO_LIMIT.format(
                name=name, verb=verb, model=model)
        return None
    tail = pm_gate.CAP_UNPRICED_USER if ref_fence.for_user() else \
        pm_gate.CAP_UNPRICED_AGENT.format(why=why or "not at a terminal")
    return pm_gate.CAP_UNPRICED.format(
        name=name, verb=verb, model=model,
        budget=usd(budget if budget is not None else would_be), tail=tail)


# ---------------------------------------------------------------- wrapper

def wrap_args(project, squad, exit_file):
    """The wrapper's ``--check`` options for a capped Codex lead's run."""
    from pmtool import db, paths
    check = [sys.executable, "-I", CHECK_SCRIPT, project, squad, exit_file,
             paths.state_dir(), str(db.db_path()), os.path.expanduser("~")]
    return ["--check", json.dumps(check), "--check-every",
            str(CHECK_EVERY)]


def check(conn, project, squad, exit_file):
    """The wrapper's check: ``(stop, report)``; stop when the run whose
    exit record is ``exit_file`` spent its budget."""
    s = spend(conn, project, squad, exit_file=exit_file)
    if s is None or not s["over"]:
        return False, None
    return True, {k: s[k] for k in ("budget", "spent", "lead_usd",
                                    "workers_usd", "workers")}
