"""Helpers for tests/qa/test_cli_sprint14.py (qa-s14-cli).

Mixins for the tests/qa ``S10Case`` fixture (a throwaway PM_DB, PM_HOME,
HOME and git repo; ``pm serve --port 0`` servers on that DB only):

* :class:`GoalMixin`: goal requests the way the assistant records them
  (``pm request result``), the PM's steps from skills/pm/SKILL.md *Plan a
  goal request*, the board's Undo on a QA server, and the QA fake
  ``claude`` of scripts/qa/s14_fake_goal.py for malformed assistant
  results.
* :func:`readme_commands`: the ``pm ...`` commands named in SKILL.md's
  CLI table.

Standard library only.
"""

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FAKE_GOAL = os.path.join(HERE, "s14_fake_goal.py")


class GoalMixin:
    """Needs ``S10Case`` (pm, j, run_pm, bin, env, wait_for) and the
    sprint-13 ``Base`` (api, serve, add_request, request_rows)."""

    def goal_request(self, body="A big goal", goal=None, **extra):
        """A request (no assistant) with a goal result recorded as the
        assistant would; returns its id."""
        rid = self.add_request(body)
        data = dict(extra, goal=goal or {"title": "Goal: " + body})
        self.pm("request", "result", str(rid), "--data", json.dumps(data))
        return rid

    def file_tasks(self, sprint, slugs, label="from-user", rid=None):
        """The goal's tasks, as SKILL.md files them: ``--request rid`` ties
        each to the request (since fixes-s14, 5696e5a/8e5e84c, a plan links
        only tasks tied to it and refuses a sprint with none)."""
        prev = None
        for slug in slugs:
            argv = ["task", "add", slug, "Do " + slug, "--sprint", sprint,
                    "--priority", "P1", "--detail",
                    "Build it. Done when the test passes."]
            if rid is not None:
                argv += ["--request", str(rid)]
            if label:
                argv += ["--label", label]
            if prev:
                argv += ["--dep", prev]
            self.pm(*argv)
            prev = slug

    def plan_like_skill(self, rid, sprint, slugs, new=True, *close_extra):
        """SKILL.md *Plan a goal request* steps 1-5: ack, sprint add (when
        ``new``), tasks with --sprint/--request/--dep/from-user, reply,
        close."""
        self.pm("request", "ack", str(rid), "Planning this as a sprint.")
        if new:
            self.pm("sprint", "add", sprint, "--goal",
                    self.j("request", "show", str(rid))["goal"]["title"])
        self.file_tasks(sprint, slugs, rid=rid)
        self.pm("request", "reply", str(rid), "Planned as sprint %s: %d "
                "tasks." % (sprint, len(slugs)))
        return self.j("request", "close", str(rid), "--status", "planned",
                      "--sprint", sprint, *close_extra)

    def undo(self, rid):
        """The board's Undo (POST /api/requests/<p>/<id>/undo) on this
        test's own server (``self.serve()`` first)."""
        return self.api("POST", "/api/requests/demo/%d/undo" % rid, {})

    def use_goal_fake(self, result, fix=None, file_slug=None):
        """scripts/qa/s14_fake_goal.py as ``claude``: its first run records
        ``result`` (a str is sent as is), the nudged run ``fix``."""
        from tests.qa.test_cli_sprint10 import PY, write_exe
        from tests.qa.test_cli_sprint9 import PM
        fake = os.path.join(self.bin, "claude")
        with open(FAKE_GOAL) as f:
            write_exe(fake, "#!%s\n" % PY + f.read().split("\n", 1)[1])
        write_exe(os.path.join(self.bin, "pm"),
                  '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (PY, PM))
        self.goal_log = os.path.join(self.tmp, "goal-fake.jsonl")
        enc = (lambda v: v if isinstance(v, str) else json.dumps(v))
        self.env.update({"PM_CLAUDE_BIN": fake, "QA_GOAL_LOG": self.goal_log,
                         "PATH": self.bin + os.pathsep +
                         os.environ.get("PATH", "")})
        self.env.pop("QA_GOAL_FIX", None)
        self.env.pop("QA_GOAL_FILE", None)
        if result is not None:
            self.env["QA_GOAL_RESULT"] = enc(result)
        else:
            self.env.pop("QA_GOAL_RESULT", None)
        if fix is not None:
            self.env["QA_GOAL_FIX"] = enc(fix)
        if file_slug:
            self.env["QA_GOAL_FILE"] = file_slug

    def goal_fake_calls(self):
        if not os.path.exists(self.goal_log):
            return []
        with open(self.goal_log) as f:
            return [json.loads(x) for x in f if x.strip()]


def skill_commands():
    """``pm <word> [<word>]`` named in the first column of SKILL.md's CLI
    reference table (rows starting with ``| `pm``), e.g. ``pm sprint
    delete``; option-only rows (``pm --json``) give ``pm``."""
    with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
              encoding="utf-8") as f:
        text = f.read()
    out = []
    for line in text.splitlines():
        if not line.startswith("| `pm"):
            continue
        first = re.split(r"(?<!\\)\|", line)[1]  # "\|" is inside a cell
        for cmd in re.findall(r"`(pm [^`]*)`", first):
            words = []
            for w in cmd.split()[1:3]:
                if not re.fullmatch(r"[a-z][a-z-]*", w):
                    break
                words.append(w)
            name = " ".join(["pm"] + words)
            if name not in out:
                out.append(name)
    return out
