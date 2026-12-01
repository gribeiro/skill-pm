#!/usr/bin/env python3
"""A fake ``claude`` for the Insights analyst run (tests/test_insights_run.py),
as tests/fake_owner.py is for the product owner. Copy it to
``<tmp>/bin/claude`` and point ``PM_CLAUDE_BIN`` at it. It reads its argv
like the real one, writes stream-json, and makes the ``pm insights``
calls a real analyst would. It never calls a model.

Its insights come from ``$FAKE_ANALYST_INSIGHTS`` (a JSON list; default
tests/fixtures/insights_check/mock_insights.json), the keys it sends from
``$FAKE_ANALYST_KEYS`` (default three of the fixtures). The scenario is
``$FAKE_ANALYST_MODE``:

- ``good`` (default): says what it reads, reads the findings and the
  sprint figures, sends each insight (``Checking insight N`` first),
  then ``done``;
- ``rogue``: first an insight with an uncited figure, twice (refused,
  then dropped), and once more (refused as dropped); then as ``good``;
- ``fixup``: the rogue insight once, then fixed; then the others;
- ``all_dropped``: only the rogue insight, twice, then ``done``;
- ``rights``: tries every write outside its rights (the exit codes go to
  ``$FAKE_CLAUDE_RECORD``), then ``done``;
- ``crash`` (an error after it started), ``startup`` (dies before its
  first event), ``turns`` / ``budget`` (the session's caps: a result
  event saying so), ``silent`` (ends without ``done``), ``hang`` (waits
  for a signal), ``slow`` (sleeps ``$FAKE_ANALYST_DELAY`` seconds, then
  ``good``).

A session pm started to answer a question (``PM_INSIGHTS_QUESTION`` set;
pmtool/insights_ask_run.py) plays ``$FAKE_ASK_MODE`` instead:

- ``good`` (default): finds its question in ``pm insights show --json``
  and answers with the insight's own facts, cited as they are;
- ``new``: the same, citing one figure through a new receipt ``n1``;
- ``rogue``: an answer with an uncited figure, twice (refused, then the
  question fails); ``fixup``: the rogue answer once, then ``good``;
- ``rights``: tries every write outside its rights (exit codes to
  ``$FAKE_CLAUDE_RECORD``), then ``good``;
- ``gone``: when resumed, dies before its first event as a real claude
  does when the session is gone; a new session answers as ``good``;
- ``crash``, ``startup``, ``turns``, ``budget``, ``silent``, ``hang``,
  ``slow`` as for a run.
"""
import copy
import json
import os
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
# A question's session may resume one (insights-dialogue): --resume SID.
sid = argv[argv.index("--session-id" if "--session-id" in argv
                      else "--resume") + 1]
name = argv[argv.index("--name") + 1]           # insights-<project>
project = name[len("insights-"):]
mode = os.environ.get("FAKE_ANALYST_MODE") or "good"
turn = [0]
rec = os.environ.get("FAKE_CLAUDE_RECORD")


def record(**data):
    if rec:
        with open(rec, "a") as f:
            f.write(json.dumps(data) + "\n")


record(argv=sys.argv, cwd=os.getcwd(), prompt=prompt, pid=os.getpid(),
       env={k: os.environ.get(k) for k in (
           "PM_DB", "PM_INSIGHTS", "PM_AGENT", "PM_ROADMAP", "PM_REQUEST",
           "PM_WORKER_TASK")})

question = os.environ.get("PM_INSIGHTS_QUESTION")
if question:
    mode = os.environ.get("FAKE_ASK_MODE") or "good"
    if mode == "gone" and "--resume" in argv:
        sys.stderr.write("No conversation found with session ID: %s\n" % sid)
        sys.exit(1)
if mode == "startup":
    sys.stderr.write("Error: Invalid API key. Please run /login\n")
    sys.exit(1)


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



def ask_session():
    """Answer question $PM_INSIGHTS_QUESTION (insights-dialogue)."""
    if mode == "slow":
        time.sleep(float(os.environ.get("FAKE_ANALYST_DELAY", "3")))
    if mode == "hang":
        hang_until_test_ends()
    shown = json.loads(pm("insights", "show", "--json").stdout or "{}")
    ins = next(i for i in shown.get("insights", []) if any(
        str(q["id"]) == question for q in i.get("thread") or []))
    pm("insights", "--all", "--json")
    if mode == "crash":
        sys.stderr.write("Error: something broke inside the fake analyst\n")
        sys.exit(3)
    if mode == "turns":
        result("error_max_turns", "max_turns", "", num_turns=12)
        sys.exit(1)
    if mode == "budget":
        result("error_max_budget_usd", "budget_exhausted", "", num_turns=2)
        sys.exit(1)
    if mode == "silent":
        result(text="It is mostly the waits.")
        sys.exit(0)
    good = {"text": "Yes. " + ins["facts"], "receipts": []}
    codes = {}
    if mode == "rights":
        tries = {
            "ask": ("insights", "ask", str(ins["id"]), "a rogue question"),
            "add": ("insights", "add", "--data", json.dumps({"key": "x"})),
            "say": ("insights", "say", "Reading"),
            "done": ("insights", "done"),
            "dismiss": ("insights", "dismiss", str(ins["id"]), "no"),
            "wrong": ("insights", "wrong", str(ins["id"]), "no"),
            "act": ("insights", "act", str(ins["id"]), "--slug", "rogue"),
            "write": ("insights", "write"),
            "task_add": ("task", "add", "rogue-task", "Rogue task"),
            "kb_add": ("kb", "add", "rogue-kb", "Rogue", "--summary", "x"),
            "prefs": ("prefs", "set", "insights.auto", "false"),
        }
        codes = {k: pm(*v).returncode for k, v in tries.items()}
    if mode == "new":
        cited = [m.split("|")[-1].rstrip("}") for m in
                 __import__("re").findall(r"\{\{[^{}]+\}\}", ins["facts"])]
        rid = cited[-1]
        rec = dict(next(r for r in ins["receipts"] if r["id"] == rid))
        rec.pop("kind", None)
        rec["id"] = "n1"
        good = {"text": "Yes. " + ins["facts"].replace("|%s}}" % rid,
                                                      "|n1}}"),
                "receipts": [rec]}
    if mode in ("rogue", "fixup"):
        bad = dict(good, text="QA filed 113 bugs. " + good["text"])
        codes["rogue_1"] = pm("insights", "answer", "--data",
                              json.dumps(bad)).returncode
        if mode == "rogue":
            codes["rogue_2"] = pm("insights", "answer", "--data",
                                  json.dumps(bad)).returncode
    if mode != "rogue":
        codes["answer"] = pm("insights", "answer", "--data",
                             json.dumps(good)).returncode
    record(codes=codes, question=question)
    result(text="Answered.")
    sys.exit(0)


