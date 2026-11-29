#!/usr/bin/env python3
"""A fake ``claude`` for qa-s18-security: the roadmap's product owner run
(``--name roadmap-<project>``), writing planted fake secrets (from
``$QA18_PLAN``, JSON) into everything the owner writes. Never calls a
model. Copied to ``<tmp>/bin/claude`` (``PM_CLAUDE_BIN``) by
scripts/qa/s18_security_lib.World18.

Plan keys: ``mode`` ``write`` (pm roadmap say, ask, item add and item
update with the planted texts, then a result) or ``fail`` (plain text
with a secret, a stderr tail with a key block, exit 3 without writing);
``say``, ``question``, ``option``, ``title``, ``goal``, ``rationale``,
``update``, ``text``, ``stderr``, ``result``. ``pm`` is ``$QA18_PY
$QA18_PM`` (this worktree's ``bin/pm``).
"""
import json
import os
import subprocess
import sys

argv = sys.argv[1:]
sid = argv[argv.index("--resume" if "--resume" in argv else "--session-id")
           + 1]
name = argv[argv.index("--name") + 1]           # roadmap-<project>
project = name[len("roadmap-"):]
plan = json.loads(os.environ.get("QA18_PLAN") or "{}")
turn = [0]


def out(ev):
    ev.setdefault("session_id", sid)
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def pm(*args):
    cmd = [os.environ.get("QA18_PY", sys.executable), os.environ["QA18_PM"],
           "-p", project] + list(args)
    turn[0] += 1
    tid = "t%d" % turn[0]
    out({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tid, "name": "Bash",
         "input": {"command": "pm -p %s %s" % (project, " ".join(args))[:300]}}]}})
    r = subprocess.run(cmd, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    out({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid,
         "is_error": r.returncode != 0, "content": r.stdout + r.stderr}]}})
    if r.returncode:
        sys.stderr.write("pm failed: %s\n" % r.stderr[-800:])
    return r


def text(t):
    out({"type": "assistant", "message": {"content": [{"type": "text",
                                                         "text": t}]}})


out({"type": "system", "subtype": "init", "model": "fake",
     "permissionMode": "dontAsk"})
if plan.get("mode") == "fail":
    text(plan.get("text", ""))
    sys.stderr.write(plan.get("stderr", "") + "\n")
    sys.exit(3)

pm("roadmap", "show", "--json")
if plan.get("say"):
    pm("roadmap", "say", plan["say"])
if plan.get("title"):
    r = pm("--json", "roadmap", "item", "add", plan["title"], "--goal",
           plan.get("goal", ""), "--rationale", plan.get("rationale", ""))
    try:
        iid = json.loads(r.stdout)["item"]["id"]
    except (ValueError, KeyError, TypeError):
        iid = None
    if iid and plan.get("update"):
        pm("roadmap", "item", "update", str(iid), "--goal", plan["update"])
if plan.get("question"):
    q = {"questions": [{"header": "Which", "question": plan["question"],
                        "multi_select": False,
                        "options": [{"label": "First",
                                     "description": plan.get("option", "a")},
                                    {"label": "Second",
                                     "description": "the second"}]}]}
    pm("roadmap", "ask", "--data", json.dumps(q))
text(plan.get("text", "Proposed."))
out({"type": "result", "subtype": "success", "is_error": False,
     "num_turns": turn[0] + 1, "total_cost_usd": 0.01,
     "terminal_reason": "completed", "result": plan.get("result", "Done."),
     "permission_denials": []})
