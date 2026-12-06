"""A store with one squad per lead state, for the Squads list's checks
(tests/test_squads_list_rows.py) and its screenshots.

Built with the seeding helpers of tests/test_squads_page_data.py (the
leads are rows, state files, logs and exit records; ``ps`` is faked), so
the states are the server's own, not page fixtures. Project ``demo`` holds
the mock's squads (docs/design/mocks/squads/data.js): design (waiting for
you), docs (can't check now), mobile (not started), plugins (running), qa
(has work again), release (ended early), theory (stopped), the supervisor's
tasks and the archived spike. Project ``every`` holds the other states:
turn limit, budget, error, can't be woken, starting, waking up, stopping,
and has work again after a Stop with a task in progress. Project ``types``
holds a squad of each squad type case (tests/test_squads_page_type.py):
each built-in type, a type of the user's not accepted (its text full of
tags, quotes and a script element), one changed since it was accepted, a
research squad without its web grant and one with it, and a missing
type (see :data:`TYPES`). Project ``override`` has a writing override
waiting for acceptance.

Nothing real is started and nothing outlives the test: the patches are
undone by the caller's cleanup."""

import json
import os
import subprocess
import time
import types
from pathlib import Path
from unittest import mock

from pmtool import (db, launch_claim, squad_actions, squad_archive,
                    squad_messages, squad_reach, squad_runtime, squad_spend,
                    squad_state, squads)
from tests import test_squads_page_data as tpd

SPRINT = "Sprint 21"
TURNS = 400                 # the turn cap stored for squad turns
# Why squad far's last wake failed: the launch's refusal, as a wake logs it.
FAR_WHY = ("squad far wasn't launched: type research of squad far asks for web access (WebFetch, "
           "WebSearch), which you haven't granted to this squad: run `pm squad grant far web` yourself "
           "in a terminal to grant it, or give the squad another type")
FAR_SHORT = ("type research of squad far asks for web access (WebFetch, WebSearch), which you haven't "
             "granted to this squad")
UNKNOWN = {"docs"}          # squads whose liveness check "fails"
STOP_TOKEN = "seeded-stop"  # a board Stop that stays under way


def iso(ago_s):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago_s))


def patches(procs):
    """The fakes the seeded store needs while it is served: ``ps``, the
    unknown liveness of :data:`UNKNOWN`, the board Stop under way."""
    real_checks, real_live = squads.lead_checks, squad_actions.live

    def checks(sqs, ttl=0, sts=None):
        out = real_checks(sqs, ttl, sts)
        for n in UNKNOWN:
            if n in out:
                out[n] = (True, False)
        return out

    def live(rec, now=None):
        return bool(rec) and rec.get("token") == STOP_TOKEN or real_live(rec, now)
    return [mock.patch.object(subprocess, "run", procs.run),
            mock.patch.object(squad_runtime, "pid_exists",
                              lambda pid: bool(pid) and pid in procs.live),
            mock.patch.object(squads, "lead_checks", checks),
            mock.patch.object(squad_actions, "live", live)]


def _seeder(conn, tmp, procs):
    return types.SimpleNamespace(conn=conn, tmp=tmp, procs=procs, next_pid=910100)


def _lead(s, name, ago, **kw):
    """A lead run that ended (or started, when alive) ``ago`` seconds ago."""
    if "exit" in kw and kw["exit"] is not None:
        kw["exit"] = dict({"ended": iso(ago)}, **kw["exit"])
    out = tpd.PageDataCase.lead(s, name, **kw)
    st = squad_runtime.read_state(tpd.P, name)
    st["started"] = iso(ago)
    squad_runtime.write_state(tpd.P, name, st)
    # Last active then, not when the seed wrote it: the log and the event.
    t = time.time() - ago
    os.utime(out["log"], (t, t))
    with s.conn:
        s.conn.execute("UPDATE events SET ts = ? WHERE id = (SELECT MAX(id) FROM events WHERE project = ?"
                       " AND kind LIKE 'squad_%')", (iso(ago), tpd.P))
    return out


