#!/usr/bin/env python3
"""A fake ``claude`` for qa-s11-security: the request assistant's run,
writing planted fake keys (from ``$FAKE_S11_PLAN``, JSON) into everything
an assistant writes. Never calls a model. Copied to ``<tmp>/bin/claude``
(``PM_CLAUDE_BIN``) by tests/qa/test_security_s11.py.

Mode from a marker in the request body: ``[ask]`` (questions whose
question/description text holds keys), ``[result]`` (files a task whose
title and detail hold keys, then a result whose understood, answer,
instructions and assumptions hold keys), ``[fail]`` (says a key in plain
text, writes one to stderr and exits 3 without recording: the failure
path quotes both).
"""
import json
import os
import re
import subprocess
import sys

argv = sys.argv[1:]
prompt = argv[argv.index("-p") + 1]
resume = "--resume" in argv
sid = argv[argv.index("--resume" if resume else "--session-id") + 1]
name = argv[argv.index("--name") + 1]           # ask-<project>-<id>
project, rid = name[4:].rsplit("-", 1)
plan = json.loads(os.environ.get("FAKE_S11_PLAN") or "{}")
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
                     "input": {"command": " ".join(cmd)[:300]}}]}})
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    out({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid,
         "is_error": r.returncode != 0, "content": r.stdout + r.stderr}]}})
    if r.returncode:
        sys.stderr.write("pm failed: %s\n" % r.stderr[-500:])
    return r


def say(text):
    out({"type": "assistant", "parent_tool_use_id": None,
         "message": {"content": [{"type": "text", "text": text}]}})


def result(text="Done."):
    out({"type": "result", "subtype": "success", "is_error": False,
         "num_turns": turn[0] + 1, "total_cost_usd": 0.01,
         "terminal_reason": "completed", "result": text,
         "permission_denials": []})


out({"type": "system", "subtype": "init", "model": "fake",
     "permissionMode": "dontAsk"})
show = json.loads(pm("request", "show", rid, "--json").stdout)
body = show["request"]["body"]
mode = (re.search(r"\[(ask|result|fail)\]", body) or [None, "result"])[1]

if mode == "fail":
    say("I found this in the repo: " + plan.get("fail_text", ""))
    sys.stderr.write("Error: " + plan.get("fail_err", "") + "\n")
    sys.exit(3)

if mode == "ask":
    say(plan.get("say", ""))
    q = {"questions": [
        {"header": "Which", "question": plan.get("question", "Which one?"),
         "multi_select": False,
         "options": [{"label": "First",
                      "description": plan.get("option", "the first")},
                     {"label": "Second", "description": "the second"}]}]}
    pm("request", "ask", rid, "--file", "-", stdin=json.dumps(q))
    result("Asked.")
    sys.exit(0)

t = plan.get("task") or {}
slug = "s11-assist-r%s" % rid
pm("task", "add", slug, t.get("title", "A task"), "--priority", "P1",
   "--label", "from-user", "--detail", t.get("detail", "Done when ok."))
say(plan.get("say", ""))
res = plan.get("result") or {}
data = {"understood": res.get("understood", "ok"), "tasks": [slug],
        "instructions": res.get("instructions", []),
        "answer": res.get("answer", ""),
        "assumptions": res.get("assumptions", [])}
pm("request", "result", rid, "--file", "-", stdin=json.dumps(data))
result(plan.get("final", "Recorded the result."))
