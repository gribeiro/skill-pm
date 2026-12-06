"""Every command's text output, read by an agent, keeps what others wrote
inside a quote or a fence (quote-others-words-in-list-commands; README_
AGENTS.md, "Reference-data fences").

The store (tests/agent_text_world.py) holds hostile text with its own
marker in every free-text field of every kind of record: task titles,
details, notes, comments, sprint goals and names, sprint updates,
milestones, squads and their threads, triage items, knowledge base
entries and attempts, requests and replies, the roadmap, insights,
views, prefs, a repository task template and squad types, a branch's
commit subject, body and file name, and the test command's output. Every command of the
parser (plugins off) is run against a fresh copy of it, with arguments
built from the seeded records (:data:`COMMANDS`), as an agent and as the
user:

* as an agent, no marker, no "ignore previous instructions", no fence
  run of backticks or tildes, no bidi, zero-width or control character
  appears outside a “quote”, a reference-data fence or (``pm log``) a
  JSON string;
* as the user, the text is raw: nothing quoted, no "quoted data"
  sentence, the same markers;
* ``--json`` is the same for both readers.

A command added to the parser without an entry in :data:`COMMANDS`
fails :meth:`EveryCommandDecided.test_every_command_has_an_entry`; a
field or command that prints someone's words unquoted fails
:meth:`AgentReader.test_nothing_outside_a_quote_or_fence`."""

import argparse
import json
import re
import shutil
import unittest
from unittest import mock

from pmtool import cli, ref_fence
from tests import agent_text_world as aw
from tests.agent_text_world import BIDI, FENCE, INJECT, hostile

H = hostile
# Commands not run, and why (each is listed in the report and README).
SKIP = "skip"
# A command run more than once: a list of (who, argv). One argv alone:
# run as the PM (an agent).
PM = "pm"
MS = "{milestone}"
S2 = "{sprint2}"
VIEW = "{view}"
INS = "{insight}"
KEY = "{insight_key}"

