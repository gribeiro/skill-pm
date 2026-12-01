#!/usr/bin/env python3
"""A fake ``claude`` for the PM assistant (tests/test_request_assistant.py
and the browser checks). Copied to ``<tmp>/bin/claude`` so its command line
says "claude". It reads its argv like the real one, writes stream-json, and
makes the ``pm request ...`` calls a real assistant would.

The scenario comes from a marker in the request body (or
``$FAKE_ASSISTANT_MODE``): ``[ask]`` (questions, then a result after the
resume), ``[ask2]`` (two rounds), ``[instruction]``, ``[crash]``,
``[turns]``, ``[budget]``, ``[garbage]`` (never writes), ``[fixup]`` (writes only when
nudged), ``[slow]`` (sleeps first; ``$FAKE_ASSISTANT_DELAY`` seconds,
default 3), ``[hang]`` (waits for a signal), ``[goal]`` (a big goal: no
tasks, a ``goal`` result for the PM to plan), ``[goalbare]`` (a goal with
an empty outline), ``[goalboth]`` (first sends tasks and a goal, which is
refused, then the goal alone), ``[goalhidden]`` (files a task, then sends
a goal without listing it, which is refused; drops it and sends the goal
again). Default: files one task.
"""
import json
import os
import re
import subprocess
import sys
import time


def hang_until_test_ends():
    """``hang``: wait as a session that never answers would, but end by
    itself once the test process (``$PM_TEST_PID``) is gone, or after
    ``$PM_TEST_HELPER_MAX_S`` seconds (default 300): a test that is
    SIGKILLed runs no cleanup to stop it. Kept the same in each fake
    (they are copied alone; tests/test_helpers_end_with_their_test.py
    runs each copy's)."""
    try:
        owner = int(os.environ.get("PM_TEST_PID") or 0)
    except ValueError:
        owner = 0
    try:
        max_s = float(os.environ.get("PM_TEST_HELPER_MAX_S") or 300)
    except ValueError:
        max_s = 300.0
    end = time.monotonic() + max_s
    while time.monotonic() < end:
        if owner > 1:
            try:
                os.kill(owner, 0)
            except ProcessLookupError:
                sys.stderr.write("fake: the test process is gone\n")
                sys.exit(4)
            except OSError:
                pass
        time.sleep(0.1)
    sys.stderr.write("fake: hung for %gs, ending\n" % max_s)
    sys.exit(4)

argv = sys.argv[1:]
prompt = argv[argv.index("-p") + 1]
resume = "--resume" in argv
sid = argv[argv.index("--resume" if resume else "--session-id") + 1]
name = argv[argv.index("--name") + 1]           # ask-<project>-<id>
project, rid = name[4:].rsplit("-", 1)
turn = [0]
rec = os.environ.get("FAKE_CLAUDE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd(),
                            "pm_db": os.environ.get("PM_DB"),
                            "pid": os.getpid()}) + "\n")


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
    if r.returncode:
        sys.stderr.write("pm failed: %s\n" % r.stderr)
    return r


def say(text):
    out({"type": "assistant", "parent_tool_use_id": None,
         "message": {"content": [{"type": "text", "text": text}]}})


def result(subtype="success", reason="completed", text="Done.", **extra):
    ev = {"type": "result", "subtype": subtype,
          "is_error": subtype != "success", "num_turns": turn[0] + 1,
          "total_cost_usd": round(0.01 * (turn[0] + 1), 4),
          "terminal_reason": reason, "result": text,
          "permission_denials": []}
    ev.update(extra)
    out(ev)


out({"type": "system", "subtype": "init", "model": "fake",
     "permissionMode": "dontAsk"})
show = json.loads(pm("request", "show", rid, "--json").stdout)
body = show["request"]["body"]
mode = os.environ.get("FAKE_ASSISTANT_MODE") or (
    re.search(r"\[(\w+)\]", body) or [None, "direct"])[1]
if mode == "slow":
    time.sleep(float(os.environ.get("FAKE_ASSISTANT_DELAY", "3")))
pm("status", "--json")
nudged = "You ended without recording anything" in prompt


def file_task(slug, title, detail):
    pm("task", "add", slug, title, "--priority", "P1", "--label",
       "from-user", "--detail", detail)
    return slug