def cost(c):
    return [tpd.result(cost=c)]


def seed(conn, tmp, procs):
    """Both projects, in ``conn``'s store; ``tmp`` holds the leads' files."""
    s = _seeder(conn, tmp, procs)
    for p in ("demo", "every"):
        db.upsert_project(conn, p)
        db.add_sprint(conn, p, SPRINT)
        db.start_sprint(conn, p, SPRINT)
        db.add_sprint(conn, p, "Sprint 20")
    with mock.patch.object(tpd, "P", "demo"):
        _demo(s)
    with mock.patch.object(tpd, "P", "every"):
        _every(s)
    _types(s)
    _override(s)


def squad(s, name, goal, *tasks):
    squads.add_squad(s.conn, tpd.P, name, goal=goal)
    for t in tasks:
        slug, title, status = t[:3]
        sprint = t[3] if len(t) > 3 else SPRINT
        db.add_task(s.conn, tpd.P, slug, title, sprint=sprint, squad=name)
        if status != "backlog":
            db.update_task(s.conn, tpd.P, slug, status=status)
    return name


def _demo(s):
    c = s.conn
    squad(s, "design", "Board design passes: one look across every surface, light and dark",
          ("de-rows", "Squads list: rows", "backlog"), ("de-head", "Squad page head", "backlog"),
          ("de-rev", "Header icons", "review"), ("de-d1", "Tokens", "done"), ("de-d2", "Chips", "done"))
    # Moved to review for the user to accept: only owner you needs you
    # (db.needs_you, needs-you-count-follows-owner-rule).
    db.update_task(c, "demo", "de-rev", owner="you")
    _lead(s, "design", 7200, exit={}, results=cost(38.2))
    squad_messages.ask(c, "demo", "design", {"questions": [{
        "header": "Layout", "question": "Rows or cards for the Squads list?",
        "options": [{"label": "Rows", "description": "one per squad"},
                    {"label": "Cards", "description": "a grid"}]}]})
    with c:   # asked two hours ago
        c.execute("UPDATE squad_messages SET created = ? WHERE kind = 'question'", (iso(7200),))
    squad(s, "docs", "Keep the agent reference and the storage notes true",
          ("do-1", "Storage notes for schema v19", "in_progress"), ("do-2", "Squads section", "review"),
          ("do-3", "Reference rows", "done"))
    _lead(s, "docs", 180, alive=True, results=cost(17.35))
    squad(s, "mobile", "Every page works on a phone, one hand, 390 px",
          ("mo-1", "Phone layout for Roadmap", "backlog"), ("mo-2", "Phone layout for Insights", "backlog"))
    squad(s, "plugins", "Plugin API and the Knowledge base plugin",
          ("pl-1", "Plugin settings page", "in_progress"), ("pl-2", "Hook timeouts", "in_progress"),
          ("pl-3", "Plugin docs", "backlog"), ("pl-4", "Plugin loader", "done"))
    _lead(s, "plugins", 1500, alive=True, results=cost(61.05))
    squad(s, "qa", "Test each sprint's work from your side, at the sprint's end",
          ("qa-1", "QA pass: the board", "backlog"), ("qa-2", "QA pass: the CLI", "backlog"),
          ("qa-3", "QA pass: squads", "backlog"))
    _lead(s, "qa", 2 * 86400, exit={}, results=cost(251.4))
    squad(s, "release", "Release tooling: one command cuts a version",
          ("re-1", "Release notes from fragments", "in_progress"), ("re-2", "Tag and push check", "in_progress"),
          ("re-3", "Version bump", "backlog"), ("re-4", "Changelog check", "done"))
    _lead(s, "release", 2400, exit={"returncode": 0}, results=cost(22.8))
    squad(s, "theory", "A paper on running a PM as a skill: prior work and results",
          ("th-1", "Prior work", "done", "Sprint 20"), ("th-2", "Results", "done", "Sprint 20"))
    _lead(s, "theory", 2 * 86400, exit={}, results=cost(48.9))
    squad(s, "spike", "Find out how squad leads run headless")
    _lead(s, "spike", 4 * 86400, exit={}, results=cost(9.4))
    squad_archive.archive(c, "demo", "spike", yes=True, caller=squad_messages.board_caller())
    # The supervisor's tasks: one needs you, one waits on the PM.
    for slug, title, status, owner in (("sv-1", "Merge queue", "in_progress", None),
                                       ("sv-2", "Review the release plan", "review", "you"),
                                       ("sv-3", "Pick a licence", "blocked", "pm"),
                                       ("sv-4", "CI on PRs", "backlog", None), ("sv-5", "Docs site", "done", None)):
        db.add_task(c, "demo", slug, title, sprint=SPRINT)
        db.update_task(c, "demo", slug, status=status, **({"owner": owner} if owner else {}))