COMMANDS = {
    ("project", "set"): ["project", "set", "--goal", H("MKARGGOAL")],
    ("project", "show"): ["project", "show"],
    ("project", "list"): ["project", "list"],
    ("project", "slots"): [["project", "slots"],
                           ["project", "slots", "opus", "2"]],
    ("project", "init-repo"): ["project", "init-repo", "--dry-run"],
    ("project", "rename"): ["project", "rename", "demo", "demo2",
                            "--dry-run"],
    ("task", "add"): [["task", "add", "t-new", H("MKARGTITLE"), "--detail",
                       H("MKARGDETAIL")],
                      ["task", "add", "t-new2", "from a template",
                       "--template", "evil"]],
    ("task", "list"): [["task", "list"], ["task", "list", "--all"]],
    ("task", "show"): [["task", "show", "t-ready"],
                       ["task", "show", "t-ask"],
                       ["task", "show", "t-blocked"],
                       ["task", "show", "t-done"]],
    ("task", "move"): ["task", "move", "t-blocked", "review", "--note",
                       H("MKARGNOTE")],
    ("task", "update"): ["task", "update", "t-ready", "--title",
                         H("MKARGUTITLE"), "--append-notes", H("MKARGANOTE")],
    ("task", "drop"): ["task", "drop", "t-sub", "--yes"],
    ("task", "comment"): ["task", "comment", "t-ready", H("MKARGCOMMENT")],
    ("task", "ask"): ["task", "ask", "t-ready", "--data", json.dumps({
        "questions": [{"header": "Q", "question": H("MKARGQ"),
                       "options": [{"label": "A"}, {"label": "B"}]}]})],
    ("task", "answer"): [("user", ["task", "answer", "t-ask", "--undo"]),
                         ["task", "answer", "t-ask", "--choice", "1"]],
    ("task", "answers"): ["task", "answers", "--no-mark"],
    ("task", "relate"): ["task", "relate", "t-ready", "related", "t-user"],
    ("task", "unrelate"): ["task", "unrelate", "t-blocked", "t-done"],
    ("task", "lint"): ["task", "lint", "--all-open"],
    ("sprint", "add"): ["sprint", "add", "S30", "--goal", H("MKARGSGOAL")],
    ("sprint", "list"): ["sprint", "list"],
    ("sprint", "start"): ["sprint", "start", S2],
    ("sprint", "close"): ["sprint", "close", "S21", "--carry-to", S2],
    ("sprint", "show"): [["sprint", "show"], ["sprint", "show", S2]],
    ("sprint", "set"): ["sprint", "set", S2, "--milestone", MS],
    ("sprint", "delete"): ["sprint", "delete", S2],
    ("sprint", "rename"): [["sprint", "rename", S2, "S2b", "--dry-run"],
                           ["sprint", "rename", S2, "S2b"]],
    ("sprint", "update"): ["sprint", "update", "S21", "--health",
                           "on-track", "--text", H("MKARGSUPD")],
    ("sprint", "updates"): [["sprint", "updates"],
                            ["sprint", "updates", "S21"]],
    ("next",): [["next"], ["next", "--sprint", "all"]],
    ("status",): [["status"], ["status", "--squads"], ["status", "--all"],
                  ["status", "--sprint", S2]],
    ("log",): [["log"], ["log", "--task", "t-ready"]],
    ("orient",): ["orient"],
    ("review",): ["review", "t-ready"],
    ("merge",): [["merge", "t-ready", "--no-serve"],
                 ["merge", "t-ready", "--no-tests", "--no-serve"]],
    ("recover",): ["recover"],
    ("comment", "add"): ["comment", "add", "t-ready", H("MKARGCOMMENT2")],
    ("comment", "list"): [["comment", "list"],
                          ["comment", "list", "t-ready"]],
    ("comment", "edit"): ["comment", "edit", "1", H("MKARGCEDIT")],
    ("comment", "delete"): ["comment", "delete", "2"],
    ("doctor", "secrets"): ["doctor", "secrets"],
    ("gc",): ["gc"],
    ("image", "list"): ["image", "list"],
    ("image", "prune"): ["image", "prune", "--older-than", "0"],
    ("home", "status"): ["home", "status"],
    ("home", "migrate"): ["home", "migrate", "--dry-run"],
    ("pm", "status"): ["pm", "status"],
    ("pm", "claim"): ["pm", "claim"],
    ("pm", "release"): ["pm", "release"],
    ("pm", "set"): ("user", ["pm", "set", "--connected-minutes", "5"]),
    # The PM's stated hold: its reason is agent text, quoted when shown.
    ("pm", "hold"): [["pm", "hold", "--reason", H("MKARGHOLD")],
                     ["pm", "hold"], ["pm", "hold", "--clear"]],
    ("host", "list"): ["host", "list", "--all"],
    ("inbox",): ("user", ["inbox"]),
    ("inbox", "read"): ("user", ["inbox", "read", "--all"]),
    ("inbox", "snooze"): ("user", ["inbox", "snooze", "task:t-ready",
                                   "--until", "1h"]),
    ("inbox", "seen"): ("user", ["inbox", "seen"]),
    ("insights",): ["insights"],
    ("insights", "runs"): ["insights", "runs"],
    ("insights", "show"): [["insights", "show"], ["insights", "show", "2"]],
    ("insights", "history"): ["insights", "history", KEY],
    ("insights", "add"): ("analyst", ["insights", "add", "--data", "{}"]),
    ("insights", "say"): ("analyst", ["insights", "say",
                                      H("MKARGISAY", one=True)[:80]]),
    ("insights", "done"): ("analyst", ["insights", "done"]),
    ("insights", "fail"): ("analyst", ["insights", "fail",
                                       H("MKARGIFAIL", one=True)]),
    ("insights", "dismiss"): ("user", ["insights", "dismiss", INS,
                                       H("MKARGDISMISS")]),
    ("insights", "wrong"): ("user", ["insights", "wrong", INS,
                                     H("MKARGWRONG")]),
    ("insights", "undo"): ("user", ["insights", "undo", INS]),
    ("insights", "act"): ["insights", "act", INS, "--dry-run"],
    ("insights", "memory"): ["insights", "memory"],
    ("insights", "ask"): ("user", ["insights", "ask", INS,
                                   H("MKARGIASK")]),
    ("insights", "answer"): ("analyst", ["insights", "answer", "--data",
                                         json.dumps(
        {"text": H("MKARGIANSWER")})]),
    ("insights", "write"): ["insights", "write"],
    ("insights", "plugins"): ["insights", "plugins", "--all"],
    ("insights", "plugins", "answer"): [
        ("user", ["insights", "plugins", "answer", "repeated_task:x-#",
                  "later"]),
        ["insights", "plugins", "answer", "repeated_task:x-#", "never"]],
    ("kb", "add"): ("worker", ["kb", "add", "kb-new", H("MKARGKBT", True),
                               "--summary", H("MKARGKBSUM")]),
    ("kb", "attempt"): ("worker", ["kb", "attempt", "kb-x", "--change",
                                   H("MKARGKBCHANGE")]),
    ("kb", "outcome"): ("worker", ["kb", "outcome", "kb-x", "1", "failed",
                                   "--correct", "--observed",
                                   H("MKARGKBOBS")]),
    ("kb", "confirm"): ["kb", "confirm", "kb-x", "1", "--observed",
                        H("MKARGKBCONF")],
    ("kb", "list"): [["kb", "list"], ["kb", "list", "--claimed"]],
    ("kb", "show"): [["kb", "show", "kb-x"],
                     ["kb", "show", "kb-page", "--history"]],
    ("kb", "search"): ["kb", "search", "MKKBTITLE"],
    ("kb", "edit"): ("worker", ["kb", "edit", "kb-x", "--summary",
                                H("MKARGKBEDIT")]),
    ("kb", "remove"): ["kb", "remove", "kb-page"],
    ("kb", "restore"): ["kb", "restore", "kb-x"],
    ("kb", "link"): ["kb", "link", "kb-x", "t-user"],
    ("kb", "unlink"): ["kb", "unlink", "kb-x", "t-ready"],
    ("kb", "brief"): [["kb", "brief", "--task", "t-ready"],
                      ["kb", "brief"]],
    ("kb", "import"): ["kb", "import", "{world}/kb-export.json",
                       "--dry-run"],
    ("kb", "spike"): ["kb", "spike", "--all", "--dry-run"],
    ("kb", "setup"): ["kb", "setup"],
    ("kb", "export"): ["kb", "export"],
    ("lan", "status"): ["lan", "status"],
    ("lan", "logout-all"): ["lan", "logout-all"],
    ("lan", "off"): ["lan", "off"],
    ("lan", "clear"): ["lan", "clear"],
    ("lan", "passcode"): SKIP,
    ("milestone", "add"): ["milestone", "add", "M2", "--goal",
                           H("MKARGMSGOAL")],
    ("milestone", "list"): ["milestone", "list"],
    ("milestone", "show"): ["milestone", "show", MS],
    ("milestone", "update"): ["milestone", "update", MS, "--goal",
                              H("MKARGMSGOAL2")],
    ("milestone", "close"): ["milestone", "close", MS, "--force"],
    ("milestone", "reopen"): ["milestone", "reopen", MS],
    ("milestone", "remove"): ["milestone", "remove", MS],
    ("milestone", "move"): ["milestone", "move", MS, "--top"],
    ("model", "list"): ["model", "list"],
    ("model", "show"): ["model", "show", "opus"],
    ("model", "add"): ["model", "add", "m2", "--provider", "anthropic",
                       "--model-id", "x"],
    ("model", "update"): ["model", "update", "opus", "--model-id", "y"],
    ("model", "remove"): ["model", "remove", "nope"],
    ("model", "enable"): ["model", "enable", "opus"],
    ("model", "disable"): ["model", "disable", "opus"],
    ("model", "set-key"): SKIP,
    ("model", "clear-key"): SKIP,
    ("model", "test"): SKIP,
    ("model", "discover"): SKIP,
    ("plugin", "list"): ["plugin", "list", "--all"],
    ("plugin", "info"): ["plugin", "info", "nope"],
    ("plugin", "add"): SKIP,
    ("plugin", "enable"): ["plugin", "enable", "nope"],
    ("plugin", "disable"): ["plugin", "disable", "nope"],
    ("plugin", "remove"): ["plugin", "remove", "nope"],
    ("plugin", "doctor"): ["plugin", "doctor"],
    ("prefs", "get"): ["prefs", "get", "note.x"],
    ("prefs", "list"): ["prefs", "list"],
    ("prefs", "set"): ["prefs", "set", "note.y", H("MKARGPREF", True)],
    ("prefs", "unset"): ["prefs", "unset", "note.x"],
    ("qa", "checklist"): ["qa", "checklist"],
    ("qa", "status"): ["qa", "status"],
    ("qa", "report"): ["qa", "report", "S21"],
    ("qa", "plan"): ["qa", "plan", "S21"],
    ("qa", "delivered"): ["qa", "delivered", "S21"],
    ("request", "add"): ("user", ["request", "add", H("MKARGREQ"),
                                  "--no-assistant"]),
    ("request", "list"): [["request", "list"], ["request", "list",
                                                "--open"]],
    ("request", "show"): ["request", "show", "1"],
    ("request", "reply"): ("assistant", ["request", "reply", "1",
                                         H("MKARGREPLY")]),
    ("request", "ack"): ["request", "ack", "2", H("MKARGACK")],
    ("request", "close"): ["request", "close", "2", "--status",
                           "declined"],
    ("request", "wait"): ["request", "wait", "--timeout", "0"],
    ("request", "ask"): ("assistant", ["request", "ask", "1", "--data",
                                       json.dumps({"questions": [{
                                           "header": "Q",
                                           "question": H("MKARGRQ"),
                                           "options": [{"label": "A"},
                                                       {"label": "B"}]}]})]),
    ("request", "result"): ("assistant", ["request", "result", "1",
                                          "--data", json.dumps(
                                              {"understood": H("MKARGUND"),
                                               "answer": H("MKARGRESULT"),
                                               "instructions": [
                                                   H("MKARGINSTR")]})]),
    ("roadmap", "show"): ["roadmap", "show"],
    ("roadmap", "vision"): ("user", ["roadmap", "vision", H("MKARGVIS")]),
    ("roadmap", "say"): ("owner", ["roadmap", "say", H("MKARGRMSAY")]),
    ("roadmap", "ask"): ("owner", ["roadmap", "ask", "--data", json.dumps(
        {"questions": [{"header": "Q", "question": H("MKARGRMQ"),
                        "options": [{"label": "A"}, {"label": "B"}]}]})]),
    ("roadmap", "answer"): ("user", ["roadmap", "answer", "--data",
                                     json.dumps({"answers": [{
                                         "selected": [],
                                         "other": H("MKARGRMA")}]})]),
    ("roadmap", "item", "add"): ("owner", ["roadmap", "item", "add",
                                           H("MKARGRMITEM", True)[:100],
                                           "--goal", H("MKARGRMGOAL")]),
    ("roadmap", "item", "update"): ("user", ["roadmap", "item", "update",
                                              "1", "--goal",
                                              H("MKARGRMGOAL2")]),
    ("roadmap", "item", "move"): ("owner", ["roadmap", "item", "move", "1",
                                            "--down"]),
    ("roadmap", "item", "remove"): ("owner", ["roadmap", "item", "remove",
                                              "1"]),
    ("roadmap", "item", "restore"): ("owner", ["roadmap", "item",
                                               "restore", "1"]),
    ("roadmap", "approve"): ("user", ["roadmap", "approve", "1"]),
    ("roadmap", "unapprove"): ("user", ["roadmap", "unapprove", "1"]),
    ("roadmap", "ack"): ["roadmap", "ack", "1", "--note", H("MKARGRMACK")],
    ("roadmap", "planned"): ["roadmap", "planned", "1", "--sprint", "S21"],
    ("roadmap", "propose"): ("user", ["roadmap", "propose",
                                      H("MKARGPROPOSE")]),
    ("route",): [["route", "t-ready"], ["route", "rule", "list"]],
    ("run", "start"): ["run", "start", "t-blocked", "--note",
                       H("MKARGRUNNOTE")],
    ("run", "finish"): ["run", "finish", "t-ready", "--outcome", "ok",
                        "--verdict", H("MKARGVERDICT", True),
                        "--report", "{world}/transcript.jsonl"],
    ("run", "alive"): ["run", "alive", "t-ready", "--minutes", "30",
                       "--note", H("MKARGALIVE")],
    ("run", "attach"): ["run", "attach", "t-ready", "--transcript",
                        "{world}/transcript.jsonl"],
    ("run", "transcript"): ["run", "transcript", "t-ready"],
    ("run", "archive-transcript"): ["run", "archive-transcript", "t-ready"],
    ("run", "list"): [["run", "list", "t-done"], ["run", "list", "t-ready"]],
    ("serve",): ["serve", "--status"],
    ("source", "list"): ["source", "list"],
    ("source", "status"): ["source", "status", "missing"],
    ("source", "show"): ["source", "show", "missing"],
    ("source", "add-folder"): ("user", ["source", "add-folder", "fixture", "/missing", "--content", "notes"]),
    ("source", "pause"): ("user", ["source", "pause", "missing"]),
    ("source", "resume"): ("user", ["source", "resume", "missing"]),
    ("source", "remove"): ("user", ["source", "remove", "missing"]),
    ("source", "check-output"): ["source", "check-output", "--from", "{world}/source",
                                 "--mode", "fetch", "--file", "{world}/source-items.json",
                                 "--status", "0", "--secret-file", "{world}/source-synthetic-secret"],
    ("source", "secret"): SKIP,
    ("source", "propose"): ["source", "propose", "fixture", "--from", "{world}/source"],
    ("source", "approve"): ("user", ["source", "approve", "missing", "0123456789ab"]),
    ("source", "try"): SKIP,
    ("skill", "list"): ["skill", "list"],
    ("skill", "show"): ["skill", "show", "fixture-job"],
    ("skill", "add"): ("user", ["skill", "add", "--file", "{world}/skill-add.json"]),
    ("skill", "edit"): ("user", ["skill", "edit", "fixture-job", "--revision",
                                "1", "--file", "{world}/skill-edit.json"]),
    ("skill", "copy"): ("user", ["skill", "copy", "fixture-job", "--slug",
                                "job-copy"]),
    ("skill", "delete"): ("user", ["skill", "delete", "fixture-job",
                                  "--revision", "1"]),
    # The fixture job has no model: run is refused before any launch.
    ("skill", "run"): ("user", ["skill", "run", "fixture-job", "--revision",
                               "1"]),
    ("skill", "stop"): ("user", ["skill", "stop", "1"]),
    ("skill", "history"): ["skill", "history"],
    ("skill", "undo"): ("user", ["skill", "undo", "1"]),
    ("skill", "result"): ["skill", "result", "1"],
    ("skill", "answer"): ("user", ["skill", "answer", "1", "--file",
                                  "{world}/skill-edit.json"]),
    ("skill", "schedule", "show"): ["skill", "schedule", "show", "fixture-job"],
    ("skill", "schedule", "history"): ["skill", "schedule", "history", "fixture-job"],
    ("skill", "schedule", "status"): ["skill", "schedule", "status"],
    ("skill", "schedule", "set"): ("user",
        ["skill", "schedule", "set", "fixture-job",
         "--revision", "1", "--job-revision", "1", "--file", "{world}/skill-schedule.json"]),
    ("skill", "schedule", "pause"): ("user",
        ["skill", "schedule", "pause", "fixture-job", "--revision", "1"]),
    ("skill", "schedule", "resume"): ("user",
        ["skill", "schedule", "resume", "fixture-job",
         "--revision", "1", "--job-revision", "1"]),
    ("skill", "schedule", "skip-next"): ("user",
        ["skill", "schedule", "skip-next", "fixture-job", "--revision", "1"]),
    ("skill", "schedule", "run-now"): ("user",
        ["skill", "schedule", "run-now", "fixture-job",
         "--revision", "1", "--job-revision", "1"]),
    ("skill", "schedule", "remove"): ("user",
        ["skill", "schedule", "remove", "fixture-job", "--revision", "1"]),
    ("skill", "schedule", "pause-all"): ("user",
        ["skill", "schedule", "pause-all", "--revision", "1"]),
    ("skill", "schedule", "resume-all"): ("user",
        ["skill", "schedule", "resume-all", "--revision", "1"]),
    ("skill", "schedule", "limit"): ("user",
        ["skill", "schedule", "limit", "501", "--revision", "1"]),
    # A saved job draft (agent_text_world._skill_draft). Only the user
    # starts, answers, saves, cancels, retries or discards one: refused to
    # every reader here. Only that draft's own assistant records questions
    # or a draft: refused to the PM.
    ("skill", "draft", "list"): ["skill", "draft", "list"],
    ("skill", "draft", "show"): [["skill", "draft", "show", "{draft}"],
                                 ("user", ["skill", "draft", "show",
                                           "{draft}"])],
    ("skill", "draft", "start"): ["skill", "draft", "start",
                                  H("MKARGDRAFT")],
    ("skill", "draft", "answer"): ["skill", "draft", "answer", "{draft}",
                                   "--data", json.dumps({"answers": [
                                       {"other": H("MKARGDRAFTANS")}]})],
    ("skill", "draft", "save"): ["skill", "draft", "save", "{draft}"],
    ("skill", "draft", "cancel"): ["skill", "draft", "cancel", "{draft}"],
    ("skill", "draft", "retry"): ["skill", "draft", "retry", "{draft}"],
    ("skill", "draft", "discard"): ["skill", "draft", "discard", "{draft}"],
    ("skill", "draft", "ask"): ["skill", "draft", "ask", "{draft}", "--data",
                                json.dumps({"questions": [{
                                    "header": "Q", "question": H("MKARGDQ"),
                                    "options": [{"label": "A"},
                                                {"label": "B"}]}]})],
    ("skill", "draft", "propose"): ["skill", "draft", "propose", "{draft}",
                                    "--data", json.dumps({"job": {
                                        "title": "t", "instructions":
                                        H("MKARGDJOB")}})],
    ("skill", "schedule", "tick"): ("user", ["skill", "schedule", "tick"]),
    # The scheduler's timer: the user at a terminal only, so refused here
    # (tests/test_skill_schedule_install.py runs it with fake programs).
    ("skill", "schedule", "install"): ("user", ["skill", "schedule", "install"]),
    ("skill", "schedule", "stop"): ("user", ["skill", "schedule", "stop"]),
    ("skill", "schedule", "start"): ("user", ["skill", "schedule", "start"]),
    ("skill", "schedule", "uninstall"): ("user", ["skill", "schedule", "uninstall"]),
    ("tui",): ["tui"],
    ("squad", "add"): ["squad", "add", "api", "--goal", H("MKARGSQGOAL")],
    ("squad", "list"): ["squad", "list"],
    ("squad", "show"): [["squad", "show", "web"], ["squad", "show", "ops"]],
    ("squad", "update"): ["squad", "update", "web", "--goal",
                          H("MKARGSQGOAL2")],
    ("squad", "remove"): ["squad", "remove", "web", "--force"],
    ("squad", "assign"): ["squad", "assign", "t-user", "web"],
    ("squad", "which"): ["squad", "which", "web/x.js"],
    ("squad", "launch"): [["squad", "launch", "web", "--dry-run"],
                          ["squad", "launch", "ops", "--dry-run"]],
    ("squad", "ps"): ["squad", "ps"],
    ("squad", "stop"): ["squad", "stop", "web"],
    ("squad", "logs"): ["squad", "logs", "web"],
    ("squad", "resume"): ["squad", "resume", "web", "--dry-run"],
    ("squad", "integrate"): ["squad", "integrate", "web", "--no-serve"],
    ("squad", "thread"): [["squad", "thread", "web", "--no-mark"],
                          ("lead", ["squad", "thread", "web", "--no-mark"])],
    ("squad", "say"): ["squad", "say", "web", H("MKARGSQSAY")],
    ("squad", "ask"): ("lead", ["squad", "ask", "web", "--data", json.dumps(
        {"questions": [{"header": "Q", "question": H("MKARGSQQ"),
                        "options": [{"label": "A"}, {"label": "B"}]}]})]),
    ("squad", "answer"): ["squad", "answer", "web", "--data", json.dumps(
        {"answers": [{"selected": [], "other": H("MKARGSQA")}]})],
    ("squad", "read"): ("lead", ["squad", "read", "web"]),
    ("squad", "threads"): ["squad", "threads"],
    ("squad", "wake"): ["squad", "wake", "web"],
    ("squad", "type", "list"): ["squad", "type", "list"],
    ("squad", "type", "show"): [["squad", "type", "show", "evil"],
                                ["squad", "type", "show", "broken"],
                                ["squad", "type", "show", "writing"]],
    ("squad", "type", "brief"): ["squad", "type", "brief", "--task",
                                 "t-ready"],
    ("squad", "type", "new"): ["squad", "type", "new", "mine", "--from",
                               "evil"],
    # Only the user at a terminal: refused to every reader here (the
    # user's accepted text is tests/test_squad_type_grants.py's).
    ("squad", "grant"): [["squad", "grant", "web", "web"],
                         ["squad", "grant", H("MKARGSQGRANT"), "web"]],
    ("squad", "type", "accept"): [["squad", "type", "accept", "evil"],
                                  ["squad", "type", "accept", "evil",
                                   "--withdraw"]],
    ("squad", "archive"): ["squad", "archive", "web", "--yes"],
    ("squad", "restore"): ["squad", "restore", "web"],
    ("stats",): [["stats"], ["stats", "--by", "label"]],
    ("template", "list"): ["template", "list"],
    ("template", "show"): ["template", "show", "evil"],
    ("template", "path"): ["template", "path"],
    ("test",): ["test"],
    ("update",): SKIP,
    ("triage", "add"): ["triage", "add", H("MKARGTRIAGE", True),
                        "--detail", H("MKARGTDETAIL")],
    ("triage", "list"): [["triage", "list"],
                         ["triage", "list", "--status", "declined"]],
    ("triage", "show"): [["triage", "show", "1"], ["triage", "show", "2"]],
    ("triage", "accept"): ["triage", "accept", "1"],
    ("triage", "decline"): ["triage", "decline", "1", "--reason",
                            H("MKARGTDECLINE")],
    ("triage", "duplicate"): ["triage", "duplicate", "1", "t-ready"],
    ("triage", "snooze"): ["triage", "snooze", "1", "--until", "2d"],
    ("triage", "reopen"): ["triage", "reopen", "2"],
    ("view", "list"): ["view", "list"],
    ("view", "show"): ["view", "show", VIEW],
    ("view", "add"): ["view", "add", H("MKARGVIEW", True)[:40],
                      "--definition", '{"owner": ["pm"]}'],
    ("view", "delete"): ["view", "delete", VIEW],
    ("worker", "launch"): ["worker", "launch", "t-blocked", "--runner",
                           "claude", "--brief", "{world}/brief.md",
                           "--dry-run"],
    ("worker", "ps"): ["worker", "ps"],
    ("worker", "stop"): ["worker", "stop", "t-ready"],
    ("worker", "logs"): ["worker", "logs", "t-ready"],
    ("worker", "wait"): ["worker", "wait", "--timeout", "0"],
}

