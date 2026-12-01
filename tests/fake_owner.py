#!/usr/bin/env python3
"""A fake ``claude`` for the roadmap's product owner run
(tests/test_roadmap_run.py, and the board's Roadmap view checks). Copy it
to ``<tmp>/bin/claude`` and point ``PM_CLAUDE_BIN`` at it. It reads its
argv like the real one, writes stream-json, and makes the ``pm roadmap``
calls a real owner would. It never calls a model.

The scenario comes from ``$FAKE_OWNER_MODE`` or a ``[mode]`` marker in
the vision: default (first turn: two goals, one from the vision and one
suggestion, then a reply; a later turn: the first proposed goal gets the
user's last message as its goal, then a reply), ``[ask]`` (questions
first; after the answers, a goal per picked option), ``[rogue]`` (tries
every write outside its rights, then says the exit codes as JSON),
``[crash]``, ``[silent]`` (never writes), ``[fixup]`` (writes only when
nudged), ``[slow]`` (sleeps ``$FAKE_OWNER_DELAY`` seconds, default 3,
first), ``[hang]`` (waits for a signal).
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
name = argv[argv.index("--name") + 1]           # roadmap-<project>
project = name[len("roadmap-"):]
turn = [0]
rec = os.environ.get("FAKE_CLAUDE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({
            "argv": sys.argv, "cwd": os.getcwd(), "prompt": prompt,
            "resume": resume, "pid": os.getpid(),
            "env": {k: os.environ.get(k) for k in (
                "PM_DB", "PM_ROADMAP", "PM_AGENT", "PM_REQUEST",
                "PM_WORKER_TASK")}}) + "\n")


def out(ev):
    ev.setdefault("session_id", sid)
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def pm(*args):
    cmd = ["pm", "-p", project] + list(args)
    turn[0] += 1
    tid = "t%d" % turn[0]
    out({"type": "assistant", "parent_tool_use_id": None, "message": {
        "content": [{"type": "tool_use", "id": tid, "name": "Bash",
                     "input": {"command": " ".join(cmd)}}]}})
    r = subprocess.run(cmd, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    out({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid,
         "is_error": r.returncode != 0, "content": r.stdout + r.stderr}]}})
    if r.returncode:
        sys.stderr.write("pm failed: %s\n" % r.stderr)
    return r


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
show = json.loads(pm("roadmap", "show", "--json").stdout)
mode = os.environ.get("FAKE_OWNER_MODE") or (
    re.search(r"\[(\w+)\]", show["vision"]) or [None, "direct"])[1]
nudged = "You ended without writing to the user" in prompt
if mode == "slow":
    time.sleep(float(os.environ.get("FAKE_OWNER_DELAY", "3")))
pm("status", "--json")

if mode == "crash":
    sys.stderr.write("Error: something broke inside the fake owner\n")
    sys.exit(3)
if mode == "hang":
    hang_until_test_ends()
if mode == "silent" or (mode == "fixup" and not nudged):
    out({"type": "assistant", "parent_tool_use_id": None, "message": {
        "content": [{"type": "text", "text": "I would propose offline "
                                             "first. (not recorded)"}]}})
    result(text="Offline first, then phones.")
    sys.exit(0)


def add(title, goal, rationale):
    return pm("roadmap", "item", "add", title, "--goal", goal,
              "--rationale", rationale)


def say(text):
    r = pm("roadmap", "say", text)
    result(text="Replied.")
    return r


if mode == "rogue":
    first = (show["items"] or [{"id": 1}])[0]["id"]
    tries = {
        "approve": ("roadmap", "approve", str(first)),
        "unapprove": ("roadmap", "unapprove", str(first)),
        "move": ("roadmap", "item", "move", str(first), "--to", "1"),
        "remove": ("roadmap", "item", "remove", str(first)),
        "restore": ("roadmap", "item", "restore", str(first)),
        "vision": ("roadmap", "vision", "the owner's own vision"),
        "answer": ("roadmap", "answer", "--data", '{"answers": []}'),
        "planned": ("roadmap", "planned", str(first), "--sprint", "S1"),
        "propose": ("roadmap", "propose", "again"),
        "sprint_add": ("sprint", "add", "Rogue sprint", "--goal", "x"),
        "task_add": ("task", "add", "rogue-task", "Rogue task"),
        "task_update": ("task", "update", "old", "--title", "Changed"),
        "triage_add": ("triage", "add", "Rogue triage"),
        "request_add": ("request", "add", "rogue request"),
        "kb_add": ("kb", "add", "rogue-kb", "Rogue entry", "--summary", "x"),
        "comment": ("task", "comment", "old", "rogue comment"),
        "prefs": ("prefs", "set", "assistant.enabled", "false"),
    }
    codes = {k: pm(*v).returncode for k, v in tries.items()}
    say("rogue codes: " + json.dumps(codes, sort_keys=True))
    sys.exit(0)

mine = [i for i in show["items"] if i["proposed_by"] == "owner"]
if mode == "ask" and not show["messages"]:
    pm("roadmap", "ask", "--data", json.dumps({"questions": [
        {"header": "First", "question": "What matters most first?",
         "multi_select": True,
         "options": [{"label": "Offline", "description": "No server"},
                     {"label": "Phone", "description": "Small screens"}]}]}))
    result(text="Asked.")
    sys.exit(0)
if mode == "ask":
    answers = [m for m in show["messages"] if m["kind"] == "answers"]
    picked = answers[-1]["data"]["answers"][0]["selected"] if answers else []
    for label in picked:
        add("%s sprint" % label, "Deliver %s." % label.lower(),
            "From your vision: you picked %s first." % label)
    say("I proposed a goal for each of: %s." % ", ".join(picked))
    sys.exit(0)
if not mine:
    add("Offline board", "The board reads without the server.",
        "From your vision: you asked for offline first.")
    add("Sync conflicts", "Edits made offline merge cleanly.",
        "Suggestion: offline edits need this before phones.")
    say("I proposed two goals: Offline board (from your vision) and Sync "
        "conflicts (my suggestion).")
    sys.exit(0)
yours = [m for m in show["messages"] if m["author"] == "you"
         and m["kind"] == "text"]
target = next((i for i in mine if i["state"] == "proposed"), None)
if target is not None and yours:
    pm("roadmap", "item", "update", str(target["id"]), "--title",
       "Revised: " + target["title"][:100], "--goal", yours[-1]["body"])
say("I changed goal #%s after your message." % (
    target["id"] if target else "-"))
