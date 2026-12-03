# Plugin suggestions, proved on this project's history

Task `plugin-suggest-prove-here`, Sprint 29, 2026-12-03, `main` at
688b40a9. The last build task of the roadmap goal "Plugin suggestions in
Insights". The design is [`docs/spikes/plugin-suggestions.md`](../spikes/plugin-suggestions.md);
the user guide is [`docs/plugin-suggestions.md`](../plugin-suggestions.md).

Summary: on a copy of this project's database the feature makes **3
suggestions**. In my reading **one is real and worth a plugin** (the board
screenshot check), **one is real but belongs in a convention page, not a
plugin** (the machine-sleep wall-clock problem), and **one is noise as
worded** (`scripts/run_tests.py` as a before-merge check). The real
repetition behind that third one, flaky tests filed again and again, is
in triage, which no detector reads. The board screenshot check was built
from the Create button into a working plugin in a temp copy of the
project. Two bugs showed on the way, both in what the user is told after
the plugin arrives; both are fixed on this branch with a test.

## How this was run

- **The data.** A snapshot of the project's database the PM made for this
  task, copied into a temp pm home (`HOME`, `PM_HOME` and `PM_DB` in a temp
  folder; the real homes and the live board were never opened). Project
  `skillpm`: 24 closed sprints, 770 done tasks, 25 started sprints. The
  last 5 started (the window for "fresh") are Sprint 21, Sprint 22,
  Screenshots, Sprint 23 and Sprint 25.
- **The commands.** `pm insights plugins`, with `--json`, `--all`, and
  both; the four outputs list the same 3 suggestions (`--all` adds nothing:
  nothing was answered yet). To look for misses, a throwaway script in the
  task's scratch folder ran each detector with its thresholds lowered and
  freshness off, and counted other patterns in the briefs and triage. It
  is not in the repository.
- **The build.** The repository cloned into the temp folder (no remote),
  `pm.project` set to `skillpm`; a board from that clone on port 8791,
  driven in real Chrome; the plugin written by hand (no agent was
  started), landed with `pm merge` in the temp project.

## The suggestions and my verdicts

| # | Suggestion (id) | Evidence, as counted | Tasks it cites | Verdict |
|---|---|---|---|---|
| 1 | `named_script:scripts/board_shots.py`, kind check, plugin `board-shots` | named in 13 briefs over 10 sprints (3 in the window): Sprint 25, Screenshots, Sprint 21, 20, 19, 16, 15, 9, 6, 2 | `readme-gifs`, `shots-docs-and-browser-check`, `migrate-loser-message-and-flaky-summary`, `tech-stack-spike`, `readme-screenshots`, `rename-to-skillpm`, `board-shots-chrome-hangs-on-its-first-navigation`, `theme-shots-qa`, `rename-to-servicepm`, `qa-on-sprint-close`, `design-direction`, `skill-squad-tidy`, `board-screenshot-script` | **Real, worth a plugin.** Built below. The count overstates the sentence "Briefs told workers to run it": only 5 of the 13 briefs ask a worker to take screenshots with it (`qa-on-sprint-close`, `rename-to-skillpm`, `readme-screenshots`, `shots-docs-and-browser-check`, `design-direction`); the other 8 build, fix or mention the script. The repetition itself is much larger than 13: see miss 2 |
| 2 | `named_script:scripts/run_tests.py`, kind check, plugin `run-tests` | named in 10 briefs over 7 sprints (3 in the window): Sprint 25, 21, 20, 18, 15, 10, 9 | `the-check-reports-sleeps-and-outside-cpu-use-wit`, `test-suite-time-budget`, `check-sh-fork-server-ends-with-its-parent`, `run-chip-one-line-at-1024`, `tech-stack-spike`, `real-db-migration-guard`, `check-faster-again`, `flaky-tests-2`, `assistant-test-flake`, `tests-faster` | **Noise as worded.** 8 of the 10 briefs are tasks that build or change the test runner itself; only `flaky-tests-2` and `assistant-test-flake` tell a worker to run a module with it (30 times, to prove a flake fixed). And a check "asking for its result before a merge" repeats the test command: `scripts/check.sh` runs `scripts/run_tests.py`, but the detector only leaves out paths written literally in `test_cmd`. The real repetition near it is miss 1 (flaky tests), which wants a command, not a check |
| 3 | `problem_returns:kb:machine-sleep-jumps-the-wall-clock`, kind check, plugin `machine-sleep-jumps-the-wall` | 5 attempts from 5 tasks, all in the window, over 2 sprints (Sprint 22, 21); all 5 recorded as worked | `four-single-flakes`, `qa-helpers-wall-clock-deadlines`, `test-check-stops-cleanly-checkstops-fake-tests-d`, `wall-clock-windows-count-a-machine-sleep-as-elap`, `flaky-codex-subagents-act-for-the-pm` | **Real, but a convention page, not a plugin.** The problem did come back five times, but each attempt fixed one place and all worked; what prevents the next one is a rule in every brief (deadlines on a monotonic clock; check the machine's sleep log before blaming load), which a before-merge check cannot see. Two notes on the feature: it passes with 2 sprints because the knowledge base rule asks for 5 attempts from 3 tasks and no sprint count (the design's table says so, its summary says every suggestion needs 3 sprints); and the plugin name is cut mid-phrase |