def _every(s):
    c = s.conn
    squad(s, "broke", "Error", ("br-1", "Broken one", "backlog"))
    _lead(s, "broke", 900, exit={"returncode": 1},
          results=[tpd.result("error_during_execution", "model_error", cost=3.2)])
    squad(s, "far", "Unreachable", ("fa-1", "Far task", "backlog"))
    _lead(s, "far", 600, exit={})
    db.log_event(c, "every", "squad_wake", None, {
        "squad": "far", "squad_id": squads.get_squad(c, "every", "far")["id"], "ok": False,
        "why": FAR_WHY, "first": 1, "upto": 1})
    squad(s, "halted", "Stopped from the board", ("ha-1", "Half done", "in_progress"),
          ("ha-2", "Next one", "backlog"))
    _lead(s, "halted", 300, exit={"returncode": 0, "signals_received": ["SIGINT"]},
          results=[tpd.result("error_during_execution", "aborted_tools", cost=5.5)])
    squad(s, "money", "Budget", ("mn-1", "Costly", "backlog"))
    _lead(s, "money", 1200, exit={"returncode": 1}, budget=20.0,
          results=[tpd.result("error_max_budget_usd", "budget_exhausted", cost=20.1)])
    squad(s, "start", "Starting")
    s.claim = launch_claim.claim(c, "every", "squad", "start")
    squad(s, "stopping", "Stopping", ("st-1", "Being stopped", "in_progress"))
    _lead(s, "stopping", 800, alive=True, results=cost(2.0))
    with c:
        c.execute("INSERT OR REPLACE INTO prefs (scope, project, key, value, updated) VALUES"
                  " ('project', ?, ?, ?, ?)",
                  ("every", launch_claim.key("board", "stopping"),
                   json.dumps({"token": STOP_TOKEN, "action": "stop", "started": iso(5)}), iso(5)))
    squad(s, "turns", "Turn limit", ("tu-1", "Long one", "backlog"))
    _lead(s, "turns", 3000, exit={"returncode": 1},
          results=[tpd.result("error_max_turns", "max_turns", cost=12.0)])
    st = squad_runtime.read_state("every", "turns")   # its stored turn cap
    st["max_turns"] = TURNS
    squad_runtime.write_state("every", "turns", st)
    squad(s, "wake", "Waking")
    _lead(s, "wake", 700, exit={})
    # A pending wake that is still open: woken, the lead not yet running.
    squad_reach._add_pending(c, "every", squads.get_squad(c, "every", "wake"), 1, 1)


# A type of the user's whose text must show as characters, never markup.
HOSTILE = """---
description: Plans an event <b>bold</b> & "quoted" 'too'
delivers: document
review: checklist, user
---
## Lead

Plan the event. <script>window.__typeXss = 1</script> Say "hello" & 'bye'.
<img src=x onerror="window.__typeXss = 2">

## Worker

Write <em>plans</em> in Markdown & keep "quotes".

## Done when

- The plan has a date <i>and</i> a venue.
"""
PROPOSAL = HOSTILE.replace("Plans an event", "Writes a proposal").replace("Plan the event.", "Write it.")
# squad -> (stored type or None for the default, granted tools)
TYPES = {"app": (None, []), "check": ("qa", []), "looks": ("design", []),
         "survey": ("research", ["web"]), "paper": ("writing", []),
         "party": ("event", []), "pitch": ("proposal", []), "web": ("research", []),
         "handbook": ("handbook", [])}


