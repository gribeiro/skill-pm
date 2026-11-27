#!/usr/bin/env python3
"""QA fake ``claude`` for goal requests (qa-s14-cli): records whatever
result JSON it is told to, malformed or not, the way a real assistant that
got it wrong would.

Copied to ``<tmp>/bin/claude`` by scripts/qa/s14_cli_lib.py. It talks
stream-json like tests/fake_assistant.py and calls ``pm request result N
--file -`` with:

* ``$QA_GOAL_RESULT``: the JSON text of the first run (sent as is, so it
  may be invalid JSON, an empty string or a list);
* ``$QA_GOAL_FIX``: the JSON of the run after the assistant's nudge ("You
  ended without recording anything"); unset: it records nothing again.
* ``$QA_GOAL_FILE``: a task slug to file (``from-user``) before the result.

Each ``pm`` call's exit code is appended to ``$QA_GOAL_LOG`` (one JSON line
per call) so a test can tell what was refused.
"""
import json
import os
import subprocess
import sys

argv = sys.argv[1:]
prompt = argv[argv.index("-p") + 1]
resume = "--resume" in argv
sid = argv[argv.index("--resume" if resume else "--session-id") + 1]
name = argv[argv.index("--name") + 1]
project, rid = name[4:].rsplit("-", 1)
turn = [0]


def out(ev):
    ev.setdefault("session_id", sid)
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def pm(*args, stdin=None):
    cmd = ["pm", "-p", project] + list(args)
    turn[0] += 1
    tid = "t%d" % turn[0]
    out({"type": "assistant", "parent_tool_use_id": None, "message": {
        "content": [{"type": "tool_use", "id": tid, "name": "Bash",
                     "input": {"command": " ".join(cmd)}}]}})
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    out({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid,
         "is_error": r.returncode != 0, "content": r.stdout + r.stderr}]}})
    log = os.environ.get("QA_GOAL_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"args": list(args), "rc": r.returncode,
                                "err": r.stderr[-400:]}) + "\n")
    return r


out({"type": "system", "subtype": "init", "model": "fake",
     "permissionMode": "dontAsk"})
pm("request", "show", rid, "--json")
nudged = "You ended without recording anything" in prompt
slug = os.environ.get("QA_GOAL_FILE")
if slug and not nudged:
    pm("task", "add", slug, "Filed by the assistant", "--label", "from-user",
       "--detail", "Done when it works.")
body = os.environ.get("QA_GOAL_FIX") if nudged else \
    os.environ.get("QA_GOAL_RESULT")
if body is not None:
    pm("request", "result", rid, "--file", "-", stdin=body)
out({"type": "result", "subtype": "success", "is_error": False,
     "num_turns": turn[0] + 1, "total_cost_usd": 0.01,
     "terminal_reason": "completed", "result": "Done.",
     "permission_denials": []})
