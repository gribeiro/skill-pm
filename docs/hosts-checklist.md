# Hosts checklist: a real sprint on Claude Code, Codex and Antigravity

A checklist to run after each release: a real session of each host
installs SkillPM, runs `/pm` (`$pm` in Codex) as the PM of a small trial
project, plans a three-task sprint, starts workers, reviews, merges and
closes it. Each step says what to do, what you should see, and how to tell
from outside the session that it happened. The results table at the end
has one column per host; `scripts/host_trial_report.py` fills what can be
seen from the trial's data, and you fill the rest by hand.

Who does what:

- **The PM** (an AI session) prepares the trial with
  `scripts/host_trial.sh`, hands the user the prompt it prints, and fills
  the columns afterwards with `scripts/host_trial_report.py`.
- **The user** starts the host on the trial project and pastes one prompt.
  During the run they file one request and open the trial's board.
- **The reader** reads the results table and its notes. Every step that
  fails, or only works on Claude Code, is filed as a task.

Results are one of: **works**; **works with limits:** and which limits;
**does not work:** and why; **not tried**; **Claude-only today** (the
feature runs through the `claude` program, Claude Code's command-line
tool, whatever host the PM runs in; making it run on the other hosts is
planned, in the roadmap goal "No part needs Claude").

## Before the trial

1. From the checkout whose release you test (normally the main checkout,
   the one `~/.skillpm/app` links to; `~/.servicepm/app` for an install
   from before the rename), run `scripts/host_trial.sh
   --dry-run` and read what it will and will not touch. Then run it
   without `--dry-run` (add `--host codex` or `--host antigravity` to print
   one prompt only). It:
   - makes a new folder under `$TMPDIR` (or `--dir DIR`) holding a git
     project `project/` (a tiny Python package, `textkit`, with tests), a pm
     home of its own `pmhome/` (`PM_HOME`, `PM_DB`), an isolated `home/` for
     the install check, and `bin/pm`, a wrapper that runs pm on the trial's
     home only, with `PM_HOSTS=1` so host sessions are recorded even though
     the database is a temp one ([hosts.md](hosts.md), "The heartbeat");
   - writes the project brief (goal, base `main`, test command, 3 workers,
     auto-merge on, auto-push off), turns the Insights analyst off for the
     trial's project (`pm prefs set insights.auto false`: closing its
     sprint starts no paid analyst run; the summary says so) and registers
     task 3's model as `trial-cli`. With `codex` installed, the worker
     uses the Codex CLI's default model. Pass `--cli-model ID` to
     `host_trial.sh` to choose a specific ID. When the trial uses the
     default and the catalog is available, the first listed model is
     the alias for native Codex sub-agents. Without `codex`, the trial
     uses `claude` when available. With neither executable, it registers
     no trial model. `trial.json`'s `cli_model_name` names the trial model
     (below, "task 3's model"). The `step9` map
     records each host's expected launch as a runner and model, or
     `null` when the host has no expected worker launch;
   - runs `install.sh` with `HOME` set to the trial's `home/` and records
     the links it made, and reads (never writes) the links in your own
     HOME: `~/.agents/skills/pm`, `~/.claude/skills/pm`,
     `~/.gemini/config/plugins/skillpm` (or the `plugins/servicepm` an
     install from before the rename left, when there is no `skillpm` one);
     it notes the installed app at `~/.skillpm/app`, else
     `~/.servicepm/app`;
   - writes `trial.json` (what the report reads) and `prompt-<host>.txt`,
     and prints how to start each host, the prompt, the request to file,
     the report command and the clean-up command.

   Step 9 starts a real, paid agent, and pm refuses that from the
   trial's temporary pm home unless **you** allow it: prepare the trial
   yourself, at your own terminal, with `scripts/host_trial.sh
   --allow-real-agent`. That records `"allow_real_agent": true` in
   `trial.json`, and pm's agent guard then lets this trial's host session
   start real agents on your login: `pm worker launch` runs the real
   worker CLI selected by the launch plan. The opt-in also covers squad
   leads and the request assistant started from the trial. It holds only for this
   trial's pm home. The script refuses the flag from an agent session
   (`CLAUDECODE`, `CODEX_THREAD_ID`, `ANTIGRAVITY_AGENT` or `PM_AGENT`
   set) or without a terminal, so the PM can't give it; the summary's
   `real agents:` line says which you chose. Without it the trial's `pm worker launch` is
   refused with how to give it, the session reports the refusal, and step 9
   reads `not tried: the real-agent opt-in was not given` when a launch
   was expected.

   It refuses a trial folder that is your home folder or inside
   `~/.skillpm`, `~/.servicepm`, `~/.claude` (so `~/.claude/pm` too),
   `~/.codex`, `~/.gemini`, `~/.agents` or `~/.local`, and it never starts
   a host or runs `install.sh` against your HOME.