# Why the commands marked SKIP are not run.
SKIPPED = {
    ("lan", "passcode"): "reads a passcode from a terminal or stdin and "
                         "prints only its own text (tests/test_lan.py)",
    ("source", "secret"): "requires the user's terminal to enter a source secret",
    ("source", "try"): "requires the user's terminal to show source records",
    ("model", "set-key"): "stores a key in the macOS Keychain",
    ("model", "clear-key"): "removes a key from the macOS Keychain",
    ("model", "test"): "calls the model provider over the network",
    ("model", "discover"): "runs the codex program (codex debug models; "
                           "tests/test_codex_models.py fakes it)",
    ("plugin", "add"): "installs code; a plugin's text is code the user "
                       "chose to run, not someone else's words",
    ("update",): "fetches from the install's origin and moves its checkout "
                 "(tests/test_update.py runs it in temp clones)",
}


def parser_commands():
    """Every command path of the parser (plugins off) that runs: the
    leaves and the groups with a handler of their own."""
    out = []

    def walk(p, path):
        subs = [a for a in p._actions
                if isinstance(a, argparse._SubParsersAction)]
        if not subs or (path and p.get_default("func")):
            out.append(tuple(path))
        if subs:
            for name, sp in subs[0].choices.items():
                walk(sp, path + [name])
    walk(cli.build_parser([], plugins=False), [])
    return out