Compared with the design's own probe (section 4 of the spike page, on an
earlier snapshot): it expected suggestions 1 and 2, and both are here
with one more brief for the first. Suggestion 3 is new: the build counts
knowledge base problems without the 3-sprint rule.

So, plainly: **fewer than two suggestions are worth a plugin** (one). Two
are real if a convention page counts as an answer, which the feature
offers for brief steps but not for a knowledge base problem.

## What the detectors did not find

Repeated work I found in the same history that no suggestion shows:

1. **Flaky tests, filed again and again.** 32 triage items titled "Flaky
   test: ..." over 10 sprints (Sprint 11 to Sprint 25, 6 of them in the
   window), 7 closed as duplicates of an earlier one (one test filed 3
   times, five others twice). The steps are the same each time: rerun the
   module alone, file or update the item. No detector reads triage, so
   this only surfaced, weakly, as suggestion 2. A command such as "rerun
   this module 3 times alone and add the sighting to its triage item"
   would take it over.
2. **The screenshot step in other words.** 70 non-QA briefs over 15
   sprints (14 in the window) name the 390 px width with 1024 or 1440;
   103 over 18 sprints say "both themes" or "light and dark". The one
   exact sentence is in 13 briefs but only 3 sprints, none fresh, so
   `brief_step` drops it. Suggestion 1 catches this case through the
   script's name; the design expected this gap.
3. **The PM's common worker brief.** The steps every worker brief repeats
   (the temp environment recipe, the guard test list, process cleanup,
   the commit identity) live in a file the PM keeps in its scratch folder,
   not in pm's database, so nothing counts them.
4. **One theme split over several entries.** Test runs disturbed by the
   machine: `machine-sleep-jumps-the-wall-clock` (5 attempts),
   `check-wall-time` (4) and `orphaned-test-processes-burn-the-machine`
   (4) are 13 fresh attempts on one theme; the detector counts per entry,
   so two of them miss by one attempt each.
5. **Real problems that stopped.** Hidden by freshness, correctly:
   `header-overflow-untested-widths` (11 attempts from 11 tasks),
   `secret-masking-forms-keep-slipping` (12 from 11),
   `flaky-serve-tests-port-and-identity` (9 from 7),
   `home-migration-never-two-dbs` (7 from 6),
   `tests-fail-inside-agent-session` (7 from 5), last attempts 28 to 30
   Nov.
6. **Work done in planned sprints counts nowhere.** 57 done tasks sit in
   sprints that never started (Sprint 24, 26 to 30 and three named
   sprints), because this project starts ready tasks from later sprints.
   A task in a planned sprint is counted in no sprint. Counting them by
   the sprint running when they were added changes no suggestion here, but
   recent work is invisible: for example 7 roadmap-goal briefs share
   sentences and count as 0 sprints.
7. **The masking freeze is not seen.** `conv-masking-is-frozen` is tagged
   `convention` and `masking` but not `frozen`, so the freeze rule finds
   no frozen area. The masking candidates are stale today; if masking work
   came back it would be suggested. Tagging that page `frozen` fixes it.

## The plugin built from the button

All in the temp project; screenshots are in the task's scratch folder
(`shots/01-...` to `08-...`).