def finish(understood, tasks=(), instructions=(), answer="",
           assumptions=(), goal=None):
    data = {"understood": understood, "tasks": list(tasks),
            "instructions": list(instructions), "answer": answer,
            "assumptions": list(assumptions)}
    if goal is not None:
        data["goal"] = goal
    r = pm("request", "result", rid, "--file", "-", stdin=json.dumps(data))
    result(text="Recorded the result.")
    return r


GOAL = {"title": "Offline mode for the board",
        "outcome": "The board opens and takes edits with no network, and "
                   "syncs them when it is back.",
        "outline": ["Cache the board's data in the browser",
                    "Queue edits made offline",
                    "Sync the queue and resolve conflicts"],
        "constraints": ["No new dependencies"]}


QUESTION = {"questions": [
    {"header": "Lane", "question": "Which lane should be renamed?",
     "multi_select": False,
     "options": [{"label": "Done", "description": "The last lane"},
                 {"label": "Review", "description": "Waiting on you"}]},
    {"header": "Where", "question": "Where should the new name show?",
     "multi_select": True,
     "options": [{"label": "Board", "description": "The lane heading"},
                 {"label": "CLI", "description": "pm status output"},
                 {"label": "Docs", "description": "README"}]}]}

if mode == "crash":
    sys.stderr.write("Error: something broke inside the fake\n")
    sys.exit(3)
if mode == "turns":
    result("error_max_turns", "max_turns", text=None,
           errors=["Reached maximum number of turns"])
    sys.exit(1)
if mode == "budget":
    sys.stderr.write("Budget exhausted\n")
    result("error_max_budget_usd", "budget_exhausted", text=None,
           errors=["Reached the budget cap"])
    sys.exit(1)
if mode == "hang":
    hang_until_test_ends()
if mode == "garbage" or (mode == "fixup" and not nudged):
    say("Here is what I'd do: rename the lane. (plain text, not recorded)")
    result(text="I would rename the Done lane to Shipped.")
    sys.exit(0)
if mode in ("ask", "ask2") and show["rounds_left"] > (
        0 if mode == "ask2" else 1) and not (resume and mode == "ask"):
    pm("request", "ask", rid, "--file", "-", stdin=json.dumps(QUESTION))
    result(text="Asked.")
    sys.exit(0)
if mode == "instruction":
    finish("You want the PM to pause work on the export page.",
           instructions=["Pause work on the export page until the user "
                         "says otherwise."])
    sys.exit(0)
if mode == "goalhidden":
    file_task("offline-cache-r%s" % rid, "Cache the board offline",
              "Done when it works offline.")
    r = pm("request", "result", rid, "--file", "-", stdin=json.dumps(
        {"understood": "You want offline mode.", "goal": GOAL}))
    assert r.returncode, "a goal was accepted with a task filed for it"
    pm("task", "drop", "offline-cache-r%s" % rid, "--yes")
    mode = "goal"
if mode in ("goal", "goalbare", "goalboth"):
    goal = dict(GOAL, outline=[]) if mode == "goalbare" else GOAL
    if mode == "goalboth":
        file_task("offline-cache-r%s" % rid, "Cache the board offline",
                  "Done when it works offline.")
        r = pm("request", "result", rid, "--file", "-", stdin=json.dumps(
            {"understood": "You want offline mode.", "goal": goal,
             "tasks": ["offline-cache-r%s" % rid]}))
        assert r.returncode, "tasks and a goal were accepted"
        pm("task", "drop", "offline-cache-r%s" % rid, "--yes")
    finish("You want the board to work offline.", goal=goal,
           assumptions=["Read-only would not be enough."])
    sys.exit(0)
answers = [m for m in show["messages"] if m["kind"] == "answers"]
picked = answers[-1]["data"]["answers"][0]["selected"] if answers else []
slug = "rename-%s-lane-r%s" % ((picked or ["done"])[0].lower(), rid)
file_task(slug, "Rename the %s lane to Shipped" % (picked or ["Done"])[0],
          "Change the lane's label on the board. Done when the board "
          "shows Shipped and the tests pass.")
finish("You want the %s lane renamed to Shipped." % (picked or ["Done"])[0],
       tasks=[slug], assumptions=["Only the label changes, not the status "
                                  "name."])