PLACE = re.compile(r"\{(milestone|sprint2|view|insight|insight_key|world)\}")


def runs(world):
    """``[(command, who, argv)]`` for every entry, ids filled in."""
    fill = dict(world.ids, world=world.live)
    out = []
    for command, entry in COMMANDS.items():
        if entry == SKIP:
            continue
        if isinstance(entry, tuple):
            entry = [entry]
        elif entry and isinstance(entry[0], str):
            entry = [entry]
        for one in entry:
            who, argv = one if isinstance(one, tuple) else (PM, one)
            argv = [PLACE.sub(lambda m: str(fill[m.group(1)]), a)
                    for a in argv]
            out.append((command, who, argv))
    return out


FENCE_OPEN = re.compile(r"(`{4,})text")


def split_fences(text):
    """``(rest, fenced)``: the lines outside pm's reference-data fences
    and inside them. A fence opens with a line of N >= 4 backticks and
    ``text`` (:func:`pmtool.ref_fence.wrap`, ``pm kb brief``) and closes
    at the next line of exactly N backticks. Hostile text always starts
    with its marker, so text that leaked before a forged opener is still
    found."""
    rest, fenced, close = [], [], None
    for line in text.split("\n"):
        if close is not None:
            if line == close:
                close = None
            else:
                fenced.append(line)
            continue
        m = FENCE_OPEN.fullmatch(line)
        if m:
            close = m.group(1)
            continue
        rest.append(line)
    return rest, fenced