PRESS_DESCRIPTION = "Repository writing override for press"
PRESS_REASON = "its type writing comes from the repository's file and is not accepted yet"


def init_type_repo(tmp, project, override=False):
    from pmtool import squad_types

    repo = Path(tmp) / project
    if not repo.exists():
        subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=30)
    if override:
        dest = repo / ".pm/templates/squads/writing.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        original = Path(squad_types.BUILTIN_DIR, "writing.md").read_text(encoding="utf-8")
        lines = original.splitlines(keepends=True)
        lines[1] = "description: " + PRESS_DESCRIPTION + "\n"
        dest.write_text("".join(lines), encoding="utf-8")
    return repo


def _override(s):
    c, p = s.conn, "override"
    from pmtool import squad_type_use
    db.upsert_project(c, p)
    squads.add_squad(c, p, "press")
    squad_type_use.set_type(c, p, "press", "writing")
    db.log_event(c, p, "project", data={"repo": str(init_type_repo(s.tmp, p, override=True))})


def _types(s):
    """Project ``types``: :data:`TYPES`. ``event`` is the user's and not
    accepted; ``proposal`` the user's, accepted at another digest
    (changed); ``handbook`` exists nowhere the board looks."""
    from pmtool import squad_grants, squad_type_use, squad_types
    c, p = s.conn, "types"
    db.upsert_project(c, p)
    db.log_event(c, p, "project", data={"repo": str(init_type_repo(s.tmp, p))})
    db.add_sprint(c, p, SPRINT)
    db.start_sprint(c, p, SPRINT)
    d = squad_types.user_dir()
    os.makedirs(d, exist_ok=True)
    for name, text in (("event", HOSTILE), ("proposal", PROPOSAL)):
        with open(os.path.join(d, name + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
    squad_grants.accept(c, p, {"name": "proposal", "digest": "sha256:" + "0" * 64, "origin": "user",
                               "path": os.path.join(d, "proposal.md")})
    for name, (kind, tools) in sorted(TYPES.items()):
        squads.add_squad(c, p, name, goal="Squad of type %s" % (kind or "build (none set)"))
        db.add_task(c, p, name + "-1", "First task of " + name, sprint=SPRINT, squad=name)
        if kind:
            squad_type_use.set_type(c, p, name, kind)
        if tools:
            squad_grants.set_grants(c, p, name, tools, "squad_grant", tools[0])


# The words each seeded squad shows: (state key, word, action label or None).
EXPECT = {
    "demo": {"design": ("waiting", "Waiting for you", "Answer"),
             "docs": ("unknown", "Can't check now", None),
             "mobile": ("not_started", "Not started", "Start"),
             "plugins": ("running", "Running", None),
             "qa": ("has_work", "Has work again", "Resume"),
             "release": ("ended_early", "Ended early", "Resume"),
             "theory": ("stopped", "Stopped", None)},
    "every": {"broke": ("error", "Stopped by an error", "Resume"),
              "far": ("unreachable", "Can't be woken", "See why"),
              "halted": ("has_work", "Has work again", "Resume"),
              "money": ("budget", "Hit its budget", "Resume"),
              "start": ("starting", "Starting", None),
              "stopping": ("stopping", "Stopping", None),
              "turns": ("max_turns", "Hit its turn limit", "Resume"),
              "wake": ("waking", "Waking up", None)},
}


def fresh_caches():
    squads.clear_liveness_cache()
    squad_spend.clear()
    squad_state._UNKNOWN_SINCE.clear()


def store(tmp):
    """(db path, env patch, FakeProcs) for a seeded store under ``tmp``."""
    path = os.path.join(tmp, "pm.db")
    env = mock.patch.dict(os.environ, {
        "PM_DB": path, "PM_HOME": os.path.join(tmp, "home"), "PM_NO_PLUGINS": "1",
        "PM_CLAUDE_BIN": os.path.join(tmp, "no-claude")})
    return path, env, tpd.FakeProcs()