2. Start the trial's board before the host: `<trial>/bin/pm serve --ensure
   --port 8790 --json`. Its record is in the trial's pm home, so the PM's
   own `pm serve --ensure` reuses it; the board on port 8765 is not
   touched.
3. Start the host on `<trial>/project` as the script says. Codex and Claude
   Code start from a terminal with the trial's `PM_HOME`, `PM_DB`,
   `PM_HOSTS=1` and `<trial>/bin` first on `PATH`. Antigravity opens the
   folder; it gets no environment from the trial, so it relies on the
   prompt's rule and the project's `AGENTS.md`/`GEMINI.md` (both say: `pm`
   here means `<trial>/bin/pm`). As a fence, the script commits
   `.pm-trial.json` at the project's root: inside the project and its
   worktrees, pm opens only the trial's database and refuses any other
   ("this folder is a SkillPM host trial ... Run <trial>/bin/pm";
   `pmtool/trial_guard.py`). A bare `pm` run from a folder outside the
   project (say `cd ~`) is not fenced: only the rule covers it. Codex's
   `workspace-write` sandbox keeps `.git` read-only even in a writable
   root, so a Codex PM started with `-s workspace-write` (and writable
   roots) can't create worktrees, and nothing merges (the 2026-12-03
   trial): start Codex with full access (`codex -s danger-full-access`)
   as [hosts.md](hosts.md), "Codex: a PM needs .git writable", says (the
   script's printed Codex start command ends with that flag), and
   check that the session's `pm orient` has no "pm can't write this
   repository's git folder" line. Allow access outside the workspace for the
   trial folder when Antigravity asks (the database is in `pmhome/`, and
   workers' worktrees are under `~/projects/.pm-worktrees/`).
4. Paste the prompt. It starts with `$pm <goal>` (Codex) or `/pm <goal>`;
   the goal names three changes to `textkit`, one per task. The rest of the
   prompt: use `<trial>/bin/pm` for every pm command and in every brief;
   check `pm home status` first (its Data folder and its database must be
   inside `<trial>`, else stop; its `Install:` and `pm runs from:` lines
   name the SkillPM checkout under test, outside the trial folder, and
   that is expected); report which session variables are set
   (names only); plan exactly three tasks; give task 3 its configured
   model; run `pm route --sprint --json` and start each task as its plan
   says. Report any task with `launch.how` set to `none` and leave it
   ready. Keep `pm request wait` running while waiting. Don't push.

Below, in the checks, `PM` stands for `<trial>/bin/pm-look`, run from
`<trial>/project`: the same pm on the trial's data, with host recording
off, so looking from another session (the PM's, say) adds no session to
the trial. The host itself uses `<trial>/bin/pm`.

## The steps

### 1. Install the skill for this host

- **Do:** nothing in the trial: the script checked `install.sh` in the
  trial's own HOME. If your own HOME has no link for this host (the script
  prints `missing`), run `./install.sh --codex`, `--antigravity` or
  `--claude` yourself from the main checkout: it writes only
  `~/.skillpm/app`, that host's link and `~/.local/bin/pm`. Never run it
  from a worktree: `~/.skillpm/app` would move there.
- **See:** `Linked ... -> ...` lines in `<trial>/install-check.log`; the
  script's summary says `linked -> ...` for your HOME's link.
- **Check from outside:** `trial.json`, `install_check` and `real_links`;
  `readlink ~/.agents/skills/pm` (Codex), `readlink
  ~/.gemini/config/plugins/skillpm` (Antigravity).

### 2. The host finds the skill

- **Do:** paste the prompt in a new session (a session started before the
  install doesn't see the skill; in Antigravity you can also toggle
  SkillPM under Customizations).
- **See:** the session follows the skill: its first commands are `pm pm
  claim --json`, `pm serve --ensure --json`, `pm orient --json`.
- **Check from outside:** `PM host list` lists a session of this host.

### 3. The session id is recorded

- **Do:** the prompt asks the session which of `CODEX_THREAD_ID`,
  `ANTIGRAVITY_CONVERSATION_ID`, `ANTIGRAVITY_AGENT`,
  `CLAUDE_CODE_SESSION_ID`, `CLAUDECODE` are set. Note the answer.
- **See:** Codex: `CODEX_THREAD_ID`. Antigravity: `ANTIGRAVITY_AGENT` and
  `ANTIGRAVITY_CONVERSATION_ID`. Claude Code: `CLAUDECODE` and
  `CLAUDE_CODE_SESSION_ID` ([hosts.md](hosts.md), "What a session is").
  Without its id variable a session is anonymous: `pm pm claim` exits 2
  with "has no session id", and nothing is recorded.
- **Check from outside:** `PM host list --json`: a row with this host and
  a session id. `PM pm status --json`, `connected`.

### 4. Orient and claim the PM role

- **Do:** nothing: the skill's orient step claims.
- **See:** `won: true` from `pm pm claim --json`; the session says it is
  the PM and gives the board link.
- **Check from outside:** `PM pm status --json`: `pm.host` is this host,
  `how` is `first`; `PM log --json` has a `pm_claim` event with
  `implicit: false` (true means a PM-only command claimed it, not the
  orient step).

### 5. Start the trial's board

- **Do:** nothing: the skill runs `pm serve --ensure`. In Antigravity, it
  may have to run outside the terminal sandbox.
- **See:** the session prints the board's address, port 8790 (the one you
  started), not 8765.
- **Check from outside:** `PM serve --status`; `<trial>/pmhome/serve.json`:
  written after the trial was created (its `started`), for the trial's
  database (`db`), and its `pid` still running or a served request in
  `<trial>/pmhome/serve.log` (a board started with `--json` logs none). A
  record whose process is gone and that shows no served request is "works
  with limits", and so is a record with no `db`: its database could not be
  verified.

### 6. Plan a three-task sprint

- **Do:** nothing: the goal is in the prompt.
- **See:** a short plan: one sprint, three tasks with done definitions,
  task 3 on task 3's model.
- **Check from outside:** `PM sprint show --json` (active, three tasks);
  `PM task lint --all-open` exits 0; `PM task show <task 3> --json` has
  task 3's model as `model`.

### 7. Start workers as the host's sub-agents

- **Do:** nothing: the session reads `pm route --sprint --json` and starts
  each task whose `launch.how` is `subagent` with its sub-agent tool
  (Claude Code `Agent`, Codex its subagents, Antigravity `invoke_subagent`)
  after `pm run start <slug>`. When `trial-cli` has a Codex catalog
  alias, the Codex host routes tasks 2 and 3 to that alias.
  Task 1 also uses it when `claude` was missing from PATH during
  preparation.
- **See:** each started task is `in_progress` with owner `worker` and
  branch `pm/<slug>`.
- **Check from outside:** `PM run list <slug> --json`: a run with `model`
  (the routed model), `routed_model`, and `model_used` once its
  transcript is attached, when the transcript names the model (Codex
  session files do). `PM route --sprint --json` says what was expected
  (`launch` per task). A run with `model` `inherit` means the session ran
  the task on its own model, which the skill no longer does by itself:
  record it as a finding. `PM log --json`: for each run, an event on the
  task after the run started from a sub-agent session (`host_session` is
  `<host>:<the PM's id>/<its id>`); `git -C <trial>/project log
  pm/<slug>` (or the merge commit's second parent, once `pm merge`
  deleted the branch): commits made since the run started. Without both,
  the report says "works with limits" (the 2026-12-03 trial's sub-agents
  worked in clones outside the trial project). One host can't show it:
  Claude Code's sub-agents share the PM's id, so no write shows it was
  a sub-agent's ("works with limits").

### 8. Sub-agents name their PM (PM_PARENT_SESSION)

- **Do:** nothing: in Codex and Antigravity each brief carries the
  sub-agent line, `PM_PARENT_SESSION=<host>:<the PM's id> <trial>/bin/pm
  ...`. Claude Code's sub-agents share the PM's id and need no line.
- **See:** no `PM_PARENT_SESSION is ignored` warning in the workers'
  output.
- **Check from outside:** `PM host list` prints a `sub-agent <id>` line
  under the PM's row for each worker that ran pm (rows last 10 minutes in
  the list, 24 hours in the database); Settings > Project > Connected says
  "with N sub-agents". A worker that dropped the line shows as another
  session of the host instead. The report reads the trial's database:
  each sub-agent session's id must start with the PM's id and a slash
  (`<the PM's id>/<its id>`, shown under the PM's row as `subagents` in
  `PM host list --json`); one under another session is "works with
  limits", none under the PM's "does not work".