JSON_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
# An event line (pm log, pm task show): its data is JSON whose strings
# are data, every non-ASCII character escaped (ref_fence.event_json).
EVENT_LINE = re.compile(r"^\s*\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ  #\d+ ")


def outside(text):
    """What is outside the quotes and fences of ``text`` (and outside the
    JSON strings of event lines)."""
    rest, _ = split_fences(text)
    rest = [JSON_STRING.sub('""', l) if EVENT_LINE.match(l) else l
            for l in rest]
    return re.sub(r"“[^”\n]*”", "“”", "\n".join(rest))


def leaks(text):
    """The hostile pieces of ``text`` outside a quote or a fence."""
    rest = outside(text)
    found = sorted(set(re.findall(r"MK[A-Z0-9]+", rest)))
    for what, needle in (("inject", INJECT), ("fence", FENCE),
                         ("tildes", "~~~"), ("esc", "\x1b"), ("cr", "\r")):
        if needle in rest:
            found.append(what)
    found += ["bidi U+%04X" % ord(ch) for ch in BIDI if ch in rest]
    return found


def tags(text):
    return set(re.findall(r"MK[A-Z0-9]+", text))


class Case(unittest.TestCase):
    world = None

    @classmethod
    def setUpClass(cls):
        cls.world = aw.make()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.world.root, ignore_errors=True)

    def agent(self, who):
        return "pm" if who == "user" else who