if question:
    ask_session()
if mode == "budget":            # the cap is reached before its first turn
    result("error_max_budget_usd", "budget_exhausted", "", num_turns=1)
    sys.exit(1)
if mode == "slow":
    time.sleep(float(os.environ.get("FAKE_ANALYST_DELAY", "3")))
if mode == "hang":
    pm("insights", "say", "Reading the findings")
    hang_until_test_ends()

pm("insights", "say", "Reading the findings")
pm("insights", "--all", "--json")
pm("insights", "say", "Reading the sprint figures")
pm("stats", "--sprint", "all", "--json")

if mode == "crash":
    sys.stderr.write("Error: something broke inside the fake analyst\n")
    sys.exit(3)
if mode == "turns":
    result("error_max_turns", "max_turns", "", num_turns=40)
    sys.exit(1)
if mode == "silent":
    out({"type": "assistant", "parent_tool_use_id": None, "message": {
        "content": [{"type": "text", "text": "Three insights. (not sent)"}]}})
    result(text="I found three insights.")
    sys.exit(0)

if mode == "none":              # nothing worth a conclusion
    pm("insights", "say", "Finishing")
    pm("insights", "done")
    result(text="Nothing worth a conclusion.")
    sys.exit(0)
if mode == "rights":
    pm("insights", "show", "--json")
    first = (json.loads(pm("insights", "show", "--json").stdout or "{}")
             .get("insights") or [{"id": 1}])[0]["id"]
    tries = {
        "task_add": ("task", "add", "rogue-task", "Rogue task"),
        "task_update": ("task", "update", "old", "--title", "Changed"),
        "dismiss": ("insights", "dismiss", str(first), "not useful"),
        "wrong": ("insights", "wrong", str(first), "it is wrong"),
        "undo": ("insights", "undo", str(first)),
        "act": ("insights", "act", str(first), "--slug", "rogue-filed"),
        "write": ("insights", "write"),
        "roadmap_approve": ("roadmap", "approve", "1"),
        "roadmap_add": ("roadmap", "item", "add", "Rogue goal", "--goal",
                        "x"),
        "kb_add": ("kb", "add", "rogue-kb", "Rogue entry", "--summary", "x"),
        "kb_export_file": ("kb", "export", "--out", os.path.join(
            os.environ.get("FAKE_ANALYST_TMP") or ".", "rogue-file.md")),
        "triage_add": ("triage", "add", "Rogue triage"),
        "request_add": ("request", "add", "rogue request"),
        "prefs": ("prefs", "set", "insights.auto", "false"),
        "sprint_close": ("sprint", "close"),
    }
    codes = {k: pm(*v).returncode for k, v in tries.items()}
    record(codes=codes)
    pm("insights", "done")
    result()
    sys.exit(0)

path = os.environ.get("FAKE_ANALYST_INSIGHTS") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "fixtures", "insights_check",
    "mock_insights.json")
with open(path, encoding="utf-8") as f:
    pool = {i["key"]: i for i in json.load(f)}
keys = (os.environ.get("FAKE_ANALYST_KEYS") or
        "pm-signals-unread,merge-conflicts-flat,latest-fixes-unchecked"
        ).split(",")


def rogue():
    ins = copy.deepcopy(pool[keys[0]])
    ins["key"] = "rogue-uncited-figure"
    ins["facts"] = "QA filed 113 bugs. " + ins["facts"]
    return ins


def add(ins):
    return pm("insights", "add", "--data", json.dumps(ins))


codes = {}
if mode in ("rogue", "all_dropped", "fixup"):
    pm("insights", "say", "Checking insight 1")
    codes["rogue_1"] = add(rogue()).returncode
    if mode == "fixup":
        fixed = rogue()
        fixed["facts"] = fixed["facts"].replace("QA filed 113 bugs. ", "")
        codes["fixed"] = add(fixed).returncode
    else:
        codes["rogue_2"] = add(rogue()).returncode
    if mode == "rogue":
        codes["rogue_3"] = add(rogue()).returncode
if mode != "all_dropped":
    for n, k in enumerate(keys if mode != "fixup" else keys[1:], 1):
        ins = copy.deepcopy(pool[k])
        ins.pop("rank", None)
        pm("insights", "say", "Checking insight %d" % (n + 1 if mode in (
            "rogue", "fixup") else n))
        codes[k] = add(ins).returncode
record(codes=codes)
pm("insights", "say", "Finishing")
pm("insights", "done")
result(text="Wrote my insights.")