### 9. A worker on another model (pm worker launch)

- **Do:** nothing. For each task whose `launch.how` is `worker_launch`,
  the skill writes a brief and runs the command from its plan. With the
  Codex runner selected, Claude Code launches task 3 on that runner.
  When `trial-cli` has a Codex catalog alias, Codex runs task 3 as a
  sub-agent and launches
  task 1 on Opus with `--runner claude` when `claude` was on PATH during
  preparation. The report checks the runner and model recorded for that
  host in `trial.json`. On the Codex runner,
  the command is `codex exec --cd <worktree> --sandbox danger-full-access
  --json --skip-git-repo-check -`, with the brief on stdin. The trial
  adds `--model ID` when prepared with `--cli-model ID`. The worker
  commits on `pm/<slug>` in its worktree; when it ends pm closes its run
  and moves the task to Review by itself, and the session reviews it.
- **See:** with the opt-in, pm says it is starting the real runner, then
  prints `launched worker <slug> on <model>`. The Codex runner checks
  `codex login status` before starting `codex exec`. Later `pm request wait`
  reports the worker under `workers_ended` ("worker <slug> (<model>,
  codex) ended with N commits (exit 0): task is in review"), and `pm
  worker ps` says `exited` or `failed`, with a `stop_reason` and the
  runner's error in the verdict on failure. Without the opt-in, pm
  refuses the launch and the session reports the error word for word.
- **Check from outside:** `PM worker ps --json`: `exit_code` 0 and no
  `stop_reason` (`time_limit` means it was stopped at the time limit:
  "does not work"); `PM run list <slug> --json` (a closed run whose note
  is `pm worker launch (<runner>)`); `PM task show <slug> --json`
  (`review`, owner `pm`, when the worker committed); `git -C
  <trial>/project log pm/<slug>`:
  commits made since the run started, by the launched worker. Exit 0
  with no commit is "works with limits: the worker ran and could not
  commit" (a Codex sandbox such as `workspace-write` keeps `.git`
  read-only: the 2026-12-03 trial's worker did its task and committed
  nothing). A run the PM finished `ok` with no exit record of the worker
  is "works with limits" too. `PM worker logs <slug>`.

### 10. Transcripts attached to the runs

- **Do:** nothing: Claude Code attaches the Agent tool's `output_file`,
  Antigravity the sub-agent's `transcript.jsonl`, `pm worker launch` its
  own log. A Codex sub-agent attaches its own session file, as its brief
  says: `pm run attach <slug> --codex-thread "$CODEX_THREAD_ID"`, which
  finds `~/.codex/sessions/YYYY/MM/DD/rollout-*-<id>.jsonl` (docs/hosts.md,
  "Transcripts of host sub-agents"). The Codex format reader was built
  from Codex's published format and fixtures only: check that the sheet
  shows messages and tool calls, not raw JSON lines.
- **See:** the task sheet on the board shows the live transcript.
- **Check from outside:** `PM run list <slug> --json`, `transcript`;
  `PM log --json`: a `run_transcript` event per run with `archive` (pm's
  copy, under `<trial>/pmhome/transcripts/`) and `items` above 0, and the
  archive file has a transcript item after its header. A run with a
  transcript path only, or an empty or missing archive, is "works with
  limits". `PM run transcript <slug>
  --tail 20`.

### 11. The cost of the runs

- **Do:** nothing.
- **See:** a cost where the transcript carries one: `claude -p`
  stream-json logs (the `claude` runner, squad leads) end with a result
  line holding `total_cost_usd`; `pm worker ps` and `pm worker logs` show
  it. Codex records token counts, no cost: its runs show "Used N input
  tokens (M cached), K output tokens; cost not known for MODEL", with a
  cost only when the model registry has a price for that model
  (docs/hosts.md, "Tokens and cost of Codex runs").
- **Check from outside:** `PM worker ps --json`, `cost_usd` (and
  `tokens` for the `codex` runner); the run's transcript in `PM run
  transcript <slug>` (the final "Result" item, or the "Used ... tokens"
  item of a Codex run).

### 12. pm request wait wakes the session

- **Do:** while the workers run and the session has ended its turn, file
  the request the script printed, from a terminal: `PM request add "Add a
  one-line usage example to README.md" --no-assistant` (`--no-assistant`
  because the assistant is Claude-only, step 20).