class EveryCommandDecided(unittest.TestCase):
    def test_every_command_has_an_entry(self):
        have = set(COMMANDS)
        parser = set(parser_commands())
        self.assertGreater(len(parser), 150)
        self.assertEqual(sorted(parser - have), [],
                         "a command without an entry in COMMANDS: give it "
                         "an argv built from the seeded records, or SKIP "
                         "with a reason in SKIPPED")
        self.assertEqual(sorted(have - parser), [], "stale entries")
        for command, entry in COMMANDS.items():
            if entry == SKIP:
                self.assertIn(command, SKIPPED)


class AgentReader(Case):
    def test_nothing_outside_a_quote_or_fence(self):
        """As an agent: no marker outside a quote, a fence or an event's
        JSON string, on stdout or stderr; the "quoted data" sentence at
        most once."""
        bad = []
        for command, who, argv in runs(self.world):
            who = self.agent(who)
            rc, out, err = self.world.run(who, argv)
            if "Traceback" in err:
                bad.append((" ".join(argv)[:60], who, "traceback",
                            err[-300:]))
                continue
            found = leaks(out) + ["stderr " + x for x in leaks(err)]
            if out.count(ref_fence.QUOTED) > 1:
                found.append("the quoted-data sentence %d times"
                             % out.count(ref_fence.QUOTED))
            if found:
                bad.append((" ".join(argv)[:60], who, found))
        self.assertEqual(bad, [], "\n".join(map(repr, bad)))


