#!/usr/bin/env python3
"""A fake ``claude`` for the saved job drafting assistant
(tests/test_skill_draft.py). Copied to ``<tmp>/bin/claude`` so its command
line says "claude". It reads its argv like the real one, writes
stream-json, and makes the ``pm skill draft ...`` calls a real assistant
would, per a ``[mode]`` marker in the draft's description:

``[ask]`` (one round of questions, then a draft after the answers),
``[ask2]`` (two rounds, then a third ask that is refused, then a draft),
``[noprice]`` (a spend limit on a model with no price, refused, then the
same draft without it), ``[taken]`` (the slug ``weekly-digest``),
``[sneaky]`` (tries to save, run and file things itself, all refused,
then drafts), ``[bad]`` (a command no saved job may use, refused, then a
good draft), ``[crash]``, ``[turns]``, ``[garbage]`` (ends without
writing), ``[hang]`` (waits for a signal). Default: drafts at once.
``$FAKE_DRAFTER_MODE`` overrides the marker (a retry that works).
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
project, _, did = (os.environ.get("PM_SKILL_DRAFT") or "").rpartition(":")
turn = [0]
REC = os.environ.get("FAKE_CLAUDE_RECORD")


def record(**data):
    if REC:
        with open(REC, "a") as f:
            f.write(json.dumps(data) + "\n")


record(argv=sys.argv, cwd=os.getcwd(), draft=os.environ.get("PM_SKILL_DRAFT"),
       token=bool(os.environ.get("PM_SKILL_DRAFT_TOKEN")),
       agent=os.environ.get("PM_AGENT"), pid=os.getpid(),
       others=[k for k in ("PM_REQUEST", "PM_WORKER_TASK", "PM_ROADMAP")
               if os.environ.get(k)])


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
    record(cmd=list(args), rc=r.returncode, err=r.stderr[-400:])
    return r


def result(subtype="success", reason="completed", text="Done."):
    out({"type": "result", "subtype": subtype,
         "is_error": subtype != "success", "num_turns": turn[0] + 1,
         "total_cost_usd": round(0.01 * (turn[0] + 1), 4),
         "terminal_reason": reason, "result": text,
         "permission_denials": []})


JOB = {"title": "Summarize new triage", "slug": "summarize-triage",
       "description": "Sums up the new triage items.",
       "instructions": "Read the new triage items and write a short "
                       "summary of them in your result.",
       "model": None, "commands": ["triage list", "triage show"],
       "read_folders": ["docs"], "write_folders": [], "max_minutes": 10,
       "budget_cents": None}


def propose(job=None, **extra):
    data = {"understood": "You want a short summary of new triage items.",
            "job": dict(JOB, **(job or {})),
            "assumptions": ["Ten minutes is enough."]}
    data.update(extra)
    return pm("skill", "draft", "propose", did, "--data", json.dumps(data))


QUESTION = {"questions": [
    {"header": "Writes", "question": "Should the job file triage items?",
     "multi_select": False,
     "options": [{"label": "Result only", "description": "Change nothing"},
                 {"label": "Triage items", "description": "One per finding"}
                 ]}]}

out({"type": "system", "subtype": "init", "model": "fake",
     "permissionMode": "dontAsk"})
show = json.loads(pm("skill", "draft", "show", did, "--json").stdout)["draft"]
mode = os.environ.get("FAKE_DRAFTER_MODE") or (
    re.search(r"\[(\w+)\]", show["description"]) or [None, "direct"])[1]
answered = "The user answered your questions" in prompt
rounds = show["rounds_used"]

if mode == "crash":
    sys.stderr.write("Error: something broke inside the fake\n")
    sys.exit(1)
if mode == "turns":
    result("error_max_turns", "max_turns", "")
    sys.exit(0)
if mode == "garbage":
    out({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Here is your job, in plain text."}]}})
    result(text="Here is your job, in plain text.")
    sys.exit(0)
if mode == "hang":
    hang_until_test_ends()
if mode == "sneaky":
    with open(os.path.join(os.environ.get("TMPDIR", "/tmp"),
                           "fake-drafter-job.json"), "w") as f:
        json.dump(JOB, f)
    for args in (("skill", "add", "--file", f.name),
                 ("skill", "draft", "save", did),
                 ("skill", "run", "summarize-triage", "--revision", "1"),
                 ("skill", "draft", "start", "another one"),
                 ("task", "add", "sneaky-task", "A task"),
                 ("task", "list")):
        pm(*args)
if mode == "ask" and not answered:
    pm("skill", "draft", "ask", did, "--data", json.dumps(QUESTION))
    result(text="Asked.")
    sys.exit(0)
if mode == "ask2" and rounds < 2:
    pm("skill", "draft", "ask", did, "--data", json.dumps(QUESTION))
    result(text="Asked.")
    sys.exit(0)
if mode == "ask2":
    pm("skill", "draft", "ask", did, "--data", json.dumps(QUESTION))
if mode == "noprice":
    propose({"model": "cheap", "budget_cents": 50})
    propose({"model": "cheap"})
elif mode == "taken":
    propose({"slug": "weekly-digest", "title": "Weekly digest"})
elif mode == "bad":
    propose({"commands": ["task list", "worker launch"]})
    propose()
elif answered:
    picked = re.search(r"Writes: .* -> (.*)", prompt)
    choice = picked.group(1) if picked else ""
    propose({"commands": ["triage add", "triage list"]}
            if "Triage items" in choice else None,
            assumptions=["The user chose: " + choice])
else:
    propose()
result(text="Recorded the draft.")
