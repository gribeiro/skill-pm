"""User-facing text says "host" where it means the host (task
host-neutral-wording, roadmap goal "No part needs Claude").

The PM skill runs in Claude Code, Codex and Antigravity. So the skill, the
command help, error and refusal messages, the board, README.md,
README_AGENTS.md (its ``reference/`` fragments) and ``docs/`` say "host",
or name all three, wherever they say Claude today. ``tests/
host_wording_scan.py`` finds every place that still says the word (it
leaves out names that can't change, such as ``CLAUDECODE``,
``~/.claude/...`` and the ``claude-code`` key, and "Claude Code" next to
Codex and Antigravity). Each such place must be in ``ALLOWED`` with its
reason. The entries whose reason ends "until host-runner lands" are what
still runs only through the ``claude`` program: the rest of the roadmap
goal's to-do list.

An entry is ``(file, anchor, reason)``: it covers the places in ``file``
whose text (a line, or a Python string) contains ``anchor``; an anchor of
``None`` covers the whole file (dated records only). Every entry must
still match something, so a fixed place leaves the list."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import host_wording_scan as scan  # noqa: E402

# Reasons. "until host-runner lands": runs only through claude today.
LEADS = "squad leads run through claude -p until host-runner lands"
ASSISTANT = ("the Ask the PM assistant runs through claude -p until "
             "host-runner lands")
OWNER = ("the Roadmap's product owner runs through claude -p until "
         "host-runner lands")
ANALYST = ("the Insights analyst runs through claude -p until host-runner "
           "lands")
FOUR = ("names what runs only through claude (leads, assistant, product "
        "owner, analyst) until host-runner lands")
RUNNER = ("pm worker launch's claude runner (the default for anthropic "
          "models) runs the claude program until host-runner lands")
BINARY = ("names the claude program pm starts for leads, the claude "
          "runner, the assistant, the product owner and the analyst until "
          "host-runner lands")
TWO_LEADS = ("names both hosts a squad lead runs on: Claude Code, or Codex "
             "for a Codex lead model (squad-lead-on-codex)")
CC = "about Claude Code itself: its tools, flags, folders or formats"
SEEDED = ("the seeded opus, sonnet and haiku run as Claude Code's "
          "sub-agents; other hosts need a host alias")
DISPLAY = "the host's display name"
RECORD = "a dated record of a run or study made with Claude Code"
MASKING = "masking is frozen and outside this task"
CODEX_LIKE_CLAUDE = ("compares a Codex worker with a claude-runner or Claude "
                     "Code worker, which has no file sandbox either")

ALLOWED = [
    # skills/pm/SKILL.md
    ("skills/pm/SKILL.md", '`claude -p "/pm squad-lead NAME: <goal>"`', LEADS),
    ("skills/pm/SKILL.md", "- **Claude Code:** call the `Agent` tool", CC),
    ("skills/pm/SKILL.md", "because its `claude -p` session ends when its "
     "turn ends", LEADS),
    ("skills/pm/SKILL.md", "with `SendMessage` (Claude Code, using its "
     "agent id)", CC),
    ("skills/pm/SKILL.md", "`pm squad launch` spawns a headless `claude "
     "-p` lead, so squads need `claude`", LEADS),
    ("skills/pm/SKILL.md", "(`--dry-run` prints the `claude` argv)", LEADS),
    ("skills/pm/SKILL.md", "you are headless: your `claude -p` session",
     LEADS),
    # README.md
    ("README.md", "still run only through the `claude` program", FOUR),
    # README_AGENTS.md (prose; the generated regions are in reference/)
    ("README_AGENTS.md", "still run only through the `claude` program "
     "(Claude Code's command-line tool), so they need it", FOUR),
    ("README_AGENTS.md", "**What still needs the `claude` program:**",
     FOUR),
    ("README_AGENTS.md", "A squad's lead PM runs as a detached headless "
     "Claude Code session", LEADS),
    ("README_AGENTS.md", "- **`pm squad launch NAME`** starts `claude -p",
     LEADS),
    ("README_AGENTS.md", "- **The wrapper:** `claude` runs under", LEADS),
    ("README_AGENTS.md", "- **The lead's rules:** every launch and resume",
     LEADS),
    ("README_AGENTS.md", "- **Defaults:** model = the squad's "
     "`worker_model`", LEADS),
    ("README_AGENTS.md", "- **`pm squad stop NAME`** sends SIGINT", LEADS),
    ("README_AGENTS.md", "- **Files:** the executable is `$PM_CLAUDE_BIN`",
     LEADS),
    ("README_AGENTS.md", "`claude --resume` finds a session only from "
     "there", LEADS),
    ("README_AGENTS.md", "These names come from Claude Code 2.1.332's "
     "result schema", LEADS),
    ("README_AGENTS.md", "| `pm worker launch SLUG [--model NAME] "
     "[--runner claude", RUNNER),
    ("README_AGENTS.md", "(turns and cost for `claude`, tokens for `codex`)", RUNNER),
    ("README_AGENTS.md", "(a readable summary for `claude`'s stream-json and",
     RUNNER),
    ("README_AGENTS.md", "- **On exit.** A worker that exits 0", RUNNER),
    ("README_AGENTS.md", "- **Runners.** The model's `runner` picks one",
     RUNNER),
    ("README_AGENTS.md", "- `claude`: `claude -p <brief>", RUNNER),
    ("README_AGENTS.md", "also replaces the `claude` or `codex` template",
     RUNNER),
    ("README_AGENTS.md", "- **The API key** (from `--api-key-env`'s",
     RUNNER),
    ("README_AGENTS.md", "- **What was tried.** No runner CLI has been run",
     RUNNER),
    # reference/ (README_AGENTS.md's generated regions)
    ("reference/development.md", "[--cli-runner auto|codex|claude|none]",
     RUNNER),
    ("reference/docs.md", "`docs/squads-spike.md`: spike on running squad "
     "leads", LEADS),
    ("reference/docs.md", "summarizes a `claude -p --output-format "
     "stream-json` log", LEADS),
    ("reference/host-neutral-wording.md", "Every place that still says "
     "Claude is in its `ALLOWED` list", "describes this test"),
    ("reference/models-and-api-keys.md", "Presets: `openai` = provider",
     SEEDED),
    ("reference/no-real-agent-from-a-temp-home.md", "a default-named "
     "`claude`/`codex` is refused", BINARY),
    ("reference/plugins.md", "a Claude-Code-style `hooks.json`", CC),
    ("reference/requests-ask-the-pm.md", "is a headless `claude -p` "
     "session started like a squad lead", ASSISTANT),
    ("reference/requests-ask-the-pm.md", "No cost cap by default and "
     "`--max-turns 40`", ASSISTANT),
    ("reference/roadmap-plan-future-sprints.md", "The product owner run "
     "(`pm roadmap propose`", OWNER),
    ("reference/runs-and-stats.md", "**Transcripts.** A run can record its "
     "agent's transcript", CC),
    ("reference/runs-and-stats.md", "**The Insights analyst run**",
     ANALYST),
    ("reference/squad-commands.md", "start the squad's lead as a detached "
     "headless Claude Code session", LEADS),
    ("reference/type-grants-worker-tools-and-board.md", "to the `claude` "
     "runner's `--tools`", RUNNER),
    # docs/
    ("docs/agent-guard.md", "launched the real `claude` it found on "
     "`PATH`", BINARY),
    ("docs/agent-guard.md", "`claude` (squad", BINARY),
    ("docs/agent-guard.md", "`claude` or `codex` through `agent_guard.which` "
     "before the run is claimed", BINARY),
    ("docs/skill-board.md", "stock `claude` or `codex` program, exactly as",
     RUNNER),
    ("docs/skill-board.md", "- Claude: `claude -p --model ID", RUNNER),
    ("docs/skill-board.md", "reported (Claude) or estimated from the "
     "registry price (Codex)", RUNNER),
    ("docs/skill-board.md", "goes on stdin for Claude too (`claude -p`",
     RUNNER),
    ("docs/agent-guard.md", "leads, the `claude` worker runner", BINARY),
    ("docs/agent-guard.md", "pm did not start the real claude", BINARY),
    ("docs/agent-guard.md", "`PM_CLAUDE_BIN=/nonexistent/claude`", BINARY),
    ("docs/hosts-checklist.md", "fails, or only works on Claude Code, is "
     "filed", CC),
    ("docs/hosts-checklist.md", "**Claude-only today** (the", FOUR),
    ("docs/hosts-checklist.md", "feature runs through the `claude` "
     "program, Claude Code's command-line", FOUR),
    ("docs/hosts-checklist.md", 'roadmap goal "No part needs Claude"',
     "the roadmap goal's name"),
    ("docs/hosts-checklist.md", "`trial-cli` on `claude`; none when",
     RUNNER),
    ("docs/hosts-checklist.md", "as the script says. Codex and Claude",
     CC),
    ("docs/hosts-checklist.md", "Task 1 also uses it when `claude`",
     RUNNER),
    ("docs/hosts-checklist.md", "Claude Code launches task 3", CC),
    ("docs/hosts-checklist.md", "task 1 on Opus with `--runner claude`",
     RUNNER),
    ("docs/hosts-checklist.md", "Claude Code's sub-agents share the PM's "
     "id", CC),
    ("docs/hosts-checklist.md", "Claude Code attaches the Agent tool's "
     "`output_file`", CC),
    ("docs/hosts-checklist.md", "a cost where the transcript carries one: "
     "`claude -p`", RUNNER),
    ("docs/hosts-checklist.md", "stream-json logs (the `claude` runner, "
     "squad leads)", RUNNER),
    ("docs/hosts-checklist.md", "because the assistant is Claude-only",
     ASSISTANT),
    ("docs/hosts-checklist.md", "starts the lead as a headless `claude -p`",
     LEADS),
    ("docs/hosts-checklist.md", "so it needs the `claude` CLI", LEADS),
    ("docs/hosts-checklist.md", "`claude` argv.", LEADS),
    ("docs/hosts-checklist.md", "starts the assistant as `claude -p`",
     ASSISTANT),
    ("docs/hosts-checklist.md", "on a machine without the `claude` CLI",
     ASSISTANT),
    ("docs/hosts-checklist.md", '"Failed: claude not found"', ASSISTANT),
    ("docs/hosts-checklist.md", "starts the product owner as `claude -p`",
     OWNER),
    ("docs/hosts-checklist.md", "The Claude Code column is a baseline", CC),
    ("docs/hosts-checklist.md", "| 11 | The cost of the runs |", RUNNER),
    ("docs/hosts-checklist.md", "| 19 | Squad leads |", LEADS),
    ("docs/hosts-checklist.md", "| 20 | The Ask the PM assistant |",
     ASSISTANT),
    ("docs/hosts-checklist.md", "| 21 | The product owner (Roadmap) |",
     OWNER),
    ("docs/hosts.md", None, "the hosts design page, host by host: Claude "
     "Code's own variables, pid, Agent tool and folders"),
    ("docs/insights-store.md", "spawn `claude -p` under the wrapper",
     ANALYST),
    ("docs/insights-store.md", "| no `claude` on PATH |", ANALYST),
    ("docs/insights-store.md", "(claude missing, a start error", ANALYST),
    ("docs/masking-contract.md", "`Claude-Session:` line", MASKING),
    ("docs/request-wait-spike.md", "(`claude --resume`, same session id",
     CC),
    ("docs/roadmap.md", "A headless `claude -p` session, started like the "
     "request assistant's", OWNER),
    ("docs/roadmap.md", "copied to `<tmp>/bin/claude`", OWNER),
    ("docs/routing.md", "runs it (`claude`, `codex`, `command`", RUNNER),
    ("docs/routing.md", "or `--runner claude` to run it headless", RUNNER),
    ("docs/routing.md", "There is one convention: in Claude Code", SEEDED),
    ("docs/routing.md", "pm worker launch --runner claude", RUNNER),
    ("docs/routing.md", "on `runner`, the model's own (`claude`, `codex`,",
     RUNNER),
    ("docs/routing.md", "not Claude Code (Opus under a Codex PM) runs "
     "headless", SEEDED),
    ("docs/routing.md", "claude`. `sandbox` is the model's", RUNNER),
    ("docs/routing.md", "The runner's program is the claude or codex "
     "program", RUNNER),
    ("reference/route-launch-plan.md", "(an Opus task outside Claude Code: "
     "`--runner claude`)", SEEDED),
    ("reference/card-route-chip.md", "`opus · Claude`", RUNNER),
    ("pmtool/static/card-route.js", 'claude: "Claude"', RUNNER),
    ("docs/squad-messages.md", "and this is a Claude Code",
     "an example message: the host's name comes from the session"),
    ("docs/squad-messages.md", "A lead is a headless `claude -p` session",
     LEADS),
    ("docs/squad-messages.md", "`claude --resume` needs)", LEADS),
    ("docs/squad-messages.md", "`claude --resume` finds a session only",
     LEADS),
    ("docs/squad-messages.md", "`claude` exits at once", LEADS),
    ("docs/squad-messages.md", "(no `claude`, `ps` failing", LEADS),
    ("docs/squad-types.md", "the `claude` runner's own command line takes "
     "them", RUNNER),
    ("docs/squad-types.md", "That `claude --tools` really limits", LEADS),
    ("docs/squad-types.md", "tools is checked against claude's documented "
     "flags", LEADS),
    ("docs/squad-types.md", "that `claude --tools` really limits and adds "
     "tools, is not verified", LEADS),
    ("docs/storage.md", "(inside Claude Code's folder)", CC),
    ("docs/storage.md", "`claude`, `codex`,", RUNNER),
    ("docs/design/pass-2.md", "Added by a worker in Claude Code just now",
     "an example line: the host's name comes from the entry"),
    ("docs/kb/design.md", "(a Claude Code", CC),
    ("docs/plugins/authoring.md", "(in Claude Code, prefix it with `!`)",
     CC),
    ("docs/plugins/design.md", "**Claude-Code-style `hooks.json` files",
     CC),
    ("docs/plugins/design.md", "Running `pm` through Claude Code (even "
     "with `!`)", CC),
    ("docs/plugins/design.md", "## 12. Claude-Code-style `hooks.json` "
     "bridge", CC),
    ("docs/plugins/design.md", "written in the Claude Code `hooks.json`",
     CC),
    ("docs/plugins/design.md", "Other Claude Code event names", CC),
    ("docs/plugins/design.md", "**Exit codes** as in Claude Code", CC),
    ("docs/paper/harness-within-a-harness.md", None, RECORD),
    ("docs/paper/notes/evidence.md", None, RECORD),
    ("docs/paper/notes/prior-work.md", None, RECORD),
    ("docs/paper/notes/review.md", None, RECORD),
    ("docs/paper/notes/verification.md", None, RECORD),
    ("docs/spikes/squad-types.md", None, RECORD),
    ("docs/spikes/mixed-model-routing.md", None, RECORD),
    ("docs/spikes/skill-board.md", "existing *claude* or *codex* login", RUNNER),
    ("docs/spikes/skill-board.md", "headless Claude profile", RUNNER),
    ("docs/spikes/skill-schedules.md", "Claude remaining-budget flag, Codex "
     "captured estimate", RUNNER),
    ("docs/spikes/skill-board.md", "its runner is Claude-only", ASSISTANT),
    ("docs/spikes/skill-board.md", "Reuse the worker Claude stream profile", RUNNER),
    ("docs/spikes/skill-board.md", "Parse the latest cumulative Claude result",
     RUNNER),
    ("docs/spikes/skill-board.md", "For bounded Claude runs", RUNNER),
    ("docs/spikes/skill-board.md", "Priced is true for the Claude runner", RUNNER),
    ("docs/spikes/skill-board.md", "Run one Claude model and one Codex model",
     RUNNER),
    ("docs/spikes/skill-schedules.md", "Claude remaining-budget flag",
     "the scheduling design describes each runner's own cost source"),
    ("docs/spikes/tech-stack.md", None, RECORD),
    ("docs/squad-live-dogfood.md", None, RECORD),
    ("docs/squad-skill-dry-run.md", None, RECORD),
    ("docs/squads-spike.md", None, RECORD),
    # The board
    ("pmtool/static/settings-home.js", "migrate move skillpm servicepm "
     "claude", "a search word for the old home ~/.claude/pm"),
    ("pmtool/static/settings-model-build.js", "In Claude Code, a model with "
     "the agent runner needs none", SEEDED),
    # pmtool/ strings: help, errors, refusals, prompts
    ("pmtool/assistant.py", "Couldn't start the assistant: it runs through "
     "Claude Code's claude command", ASSISTANT),
    ("pmtool/assistant.py", "claude not found", ASSISTANT),
    ("pmtool/assistant.py", "refusing to pass %r to claude", ASSISTANT),
    ("pmtool/hosts.py", "Claude Code", DISPLAY),
    ("pmtool/insights_ask_run.py", "it runs through Claude Code's claude "
     "command", ANALYST),
    ("pmtool/insights_ask_run.py", "refusing to pass %r to claude",
     ANALYST),
    ("pmtool/insights_run.py", "it runs through Claude Code's claude "
     "command", ANALYST),
    ("pmtool/insights_run.py", "refusing to pass %r to claude", ANALYST),
    ("pmtool/model_cli.py", "how workers run it: agent (the host's own "
     "sub-agent tool), claude", RUNNER),
    ("pmtool/model_cli.py", "In Claude Code a model with the agent runner "
     "needs none", SEEDED),
    ("pmtool/model_registry.py", "Claude Code", DISPLAY),
    ("pmtool/roadmap_run.py", "Couldn't start the product owner: it runs "
     "through Claude Code's claude command", OWNER),
    ("pmtool/routing.py", "pm worker launch needs --runner claude", RUNNER),
    ("pmtool/routing.py", "own sub-agent: pm worker launch runs it headless",
     RUNNER),
    ("skills/pm/SKILL.md", "| `pm worker launch SLUG [--model NAME] "
     "[--runner claude", RUNNER),
    ("skills/pm/SKILL.md", "`--runner claude` is Opus outside", RUNNER),
    ("pmtool/squad_actions.py", "claude executable", LEADS),
    ("pmtool/squad_actions.py", "The claude command is not installed on "
     "this computer", LEADS),
    ("pmtool/squad_runtime.py", "In Claude Code pass it as the Agent tool's "
     "model", LEADS),
    ("pmtool/squad_runtime.py", "start a squad lead as a headless claude (or "
     "codex) session", TWO_LEADS),
    ("pmtool/squad_runtime.py", "print the lead's argv (claude, or codex "
     "with", TWO_LEADS),
    ("pmtool/squad_runtime.py", "--max-minutes is a Codex lead's time limit,"
     " and %s runs on Claude Code", TWO_LEADS),
    ("pmtool/squad_lead_codex.py", "Claude Code", DISPLAY),
    ("pmtool/squad_lead_codex.py", "a squad lead runs only on Claude Code or "
     "Codex's own codex exec", TWO_LEADS),
    ("pmtool/squad_runtime.py", "Your claude -p session ends when your turn "
     "ends", LEADS),
    ("pmtool/squad_runtime.py", "claude executable %r not found", LEADS),
    ("pmtool/squad_runtime.py", "refusing to pass %r to claude", LEADS),
    ("pmtool/worker_cli.py", "(summary for claude and", RUNNER),
    ("pmtool/worker_runtime.py", "pass --runner claude to run it headless "
     "through the claude program", RUNNER),
    ("pmtool/codex_sandbox.py", "between it and the rest of your machine, "
     "as for a Claude", CODEX_LIKE_CLAUDE),
    ("pmtool/static/settings-model-codex.js", "between it and the rest of "
     "your machine, as for a Claude", CODEX_LIKE_CLAUDE),
    ("README_AGENTS.md", "- `codex`: `codex exec [--model <model_id>] --cd",
     CODEX_LIKE_CLAUDE),
]

HOW = ("say \"host\" (or name Claude Code, Codex and Antigravity) if it "
       "works on any host; if it really needs Claude Code or the claude "
       "program today, say so plainly and add (file, anchor, reason) to "
       "ALLOWED in tests/test_host_neutral_wording.py")


def covered(hit, entry):
    f, anchor, _ = entry
    return f == hit[0] and (anchor is None or anchor in hit[2])


class HostNeutralWording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hits = scan.hits()

    def test_every_place_that_says_claude_is_allowed(self):
        bad = ["%s:%d: %s" % (f, n, " ".join(text.split())[:160])
               for f, n, text in self.hits
               if not any(covered((f, n, text), e) for e in ALLOWED)]
        self.assertEqual(bad, [], "user-facing text says Claude where it "
                         "may mean the host: %s.\n%s" % (HOW, "\n".join(bad)))

    def test_every_entry_still_matches(self):
        stale = [e for e in ALLOWED
                 if not any(covered(h, e) for h in self.hits)]
        self.assertEqual(stale, [], "entries in ALLOWED that match nothing "
                         "any more (the text changed or is host-neutral "
                         "now): remove or update them")

    def test_every_entry_has_a_reason(self):
        for f, anchor, reason in ALLOWED:
            self.assertTrue(os.path.isfile(os.path.join(scan.ROOT, f)), f)
            self.assertTrue(reason and reason.strip(), (f, anchor))
            if anchor is None:      # whole files: docs pages only
                self.assertTrue(f.startswith("docs/"), f)

    def test_the_scan_sees_each_kind_of_source(self):
        files = {h[0] for h in self.hits}
        for f in ("skills/pm/SKILL.md", "README.md", "README_AGENTS.md",
                  "reference/squad-commands.md", "docs/routing.md",
                  "pmtool/static/settings-home.js",
                  "pmtool/squad_runtime.py"):
            self.assertIn(f, files)
        self.assertFalse(any(f.startswith("docs/qa/") for f in files))


class HostWordingScanRules(unittest.TestCase):
    """What counts as saying the word."""

    def test_names_that_cannot_change_are_left_out(self):
        for text in ("set CLAUDECODE or CLAUDE_CODE_SESSION_ID here",
                     "links ~/.claude/skills/pm and more",
                     "pass --host claude-code to see it",
                     "the repo folder claude-pm stays",
                     "runs on claude-opus-5-5 today",
                     "reason no_claude when missing",
                     "run ./install.sh --claude for it",
                     "PM_CLAUDE_BIN names it, see CLAUDE.md"):
            self.assertFalse(scan.says_claude(text), text)

    def test_the_word_in_any_case_is_found(self):
        for text in ("open Claude Code in a repo", "the claude program",
                     "CLAUDE does it", "a Claude-only feature"):
            self.assertTrue(scan.says_claude(text), text)

    def test_claude_code_next_to_the_other_two_names_all_three(self):
        self.assertFalse(scan.says_claude(
            "works in Claude Code, Codex and Antigravity"))
        self.assertFalse(scan.says_claude(
            "works in Claude Code,", "works in Claude Code, Codex and "
            "Antigravity"))
        self.assertTrue(scan.says_claude("works in Claude Code and Codex"))
        self.assertTrue(scan.says_claude(
            "Claude Code, Codex, Antigravity, through claude -p"))

    def test_a_new_unlisted_place_fails_with_what_to_do(self):
        hit = ("README.md", 1, "Open Claude Code and type /pm")
        self.assertFalse(any(covered(hit, e) for e in ALLOWED))
        self.assertIn("ALLOWED in tests/test_host_neutral_wording.py", HOW)


if __name__ == "__main__":
    unittest.main()