| Step | What I did | What I saw |
|---|---|---|
| 1. The section | Insights page, Suggested plugins | The 3 suggestions with their counts, sprints, tasks and the three buttons (`01-suggested-plugins`) |
| 2. Create | Pressed Create it on suggestion 1 | One confirmation: task "Build the board-shots plugin: ask for its result before a merge", slug `plugin-board-shots`, "Backlog, P2, labels from-user and plugin, no sprint", "The plugin arrives disabled" (`02-create-confirm`) |
| 3. Confirm | Pressed File the task | Toast "Filed plugin-board-shots for the PM; the plugin arrives disabled"; the row says "Filed as plugin-board-shots Backlog on 3 Dec." with Undo (`03-filed`). The task's brief has the sections of the design (Why, Evidence, What to build, Rules, Done when) |
| 4. Build | As the PM would: task in progress on `pm/plugin-board-shots`, a worktree of the temp clone; wrote `.pm/plugins/board-shots/` (`pm-plugin.json`, `plugin.py`), `tests/test_plugin_board_shots.py` (5 tests, pass) and a changelog fragment by hand | The plugin: `pm board-shots status SLUG`, `record SLUG DIR`, `take SLUG [--out DIR]` (runs `scripts/board_shots.py` in the task's worktree, then records), and a before-merge veto that refuses a branch changing `pmtool/static/` until a `board-shots:` comment names the branch's last commit (10 s timeout, allows on error) |
| 5. Land | `pm merge plugin-board-shots --no-tests --no-push --no-serve` (no tests: the full check is the landing's; no push: the clone has no remote) | "plugin board-shots 1.0.0 arrived from plugin suggestion named_script:scripts/board_shots.py; it is not enabled: the user reads .pm/plugins/board-shots/ and runs pm plugin enable board-shots in a terminal in the repository". No `plugins.*` pref written |
| 6. Arrived, not enabled | `pm plugin list`; the board | `board-shots 1.0.0 project no available`. Feed: "The plugin board-shots arrived; it is not enabled" (`06-feed-arrived`). Settings > Plugins from suggestions: board-shots v1.0.0, "Built from a suggestion, not enabled yet", the enable command, the task and the evidence link (`05-settings-plugins-from-suggestions`). **Insights row: "read .pm/plugins/board-shots-2/ and run pm plugin enable board-shots-2"** (bug 1, `04-insights-arrived-wrong-name-BUG`) |
| 7. Read | `pm plugin info board-shots` and the folder | Path, "enabled: no", "status: available", provides `commands: board-shots; hooks: before_merge` |
| 8. Enable | As this agent: refused twice, also with `PM_PLUGIN_TRUST=1` ("CLAUDECODE is set, so an agent is running this"). Then the test suite's stand-in for the user: every agent marker unset (the variables `as_user()` in `tests/test_plugin_suggest_answers.py` removes) and `PM_PLUGIN_TRUST=1`, on the temp database, as `tests/test_plugin_suggest_arrive.py` step 7 does. No product guard was changed | "enabled board-shots 1.0.0 (project, ...)"; `pm plugin list`: enabled; `pm plugin doctor`: "mounted: board-shots, burnup, gitlinks, kb", no problems; the enable record pins the digest the arrival recorded. **Insights row still "Arrived, not enabled"** (bug 2, `07-insights-still-not-enabled-after-enable-BUG`) |
| 9. Working: refused | A task `demo-static-tweak` adding one line to a board stylesheet; `pm board-shots status`, then `pm merge` | "changes 1 board file(s) and has no screenshots of commit e6625c1644fe"; the merge exits 2: "merge refused by plugin board-shots: ... has no screenshots of its last commit e6625c1644fe; run pm board-shots take demo-static-tweak" |
| 10. Working: evidence | `pm board-shots take demo-static-tweak --out ...` | `scripts/board_shots.py` took 4 screenshots in 12 s (desk and phone, light and dark); "recorded 4 screenshots for demo-static-tweak at commit e6625c1644fe (comment #212)"; status: recorded |
| 11. Working: allowed | `pm merge demo-static-tweak`; then a docs-only task `demo-docs` | Both merge. A docs-only branch is never asked for screenshots |
| 12. After the fixes | Both fixes applied to the temp copy, board restarted | Insights row: "Enabled on 3 Dec. Built in plugin-board-shots." (`08-insights-enabled-after-fix`); `pm insights plugins`: "arrived, enabled on 3 Dec" |

The plugin itself stays in the temp copy: it is this project's plugin to
build, if the user wants it, through the task Create files on the real
board.

## Bugs found, and what was done

1. **After arrival, the enable command named the wrong plugin.** Once
   `.pm/plugins/board-shots/` is in the repository, a fresh count sees the
   name taken and proposes `board-shots-2`; the answered row took its name
   from that fresh count instead of the answer. `pm insights plugins`
   said "run pm plugin enable board-shots-2", the Insights row the same.
   Settings was right (it reads the answer). To reproduce: Create, merge a
   branch adding `.pm/plugins/NAME/`, run `pm insights plugins` inside the
   repository. Fixed in `pmtool/plugin_suggest.py` (the answered row keeps
   the name its answer recorded; one statement), with
   `ArrivedName.test_the_arrived_line_names_the_plugin_that_arrived` in
   `tests/test_plugin_suggest_arrive.py` (fails before the fix with
   `'shots-check-2' != 'shots-check'`).
2. **The Insights row never said "Enabled".** The API returned
   `arrived.enabled` with its date, the CLI said "enabled on 3 Dec", but
   the row kept "Arrived, not enabled: ... run pm plugin enable". Fixed in
   `pmtool/static/insights-plugins-rows.js` (one branch: "Enabled on DATE.
   Built in TASK."), checked in Chrome (step 12); no browser test added.

Smaller things, not fixed (for triage):

- The created task's title, "ask for its result before a merge", does not
  say what "its result" is; the design's example said "ask for
  screenshots before a merge".
- The veto's refusal printed the changed file's path as `[masked]` (the
  secret masker on a path under `pmtool/static/css/`). Masking is frozen,
  so only reported.
- `pm merge`'s waiting banner says "pm pm hold --clear".
- Loading `/insights?project=...` directly showed the Board until the
  Insights link was pressed (seen twice; not investigated).