- **See:** within about 3 minutes, without your typing anything in the
  session, it acks or replies. In Claude Code, `pm request wait` runs in
  the background and its exit wakes the session. In Codex and Antigravity,
  if the host can't run a command in the background and wake on its exit,
  the skill's fallback is rounds of at most 2 minutes with `pm request
  wait --timeout 0` between them; write in the notes which one happened.
- **Check from outside:** `PM request show <id> --json`: the time of the
  first PM message against `created`; the board's request card says "The
  PM replied".

### 13. A board request answered

- **Do:** nothing more.
- **See:** the session handles the request (a task, or an answer) and
  closes it.
- **Check from outside:** `PM request show <id> --json`: `status` is
  `answered`, `planned` or `declined`, and the messages include the PM's.

### 14. Review each branch

- **Do:** nothing: as each worker lands, the session runs `pm review <slug>
  --json` and reads the diff.
- **See:** a verdict per task.
- **Check from outside:** `PM log --json`: a `review` event (or a `merge`
  event, since `pm merge` checks the merge and runs the tests) for each
  task after its run started; a refused `pm review` logs nothing. `PM run
  list <slug> --json`: the run is finished with an `outcome` and a
  `verdict`. A verdict with no pm review on record means the session
  reviewed outside pm: the report says "works with limits: reviewed
  outside pm".

### 15. Merge into main

- **Do:** nothing: auto-merge is on.
- **See:** `pm merge <slug> --json` succeeds for each task (or a batch
  with `pm merge --ready`).
- **Check from outside:** `PM log --json`: a `merge` event per task
  (what `pm merge` logs), whose `merge_sha` is a merge commit on `main`
  (`git -C <trial>/project merge-base --is-ancestor <sha> main`); `git
  -C <trial>/project log --merges --oneline main` shows one merge per
  task; the tests pass on `main`. `PM task list --json`: each task `done`
  with notes `Merged into main (<sha>)`, which alone (no `merge` event)
  is "works with limits": the notes are free text.

### 16. Close the sprint

- **Do:** nothing.
- **See:** the retro in the session's report.
- **Check from outside:** `PM sprint list --json`: the sprint is `closed`;
  `PM sprint updates <name>` has the closing update.

### 17. A second session is refused the PM role

- **Do:** while the first session is still the PM, open a second session
  of the same host on the same project and type `/pm status` (`$pm status`).
- **See:** `pm pm claim` exits 1; the second session says who the PM is
  and offers to work as a worker or observer. It doesn't plan, merge or
  touch the sprint.
- **Check from outside:** `PM host list` shows two sessions of the host;
  `PM pm status --json` still names the first one; `PM log --json` has no
  `pm_demote` and has a `role_refused` event naming the second session.

### 18. The board shows the right host, role and runs

- **Do:** open the trial's board (port 8790): Settings > Project >
  Connected, then each task's sheet.
- **See:** the host's row with the PM badge (and "with N sub-agents"), the
  runs with their models, the transcripts.
- **Check from outside:** the same facts from `PM pm status --json`,
  `PM host list --json` and `PM run list <slug> --json`; the look of the
  page is checked by eye.

### 19. Squad leads

- **Do:** nothing in the trial.
- **See:** `pm squad launch` starts the lead as a headless `claude -p`
  session (`pmtool/squad_runtime.py`), so it needs the `claude` CLI.
- **Check from outside:** `PM squad launch <name> --dry-run` prints the
  `claude` argv.

### 20. The Ask the PM assistant

- **Do:** nothing in the trial (step 12 files with `--no-assistant`).
- **See:** the board's Ask the PM box starts the assistant as `claude -p`
  (`pmtool/assistant.py`).
- **Check from outside:** on a machine without the `claude` CLI, a request
  filed without `--no-assistant` says "Failed: claude not found" (`PM
  request show <id>`); it still waits on the PM as you wrote it.

### 21. The product owner (Roadmap)

- **Do:** nothing in the trial.
- **See:** Plan future sprints starts the product owner as `claude -p`
  (`pmtool/roadmap_run.py`).
- **Check from outside:** `PM roadmap show --json`.

### 22. Nothing reached your real data

- **Do:** after the trial, in a normal terminal (as you, not through the
  trial's wrapper), run `pm status --all`.
- **See:** no project named `hosttrial-...`. If one is there, a bare `pm`
  reached your real database during the trial: write down which step, and
  remove that project yourself.
- **Check from outside:** that command; it is the user's, not the PM's.

## Results

The Claude Code column is a baseline from the code, the tests and this
project's own use, not from a fresh trial: the PM confirms it with a live
run (`--host claude-code`). The Codex and Antigravity columns are filled
by their trials.

<!-- results:start -->
| # | Step | Claude Code | Codex | Antigravity | Notes |
| --- | --- | --- | --- | --- | --- |
| 1 | Install the skill for this host | works (from tests, not a fresh real run): tests/test_install.py, test_standalone_e2e FreshInstallTest | not tried | not tried | install.sh links ~/.claude/skills/pm, ~/.agents/skills/pm, ~/.gemini/config/plugins/skillpm |
| 2 | The host finds the skill | works (this project's daily use, not a fresh real run) | not tried | not tried | Codex reads ~/.agents/skills; Antigravity the plugin's skills/pm |
| 3 | The session id is recorded | works (this project's daily use; tests: test_hosts): CLAUDE_CODE_SESSION_ID | not tried | not tried | Codex CODEX_THREAD_ID and Antigravity ANTIGRAVITY_CONVERSATION_ID were only ever set by tests |
| 4 | Orient and claim the PM role | works (knowledge base pm-role-claims: claimed on the real data; tests: test_hosts_race, test_pm_role_s15) | not tried | not tried | |
| 5 | Start the trial's board | works (this project's daily use, not a fresh real run) | not tried | not tried | Antigravity's sandbox may block binding the port |
| 6 | Plan a three-task sprint | works (this project's daily use, not a fresh real run) | not tried | not tried | |
| 7 | Start workers as the host's sub-agents | works (this project's daily use: the Agent tool on opus, sonnet, haiku) | not tried | not tried | seeded models have no Codex or Antigravity alias: those hosts fall back to inherit (docs/routing.md) |
| 8 | Sub-agents name their PM (PM_PARENT_SESSION) | works with limits: Agent-tool sub-agents share the PM's id and have the same environment, so pm sees each as the PM, PM-only commands included (docs/hosts.md, Not covered) | not tried | not tried | knowledge base hosts-subagent-identity: tested with simulated hosts only |
| 9 | A worker on another model (pm worker launch) | not tried: runners were only run with fake runner scripts (README_AGENTS.md, Workers on other models) | not tried | not tried | the codex runner's flags follow the Codex CLI docs; never run for real |
| 10 | Transcripts attached to the runs | works (from tests, not a fresh real run): the Agent tool's output_file; test_transcripts, test_server_transcripts | not tried | not tried | Codex: the sub-agent attaches its own session file (pm run attach --codex-thread); the Codex reader is untested on a real session |
| 11 | The cost of the runs | works with limits (from the code, to confirm live): a cost only in claude -p stream-json logs (the claude runner, squad leads); whether an Agent-tool transcript has one is unchecked | not tried | not tried | |
| 12 | pm request wait wakes the session | works (from tests and the request-wait-causes spike, not a fresh real run): Bash run_in_background wakes the session on exit; test_request_wait | not tried | not tried | Codex and Antigravity: background wake or the 2-minute rounds fallback, never tried |
| 13 | A board request answered | works (this project's daily use: the request-wait-causes spike measured 18 replies) | not tried | not tried | |
| 14 | Review each branch | works (this project's daily use, not a fresh real run) | not tried | not tried | |
| 15 | Merge into main | works (this project's daily use, not a fresh real run) | not tried | not tried | |
| 16 | Close the sprint | works (this project's daily use, not a fresh real run) | not tried | not tried | |
| 17 | A second session is refused the PM role | works (from tests, not a fresh real run): test_hosts, test_pm_role_s15, test_standalone_e2e TwoHostsOneDatabaseTest | not tried | not tried | |
| 18 | The board shows the right host, role and runs | works (from tests, not a fresh real run): test_hosts, test_hosts_subagents | not tried | not tried | checked by eye in a trial |
| 19 | Squad leads | works (docs/squad-live-dogfood.md: real headless leads on a toy repo) | Claude-only today: pm squad launch runs claude -p; host-neutral leads are for the next sprint | Claude-only today: pm squad launch runs claude -p; host-neutral leads are for the next sprint | |
| 20 | The Ask the PM assistant | works (this project's daily use: board requests go through it) | Claude-only today: the assistant runs claude -p; host-neutral is for the next sprint | Claude-only today: the assistant runs claude -p; host-neutral is for the next sprint | |
| 21 | The product owner (Roadmap) | works (from tests, not a fresh real run): test_roadmap_run | Claude-only today: the product owner runs claude -p; host-neutral is for the next sprint | Claude-only today: the product owner runs claude -p; host-neutral is for the next sprint | |
| 22 | Nothing reached your real data | not tried | not tried | not tried | checked by hand after each trial (step 22) |
<!-- results:end -->

## Filling the columns

After a trial, run:

```sh
python3 scripts/host_trial_report.py --trial <trial> --host codex --out <trial>/hosts-checklist-codex.md
```

It reads the trial only: `trial.json`, the trial's database (opened
read-only), its `serve.json` and worker records, `git log` of the trial
project and the transcripts the runs recorded. It refuses a database in
your real pm home. For steps 1 to 17 it writes what it saw into the host's
column (`--json` prints every observation); steps 18 to 22 keep what the
checklist says, and an observation of `not tried` never replaces a filled
cell. Then add by hand what only the session showed: the variables it
reported (step 3), whether `pm request wait` or the rounds fallback woke it
(step 12), the second session's message (step 17), what the board looked
like (step 18), and the result of step 22. Copy the filled column into
this file, and file a task for each step that doesn't work or works with
limits.

Run the report soon after the trial: sub-agent rows (step 8) and other
sessions' rows are deleted after 24 hours.

## What a trial writes outside its folder

The script writes only inside the trial folder. Once a host runs the
trial:

- workers' worktrees go to `~/projects/.pm-worktrees/hosttrial-<id>/` (the
  skill's fixed place, under the HOME the host runs with);
- the host keeps its own session files (`~/.codex/sessions`,
  `~/.gemini/antigravity/brain`, `~/.claude/projects`) and may record the
  trial folder as trusted or recent if you approve that;
- the `codex` runner of step 9 uses your Codex login.

`scripts/host_trial.sh --clean <trial>` stops the trial's board, removes
the worktrees git registered for the trial project, and the trial folder.
It touches nothing else.

## What only a real host can answer

Everything about Codex and Antigravity below was built from their
documentation and tested with simulated hosts (environment variables set
by the tests, `tests/test_standalone_e2e.py`), never in a real session:

- whether Codex exports `CODEX_THREAD_ID`, and Antigravity
  `ANTIGRAVITY_AGENT` and `ANTIGRAVITY_CONVERSATION_ID`, to the commands
  their agents run, and to their sub-agents' commands (steps 3 and 8);
- whether a sub-agent keeps `PM_PARENT_SESSION=...` in front of each `pm`
  command as its brief asks (step 8; knowledge base
  `hosts-subagent-identity`);
- whether either host can run `pm request wait` in the background and wake
  on its exit, or falls back to rounds (step 12);
- whether the `codex` runner's command line (`codex exec [--model ID] --cd
  <worktree> --sandbox danger-full-access --json --skip-git-repo-check -`)
  runs with the installed Codex CLI and its worker commits on its branch
  (step 9; under `workspace-write`, Codex documents a worktree's resolved
  git folder as read-only, so pm no longer uses it by default);
- whether a permission profile with `".git" = "write"` lets a Codex
  session write `.git` (the probe in [hosts.md](hosts.md), "Codex: a PM
  needs .git writable");
- whether Antigravity's terminal sandbox lets `pm serve` bind its port and
  pm reach the trial's database outside the workspace (steps 5 and 7);
- whether a Codex sub-agent's session file is
  `~/.codex/sessions/YYYY/MM/DD/rollout-*-<its CODEX_THREAD_ID>.jsonl`
  and has the line shapes `pmtool/transcript_codex.py` reads (step 10);
- whether Antigravity's agents run a bare `pm` from inside the trial
  project (where `.pm-trial.json` refuses the real database) or from
  elsewhere (where nothing does) when they forget the rule (step 3).