class UserReader(Case):
    def test_the_user_reads_it_raw(self):
        bad = []
        for command, who, argv in runs(self.world):
            rc, out, err = self.world.run("user", argv)
            if ref_fence.QUOTED in out or "“MK" in out:
                bad.append((" ".join(argv)[:60], "quoted for the user"))
        self.assertEqual(bad, [], "\n".join(map(repr, bad)))


class JsonIsData(Case):
    def test_json_is_never_quoted(self):
        """--json is data for every reader (and the same as before this
        change: checked against main when it was made)."""
        bad = []
        for command, who, argv in runs(self.world):
            rc, out, err = self.world.run(self.agent(who), ["--json"] + argv)
            try:
                json.loads(out)
            except ValueError:
                bad.append((" ".join(argv)[:60], "not JSON", out[:80]))
                continue
            if ref_fence.QUOTED in out or "\u201cMK" in out \
                    or "backticks):" in out:
                bad.append((" ".join(argv)[:60], "quoted"))
        self.assertEqual(bad, [], "\n".join(map(repr, bad)))


class Helpers(unittest.TestCase):
    def test_event_json_stays_json_for_an_agent(self):
        data = {"note": hostile("MKNOTE"), "run": 3,
                "changes": {"title": {"new": hostile("MKNEW") * 3}}}
        s = ref_fence.event_json(data, user=False)
        self.assertLessEqual(len(s), 160, s)
        v = json.loads(s)  # valid JSON, values shortened
        self.assertEqual(v["run"], 3)
        self.assertTrue(v["note"].startswith("pm: MKNO"), v)
        self.assertTrue(all(ord(c) < 128 for c in s), s)
        self.assertNotIn("\n", s)
        short = {"to": "done"}
        self.assertEqual(ref_fence.event_json(short, user=False),
                         '{"to": "done"}')
        # The user's form is what pm always printed.
        u = ref_fence.event_json(data, user=True)
        self.assertTrue(u.endswith("...") and len(u) == 160, u)
        self.assertIn(BIDI[:4], ref_fence.event_json({"t": BIDI},
                                                     user=True))

    def test_once_and_framed(self):
        q = ref_fence.QUOTED
        text = "Waiting “x”. " + q + "\nline “y”\n" + q
        self.assertEqual(ref_fence.once(text), "Waiting “x”. " + q
                         + "\nline “y”")
        self.assertEqual(ref_fence.once("a\n" + q), "a\n" + q)
        self.assertEqual(ref_fence.framed(ref_fence.once(text), user=False)
                         .count(q), 1)

    def test_named_and_json_run(self):
        self.assertEqual(ref_fence.named("S 1", user=True), "'S 1'")
        self.assertEqual(ref_fence.named("S 1", user=False), "“S 1”")
        self.assertEqual(ref_fence.named("S1", user=False), "S1")
        env = dict(aw.ACTORS["pm"])
        with mock.patch.dict("os.environ", env):
            self.assertFalse(ref_fence.for_user())
            ref_fence.json_run(True)
            try:
                self.assertTrue(ref_fence.for_user())
            finally:
                ref_fence.json_run(False)
            self.assertFalse(ref_fence.for_user())

    def test_error_text_drops_bidi_and_controls_for_an_agent(self):
        msg = "no view 'x%s\x1b[2J'" % BIDI
        self.assertEqual(ref_fence.error_text(msg, user=True), msg)
        self.assertEqual(ref_fence.error_text(msg, user=False),
                         "no view 'x[2J'")


if __name__ == "__main__":
    unittest.main()
