# Spike: one sprint, some tasks on Opus and some on Codex

Task `mixed-routing-spec`, 2026-12-02/03. The user asked: "some tasks go to
opus, some to codex (sol), etc. Spec this and build within this sprint."
This document settles how, from what exists at `main` 7d8dca74 plus three
branches that land today and two real `pm worker launch` runs of the
`codex` runner, so that workers can build from it alone.

Decision: keep the routing that exists (a task's own model, then the
project's rules by label, priority, size or squad, then the squad's and
the project's `worker_model`) as the one way the user says where a task
goes, and add no second routing system. What changes is what the PM does
with the answer: a task runs as the PM host's own sub-agent only when that
host can run the routed model; every other routed model runs through
`pm worker launch` on the model's runner (`codex` for a Codex model,
`claude` for an Opus task under a Codex PM); when neither can start it,
the task stays ready and the PM says why, with no silent fallback to
another model. By the user's decision ("let's not use sandbox"), the
`codex` runner starts workers with no Codex sandbox (`--sandbox
danger-full-access`), so a worker commits on its own branch in its
worktree like every other worker; the sandbox stays a setting of the
model (`options.sandbox`), and a user who sets one is told plainly that
the worker then cannot commit. What confines a Codex worker is what
confines a Claude worker: its brief's rules, pm's role checks and the
real-agent guard. A model can have worker slots of its own in a project
(`pm project slots gpt-6.2-sol 4`: Opus keeps the project's 3, sol gets
4), and which tasks go to it is a visible routing rule, never the PM's
silent choice. The user never types a Codex model id: `pm model
discover codex` asks the installed Codex CLI for its model catalog
(`codex debug models`, which runs no model and costs nothing) and
registers each model on the `codex` runner, marked unverified until a run
on it succeeds (the user's words: "make codex register their models, he
knows better than us"). Ten build tasks follow in three waves, ending
with a real mixed sprint (Opus, and the user's two Codex models) on a
trial project.

Words used here: **host** is the program the PM session runs in (Claude
Code, Codex, Antigravity); **runner** is how `pm worker launch` starts a
headless worker (`claude`, `codex`, `command`; `agent` means "only the
host's sub-agent tool"); **model** is a row of the registry (`pm model`).
Model ids come from Codex itself (section 2.1): this document's example
uses the two the user named, `gpt-6.2-astra` (one real launch ran on it)
and `gpt-6.2-sol` (not yet run), both in the catalog of the installed
codex-cli 0.172.0.

## Contents

1. What exists, and what the real runs showed
2. The user's side: saying where each task goes
3. The PM's side, from each host
4. The `codex` runner: command line and sandbox
5. Results coming back
6. Limits and safety
7. The board
8. Build list
9. Probes for the PM to run
10. Rejected alternatives

## 1. What exists, and what the real runs showed

Already right, and reused unchanged:

- **The registry** (`pmtool/models.py`, `pm model add|update|show|test`):
  name, provider, model id, runner, options (JSON). `options.host_alias`
  maps a model to a host's own sub-agent model name. The seeded `opus`,
  `sonnet`, `haiku` are provider `anthropic`, runner `agent`.
- **Routing** (`pmtool/routing.py`, `docs/routing.md`): first answer wins:
  task model, then rules in order (label, priority, size, squad), then the
  squad's `worker_model`, then the project's. `pm route SLUG` explains one
  task and each host's choice; `pm next --json` carries `routed_model`.
  Rules are PM-only to edit (`pmtool/pm_gate.py`); the board edits them in
  Settings > Models and a task's model on its sheet.
- **`pm worker launch`** (`pmtool/worker_runtime.py`): worktree on
  `pm/<slug>`, brief file, detached runner under `pmtool/worker_wrap.py`,
  a `run_start` with `runner`, `pid`, `transcript`, `routed_model`,
  `routed_by`. Exit 0 leaves the run open for review; any other end closes
  it as `failed` with a verdict. Today's runner command lines (from
  `_template`, checked with `pm worker launch --dry-run` and a fake binary
  in a temp project):

  ```
  claude: claude -p <brief> --model <model-id> --max-turns 200 --output-format stream-json --verbose
          --permission-mode dontAsk --strict-mcp-config --tools Bash,Read,Write,Edit,Glob,Grep
          --allowedTools "Bash(git *)" "Bash(pm *)" Read Write Edit Glob Grep
  codex:  codex exec --model <model-id> --cd <worktree> --sandbox workspace-write --json
          --skip-git-repo-check -        (brief on stdin)
  ```

  The `{model}` placeholder is the model id, else the registered name.
- **`max_workers`** counts open runs (`pmtool/idle_slots.py`), whatever
  started them: it already spans runners.
- **The agent guard** (`pmtool/agent_guard.py`, `docs/agent-guard.md`).
- **In flight, landing today, built on here, not redone:**
  `hosts-codex-sandbox-git-readonly` (`pm orient` says when `.git` can't
  be written, `pmtool/git_writable.py`; `docs/hosts.md`, "Codex: a PM
  needs .git writable", with Codex's documentation read);
  `hosts-codex-transcripts-no-cost` (`pmtool/run_usage.py`: Codex token
  counts in transcripts and `pm worker ps`, cost only from a registry
  `options.price`, else "cost not known"); and
  `hosts-trial-worker-launch-needs-terminal-optin` (rule 4 of the guard:
  `scripts/host_trial.sh --allow-real-agent` writes `allow_real_agent:
  true` in `trial.json`, the user's opt-in for a trial's real launches).

What the real Codex sessions of 2026-12-03 established (session
scratchpad files; read only):

| run | how it was started | what happened |
|---|---|---|
| PM 1 (`codex-trial-attempt3.jsonl`, `codex-host-errors.txt`) | a Codex PM, `codex exec -s workspace-write`, the trial folder and `~/projects/.pm-worktrees` as writable roots | every `git worktree add` failed: `fatal: cannot lock ref 'refs/heads/pm/top-words': unable to create directory for .git/refs/heads/pm/top-words`. The session worked in clones; nothing merged. Task 3's `pm worker launch` was refused by the guard (temp `PM_HOME`). |
| PM 2 (`codex-trial-run2.jsonl`, `codex-trial-report2.md`) | a Codex PM, `codex exec -s danger-full-access`, no approval flag | ran unattended; worktrees, review and merge worked: 2 of 3 merged. The two sub-agent tasks were routed to `opus`; `pm route` said "use the host's own model (subagent model inherit)", and the PM recorded `--model inherit --note "Routed to opus, unavailable in Codex. Used inherited Codex model."`. |
| PM 2 resumed (`codex-trial-run2-resume.jsonl`) | the same, with `PM_ALLOW_REAL_AGENT=1` in its environment | `pm worker launch` refused: "PM_ALLOW_REAL_AGENT=1 is only for you at your own terminal, and CODEX_THREAD_ID is set, so an agent is running this". |
| worker 1 (`codex-worker-launch1.log`) | the user ran `pm worker launch cli` at their terminal; model id `gpt-5-codex` | `{"type":"error","message":"The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account."}`, then `turn.failed`; pm showed only "exited with an error". |
| worker 2 (`codex-worker-launch2.log`) | the same, model id `gpt-6.2-astra` | the worker did the task in its worktree (two files, tests passing; 244,607 input tokens, 234,368 cached, 1,316 output) and could not commit: `fatal: Unable to create '<trial>/project/.git/worktrees/cli/index.lock': Operation not permitted`. It recorded the blocker itself (`pm comment add`, `pm triage add`) and stopped: the behaviour to keep. Its `pm` writes worked only because the trial's pm home is in the temp folder, which `workspace-write` allows. |

So: the `codex` runner's command line runs against the real CLI; as
written (`workspace-write`) it **cannot** produce a branch pm can review
or merge; a Codex PM's own sub-agents run on the session's model; Codex
transcripts carry tokens and no cost.

## 2. The user's side: saying where each task goes

### 2.1 Registering Codex models: Codex says which (build task 9)

The user's words: "make codex register their models, he knows better than
us". The user never types a Codex model id.

**How pm learns the list.** The installed Codex CLI (codex-cli 0.172.0)
has `codex debug models` ("Render the raw model catalog as JSON"; read
from `codex --help` and `codex debug --help` in a temp `HOME` and
`CODEX_HOME`, which starts no session). It runs no model and costs
nothing: it prints the catalog Codex itself chooses from, refreshed for
the login (`--bundled`: "Skip refresh and dump only the bundled catalog
shipped with this binary", offline). Its shape, from `codex debug models
--bundled` run in that temp home: `{"models": [{"slug", "display_name",
"description", "visibility": "list" | "hide", "supported_in_api",
"priority", ...}]}`, 14 models, among them `gpt-6.2-sol` ("GPT-6.2-Sol",
priority 1) and `gpt-6.2-astra` ("GPT-6.2-Astra", priority 2); `hide` ones
are Codex's own internal models (`codex-auto-review`). Codex's documented
pages list no model-listing command; `debug` is a debugging subcommand, so
pm reads it defensively: a missing command, a non-zero exit, or output
without a `models` list of objects with a string `slug` is "Codex did not
give a model list" (never a crash), and pm then registers nothing.

**Recommended:** the refreshed catalog (`codex debug models`, with the
user's login), falling back to `--bundled` only when the refresh fails,
and saying so ("from the catalog shipped with codex 0.172.0: it may list
models your account can't use"). Rejected: asking a model with a short
`codex exec` to print the ids it can run as (it costs a run, needs the
user's leave, and its answer is a model's claim, not Codex's catalog);
kept as a note for the day `debug models` disappears (10).

**The command** (a `pm model` verb, beside `add` and `test`):

```
$ pm model discover codex
Codex 0.172.0 (/Users/.../codex), catalog refreshed for your login: 11 models
  gpt-6.2-sol     GPT-6.2-Sol     new
  gpt-6.2-astra   GPT-6.2-Astra   registered as gpt-6.2-astra (verified: a run succeeded)
  gpt-6.1-terra   GPT-6.1 Terra   new
  ...
  trial-cli       (yours)         model id gpt-5-codex: not in Codex's catalog
Register the new ones: pm model discover codex --register

$ pm model discover codex --register
registered gpt-6.2-sol, gpt-6.1-terra, ... (runner codex, sandbox none, unverified)
```

- Lists every `visibility: "list"` model (`--all` adds the hidden ones),
  in Codex's `priority` order, against the registry: `new`, `registered as
  NAME` (a model on runner `codex` whose model id is that slug), and, at
  the end, registered `codex` models whose id is not in the catalog.
- `--register` adds each `new` one: name = the slug (the registry's name
  rule, `[A-Za-z0-9._:-]{1,64}`, takes every slug seen; a slug it doesn't
  is listed `can't register: <why>`), provider `openai`, runner `codex`,
  model id = the slug, host alias `codex=<slug>`, `options.sandbox:
  "none"`, `options.discovered: {"from": "codex debug models" |
  "codex debug models --bundled", "codex": "<version>", "at": "<time>",
  "display_name": "...", "verified": false}`; no key, no price (cost shows
  "cost not known" until the user sets one). A name already taken by any
  model, or a slug already registered under another name, is left alone
  and listed (`exists, not changed`). It never removes, renames, disables
  or overwrites a model, including one it registered earlier.
- **Verified:** a model is unverified until a `pm worker launch` run on it
  ends with exit 0 (pm sets `discovered.verified: true` and
  `verified_at` when it notices the exit, `worker_runtime.refresh`). `pm
  model list`, `pm model show` and Settings > Models show "unverified:
  from Codex's catalog, no run yet" until then. No paid check is made to
  verify.
- `--json`: `{codex, version, source: "refreshed" | "bundled", models:
  [{slug, display_name, priority, visibility, state: "new" | "registered"
  | "taken" | "invalid", name}], registered: [names], missing: [{name,
  model_id}]}`.

**Who may run it.** Listing (`pm model discover codex`) is open to
everyone, like `pm model list`. `--register` changes where tasks can go,
so it is PM-only in `pmtool/pm_gate.py` (refused for workers, leads,
sub-agents and other sessions; the user at a terminal may run it): the
same rule as `pm route rule add`, which it most resembles. `pm model add`
itself stays as it is. The skill: the PM runs `--register` when the user
asks for Codex workers and no `codex` model is registered, and when a
launch fails on a model id (below); it tells the user what it registered.

**Keeping it current.** When a `codex` run fails and its quoted error
names the run's model id (worker run 1: "The 'gpt-5-codex' model is not
supported when using Codex with a ChatGPT account"), the verdict ends
with "run `pm model discover codex` to see the models your Codex can
use" (task 2's verdict, task 9's sentence). `pm model test NAME` for a
`codex` model says `not in Codex's catalog` when its id isn't (task 9).

**The trial** (`scripts/host_trial.sh`) runs `pm model discover codex
--register` in the trial's own pm home instead of registering
`gpt-5-codex`, and routes task 3 to the first registered slug in Codex's
`priority` order; with no `codex` (or no list), it registers on `claude`
as today (task 9).

The worked example's result, with no id typed by hand:

```sh
pm model discover codex --register     # registers gpt-6.2-sol, gpt-6.2-astra, ...
pm model test gpt-6.2-sol              # codex installed, logged in, in the catalog
```

`pm model add NAME --preset codex [--model-id ID]` (task 1) stays for a
model Codex's catalog doesn't list (a local or custom provider): it
writes the same fields as `--register`. With no model id the runner
passes no `--model`, and Codex uses its own default.

About each registered model:

- `--host-alias codex=<id>` lets a **Codex** PM run the model as its own
  sub-agent (section 3). Leave it out (`pm model update gpt-6.2-sol --host-alias
  codex=`) if every task on it should be a launched worker even under a
  Codex PM.
- `sandbox=none` is the default the preset writes (section 4). `pm model
  show gpt-6.2-sol` then says: "sandbox: none: a Codex worker on this model runs
  with your full file and network access (docs/hosts.md, 'Codex: launched
  workers')".
- No API key is needed when the user is logged in to the Codex CLI
  (`codex exec` reuses its saved login). `pm model set-key gpt-6.2-sol` stores one
  only for a user who wants `CODEX_API_KEY` instead (pm already passes it
  in that variable, `KIND_KEY_ENV`).
- A price, when the user wants a cost instead of "cost not known":
  `pm model update gpt-6.2-sol --option 'price={"input": ..., "cached_input":
  ..., "output": ...}'` (US dollars per million tokens; from
  `hosts-codex-transcripts-no-cost`).

Opus needs nothing: `opus` is seeded.

### 2.2 Saying which tasks go where

All of this exists; this sprint adds nothing to it. The worked example:
Opus by default, `gpt-6.2-astra` for tasks labelled `codex`, `gpt-6.2-sol` for one
particular task, and big tasks on Opus whatever their label:

```sh
pm project set --worker-model opus                   # the default
pm route rule add --size L --model opus              # rule 1: size L -> opus
pm route rule add --label codex --model gpt-6.2-astra        # rule 2: label codex -> gpt-6.2-astra
pm task update parser-rewrite --model gpt-6.2-sol            # this task: gpt-6.2-sol, over every rule
```

| the user wants | CLI | board |
|---|---|---|
| this one task on a model | `pm task update <slug> --model gpt-6.2-sol` (`-` goes back to the rules) | task sheet, Model select |
| several tasks at once | `pm task update` per task | select cards, command menu "Set model of N tasks to gpt-6.2-sol" (`bulk-model.js`) |
| every task with a label | `pm route rule add --label codex --model gpt-6.2-astra` | Settings > Models, Routing rules |
| by size, priority or squad | `pm route rule add --size L --model opus`, `--priority P0`, `--squad api` | same |
| a project default | `pm project set --worker-model opus` | Settings > Project, Worker model |
| a squad default | `pm squad update <squad> --worker-model gpt-6.2-astra` | squad settings |

A rule is a project setting: the user edits it, and the PM only when the
user asks (`pm route rule` is PM-only and the skill says "only when the
user asks"). A task's own model is a task field: the PM sets one when the
user names a task in chat ("put the parser task on gpt-6.2-sol").

**By path:** no new condition. A rule by path would need a task's paths,
which a task doesn't carry (its detail names files only in prose; the
size suggestion's file count is a guess). The squad condition is the path
rule that exists: a squad owns path globs (`--scope`), and `pm route rule
add --squad api --model gpt-6.2-astra` sends that squad's tasks to gpt-6.2-astra.

### 2.3 Seeing where each ready task will go, before anything starts

`pm route SLUG` answers for one task and is right; a sprint needs a view
of all of them at once. Build task 3 adds **`pm route --sprint [NAME]`**
(default: the active sprint), one line per open task, for this host (or
`--host`):

```
$ pm route --sprint
Sprint Textkit, host claude-code: 4 open tasks
  top-words       opus   project default    sub-agent (Agent tool model opus)
  big-refactor    opus   rule 1: size L     sub-agent (Agent tool model opus)
  reading-time    gpt-6.2-astra  rule 2: label codex  pm worker launch (runner codex)
  parser-rewrite  gpt-6.2-sol    set on this task   pm worker launch (runner codex)
```

and in a Codex PM the same tasks read:

```
Sprint Textkit, host codex: 4 open tasks
  top-words       opus   project default    pm worker launch --runner claude
  big-refactor    opus   rule 1: size L     pm worker launch --runner claude
  reading-time    gpt-6.2-astra  rule 2: label codex  sub-agent (subagent model gpt-6.2-astra)
  parser-rewrite  gpt-6.2-sol    set on this task   sub-agent (subagent model gpt-6.2-sol)
```

A task that cannot start says so instead: `can't start: the codex program
is not on PATH` (or `model turned off`, `no runner can run it here`).
`--json`: `{project, sprint, host, tasks: [{slug, status, model, by, rule,
why, launch}]}` with `launch` as in section 3.4. The board shows the same
on each card (section 7). It reads the rules, models and squads once
(`routing.load`), so the batch-read budgets hold. It never starts a
program (a login check is the launch's, section 6.5).

`pm route SLUG` gets the same `launch` field and a `launch:` line (task
3).

## 3. The PM's side, from each host

### 3.1 The rule

**A task runs as the PM host's own sub-agent when that host can run its
routed model (`pm route`'s `hosts.<host>.available`); otherwise through
`pm worker launch` on a runner that can run it; otherwise it does not
start.** This is the rule the brief proposed, made exact in two places:

- "The host's own models" means *what the host's sub-agent tool can run*,
  which `options.host_alias` already says (Claude Code also runs any
  `agent`-runner model by its model id). A Codex model registered with
  `--host-alias codex=<id>` is a Codex PM's own model; one without is
  not, and goes through `pm worker launch` there too.
- Opus under a Codex PM: `opus` has runner `agent`, which `pm worker
  launch` refuses unless `--runner claude`. Today `pm route` therefore
  sends it to the Codex session's own model (`inherit`), and the run
  record says the routing was not followed (PM run 2). That defeats the
  user's request. From task 3, `pm route` says `pm worker launch --runner
  claude` for an `agent`-runner model of provider `anthropic` in a host
  that is not Claude Code, when a `claude` program is found; the host's
  own model is used only through an explicit fallback (3.6).

Why a sub-agent first when both are possible: the host tells the PM when
its sub-agent ends, and it needs no second CLI or login. `pm worker
launch` costs a second CLI, a second login and a wake-up path of its own
(section 5).

### 3.2 Claude Code PM

| routed to | the PM does | what waits, and how it learns the worker ended |
|---|---|---|
| Opus | as today: `pm task move <slug> in_progress --owner worker --branch pm/<slug>`, `pm run start <slug>`, `pm kb brief --task <slug> --json`, then the `Agent` tool with `model: "opus"` (`hosts.claude-code.model`) and the brief; `pm run attach <slug> --transcript <output_file>` | the Agent tool runs in the background; its completion notification wakes the session |
| gpt-6.2-astra, gpt-6.2-sol (Codex) | write the brief to a file outside the repo (it says the worktree already exists); `pm worker launch <slug> --brief <file> --json` (it makes the worktree, moves the task, records the run, adds the kb brief; no `pm run start`) | the worker runs detached; the PM's background `pm request wait` (which it keeps running whenever it waits, as today) returns with `workers_ended` when the worker ends (task 4); the PM runs `pm worker ps --json` and reviews |

Skill sentence (task 7): "In Claude Code, start a task whose
`hosts.claude-code.available` is true with the Agent tool on that model;
start any other with `pm worker launch <slug> --brief <file> --json`, keep
`pm request wait` running in the background, and when it returns with
`workers_ended`, run `pm worker ps --json` and review each ended worker."

### 3.3 Codex PM

A Codex PM session runs with full access (`codex -s danger-full-access`,
or `codex exec -s danger-full-access`): it must write `.git` to make
worktrees and merge (PM run 1), and every process it starts, launched
workers included, runs inside whatever sandbox it has. `docs/hosts.md`
says so (task 7).

| routed to | the PM does | what waits, and how it learns the worker ended |
|---|---|---|
| gpt-6.2-astra or gpt-6.2-sol, with a `codex` host alias | `pm task move`, `pm run start <slug>` (records model `gpt-6.2-sol`, runner `subagent`, task 5), spawn a sub-agent with model `hosts.codex.model` and the brief with the sub-agent line and `pm run attach <slug> --codex-thread "$CODEX_THREAD_ID"` (as today) | Codex's own wait on its sub-agents, in rounds of at most 2 minutes with `pm request wait --timeout 0 --json` between them (as today) |
| gpt-6.2-astra or gpt-6.2-sol, no alias | `pm worker launch <slug> --brief <file> --json` | the same rounds: `pm request wait --timeout 0` returns `workers_ended` when one ended |
| Opus | `pm worker launch <slug> --runner claude --brief <file> --json` (`claude -p ... --model opus`, headless) | the same rounds |

Unverified and left to the trial (build task 8): whether Codex's
sub-agent tool takes a model other than the session's. If it does not,
the PM records what it ran (`--model inherit --note ...`, as in PM run
2), and a user who wants gpt-6.2-astra and gpt-6.2-sol kept apart under a Codex PM
removes the host aliases so those tasks go through `pm worker launch`.

Skill sentence: "In Codex, start a task whose `hosts.codex.available` is
true as your own sub-agent on that model; start any other with the
`launch.command` that `pm route <slug> --json` gives (`pm worker launch
<slug> [--runner claude] --brief <file> --json`), and between rounds check
`pm request wait --timeout 0 --json` for `workers_ended`."

### 3.4 What `pm route` returns for this (task 3)

`hosts.<host>` keeps its fields and gains `launch`:

```json
"launch": {"how": "subagent" | "worker_launch" | "none",
           "runner": "claude" | "codex" | "command" | null,
           "command": "pm worker launch parser-rewrite --brief <file> --json" | null,
           "sandbox": "none" | "workspace-write" | null,
           "why": "one sentence"}
```

- `subagent`: `available` is true. `command` null.
- `worker_launch`: the model's runner is not `agent` (`runner` is it), or
  it is `agent` with provider `anthropic` and the host is not Claude Code
  (`runner: "claude"`, `command` has `--runner claude`). `sandbox` only
  for `codex`.
- `none`: neither. `why` says which: no runner (`agent` model of another
  provider), runner program not on PATH (`shutil.which` only; nothing is
  started), model turned off. A `fallback` the user set (3.6) shows here
  as `why: "... falls back to <model> (set by you on <name>)"` with `how`
  for that model.

The old `fallback` / `fallback_model` fields stay in the JSON for
compatibility; the skill no longer reads them.

### 3.5 Recording the run's model, the same way for every path

- A sub-agent run: `pm run start <slug>` records `model` (what the
  sub-agent ran on), `routed_model`, `routed_by`, and from task 5
  `runner: "subagent"` and `host` (the PM's host kind,
  `plugin_trust.host_kind`).
- A launched run: `pm worker launch` already records `model`, `runner`,
  `routed_model`, `routed_by`.

### 3.6 When a routed model can't start: no silent fallback

Decided: the task stays where it is (`backlog`, ready), nothing is
claimed or created, and the PM says so in its report and, when the cause
is the user's to fix (CLI missing, not logged in), in one Needs-you line:
"<slug> is routed to gpt-6.2-sol (Codex), but <why>; fix it, or route it
elsewhere with `pm task update <slug> --model opus`". The PM fills the
slot with the next ready task.

A fallback happens only when the user set one on the model:
`pm model update gpt-6.2-sol --option fallback=gpt-6.2-astra`. `pm route` then gives the
fallback's `launch`, and the run records `model: gpt-6.2-astra`, `routed_model:
gpt-6.2-sol`, note "fell back: <why>". One level only (a fallback's fallback is
not followed). A run that *started* and failed (a model id Codex refuses,
say) is a failed run, not a reason to fall back: the PM reports it.

`pm worker launch` already refuses before any claim, worktree or run when
the program is missing ("runner executable 'codex' not found on PATH
(model gpt-6.2-sol, runner codex)"); task 2 adds the login check.

## 4. The `codex` runner: command line and sandbox

### 4.1 Why a worker under `--sandbox workspace-write` cannot commit

Proven by worker run 2, and explained by Codex's documentation. A
launched worker's working directory is its worktree,
`~/projects/.pm-worktrees/<project>/<slug>`, where `.git` is a file,
`gitdir: <repo>/.git/worktrees/<slug>`. A commit writes that folder's
`index.lock`, index and `HEAD`, objects under `<repo>/.git/objects/` and
the branch under `<repo>/.git/refs/heads/pm/`: all inside the main
repository's `.git`. Codex's "Agent approvals & security" page (read
2026-12-03 on learn.chatgpt.com, where developers.openai.com/codex
redirects): "`<writable_root>/.git` is protected as read-only whether it
appears as a directory or file" and "If `<writable_root>/.git` is a
pointer file (`gitdir: ...`), the resolved Git directory path is also
protected as read-only." So no writable root helps. Worker run 2's
error: `Unable to create '<repo>/.git/worktrees/cli/index.lock':
Operation not permitted`.

A second write is easy to miss: the worker runs `pm` (`pm test`, `pm
comment add`, `pm triage add`), which writes the pm database in the pm
home (`~/.skillpm` in real use), also outside the workspace. It worked in
the trial only because the trial's pm home is in the temp folder.

### 4.2 The command line (the user's decision: no sandbox)

The `codex` template becomes, with `options.sandbox` unset or `none` (the
default):

```
codex exec [--model <model-id>] --cd <worktree> --sandbox danger-full-access --json --skip-git-repo-check -
```

(brief on stdin, as today; `--model <model-id>` only when the model has
a model id). This is the flag set PM run 2 ran unattended with, start to
merge. No approval flag is added: `codex exec` is non-interactive (its `--help`
in codex-cli 0.172.0 has no `--ask-for-approval`); with
no sandbox there is nothing for a command to ask leave to escape, and
PM run 2 (`-s danger-full-access`, no `-a`) and worker run 2 (`-s
workspace-write`, no `-a`) both ran to the end with nobody to approve.
`--dangerously-bypass-approvals-and-sandbox` is not used: it adds nothing
over these flags that a run has needed, and its name hides what it
grants.

`options.sandbox`, a setting of the registered model:

| value | `--sandbox` | what `pm worker launch` does |
|---|---|---|
| unset or `none` | `danger-full-access` | launches. The dry run and `pm model show` say: "sandbox: none: a Codex worker on this model runs with your full file and network access". |
| `workspace-write` | `workspace-write` | launches, and says first (stderr, and `warning` in `--json`): "sandbox workspace-write: Codex keeps .git read-only there, so this worker can't commit; its work stays uncommitted in <worktree> and pm can't review or merge it". |
| `read-only` | `read-only` | the same warning, plus "and can't change files". |
| anything else | | refused: "model <name> options.sandbox must be none, workspace-write or read-only". |

The setting exists so a user who wants a sandbox can have one, knowing
the cost; pm adds no other way out of it (rejected alternatives, 10).

Other changes to the template (task 1):

- `--model` is left out when the model has no model id (so Codex uses
  its own default); today the registered name is passed instead, which
  Codex would reject.
- `--max-turns` does not apply (no such flag): the dry run says `note:
  --max-turns does not apply to the codex runner`; the time cap of 6.2
  does.
- `--ephemeral` is not passed: Codex's own session file under
  `~/.codex/sessions` is a second record of the run (model, token counts).
- `--cd` is kept (`-C` is its short form).

## 5. Results coming back

- **Transcript:** `<pm home>/workers/<project>/<slug>/run-<n>/transcript.log`
  (the runner's stdout and stderr; for `codex`, the `--json` JSONL:
  `thread.started`, `turn.started`, `item.*`, `turn.completed` with
  `usage`, `turn.failed`, `error`). The run's `transcript` field names it,
  so `pm run transcript <slug>` and the board's sheet show it as for any
  run; `pm worker logs <slug>` tails it (masked, fenced). `pm run finish`
  archives a compacted copy as for every run.
- **Format:** `pm worker launch` records `format: "text"` for `codex`
  today, which keeps `pm worker logs` from summarizing it. Task 2 records
  `format: "codex-json"` and `pm worker logs` summarizes it through the
  transcript reader (`transcripts.Normaliser`, which reads these lines
  since `hosts-codex-transcripts-no-cost`).
- **Tokens and cost:** from `hosts-codex-transcripts-no-cost`, unchanged:
  `run_usage.scan` sums `turn.completed` usage; `pm worker ps` shows
  "Used 244,607 input tokens (234,368 cached), 1,316 output tokens; cost
  not known for gpt-6.2-astra" or a cost from `options.price`. A
  `claude`-runner worker's stream-json ends with `total_cost_usd`, as
  today.
- **How it ended**, in `pm worker ps` (`status`, `stop_reason`) and in the
  failed run's verdict:

  | what happened | `status` | `stop_reason` | the run |
  |---|---|---|---|
  | exit 0 | `exited` | none | open, for the PM's review; `workers_ended` says how many commits the branch has over the base (0 = nothing to review: the worker's report says why) |
  | non-zero exit (a refused model id, a usage limit, an expired login) | `failed` | `error` | closed `failed`; task 2 adds the runner's own last `error` / `turn.failed` message, fenced: `pm worker: exited with an error (exit 1): "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account."` |
  | the time cap (6.2) | `failed` | `time_limit` | closed `failed`, "stopped at the time limit (90 minutes)" |
  | `pm worker stop` | `failed` | `stopped` | closed `abandoned` |
  | killed, no exit record | `failed` | `killed` | closed `failed` |

  pm does not interpret Codex's error texts (they are not documented); it
  quotes the last one. The PM reads it and decides: a refused model id, a
  usage limit or an expired login goes to the user (Needs you), anything
  else is a failed run like any other (retry once with the error in the
  brief, then ask). A worker that hits a blocker and stops cleanly (worker
  run 2) exits 0 with its report and its own comment or triage item: the
  PM reads them in review; this is the behaviour briefs keep asking for.
- **The PM learns it ended:** task 4's `workers_ended` in `needs_pm`
  (section 3): read only, a `pm worker` state that says `running` whose
  `exit.json` exists, or an `exited` one whose run is still open. It
  clears when `pm worker ps` closes a failed one or `pm run finish`
  closes a reviewed one.
- **Review and merge are the same for every runner:** the work is commits
  on `pm/<slug>` in the worktree pm made; `pm test <worktree>`, `pm review
  <slug>`, `pm run finish`, `pm merge <slug>` do not look at the runner.

## 6. Limits and safety

### 6.1 Worker slots per model (build task 10)

The user: "as soon as sol becomes available to handle tasks, start
routing tasks to it. max 4 sol plus the opus workers that we have right
now." Today the project has `max_workers` 3, all Opus. Wanted: Opus keeps
its 3, `gpt-6.2-sol` gets 4 of its own, up to 7 at once.

**Per model, not per runner.** The user spoke of a model ("sol"); a
runner limit would put astra and sol in one pool, and an Opus task under
a Codex PM (runner `claude`) in a pool with nothing to do with Opus
sub-agents. A pool is named by the registered model a run *used* (the
run's `model`).

**Pools.** A model with a slot count of its own is a pool of its own: its
open runs count against that count and not against `max_workers`. Every
other model shares `max_workers`, as today. So with `max_workers` 3 and
`gpt-6.2-sol` 4: Opus (and any model without its own count) 3, sol 4,
7 at once. A squad keeps its own `max_workers` as today; per-model counts
are the project's (a squad's sol runs count in the project's sol pool
too: one Codex account).

**Where it is stored:** a project pref, `workers.model_slots`, a JSON
object `{"gpt-6.2-sol": 4}` (the `prefs` table, like the hold's internal
pref: no migration). Not the model's options: the registry is shared by
every project, and slots are a project's, like `max_workers`. Values are
whole numbers 0..32 (0: no runs on that model in this project); a name
must be a registered model.

**Setting it:**

```
pm project slots                          # list the pools
pm project slots gpt-6.2-sol 4            # sol: 4 of its own
pm project slots gpt-6.2-sol -            # back to sharing max_workers
```

Text: `shared (every other model): 3 slots, 3 running | gpt-6.2-sol: 4
slots, 1 running`. `--json`: `{project, max_workers, pools: [{model:
null | NAME, slots, running, free, ready: [slugs], ready_count}]}`. The
user and the PM may set it (the PM when the user says so, as with
`max_workers`); workers, leads and sub-agents are refused
(`pmtool/pm_gate.py`). Board: Settings > Project, under Max workers, a
"Slots per model" list: one row per pool (model name, a number field, a
Remove button) and an "Add a model" select of the enabled models with no
count yet; writes through `POST /api/model-slots/<project>` `{model,
slots | null}`.

**Counting and reporting** (`idle_slots.entry` becomes per pool, one
place):

- A ready task belongs to the pool of its routed model (`routing.load`,
  read once). `pm next --json` gains `slots: [the pools]` and, per task,
  `pool`.
- The idle-slots line, per pool with free slots and ready tasks: "2 of 4
  gpt-6.2-sol slots free, 3 tasks ready for it (parser-rewrite, cli,
  docs-fix)"; "1 of 3 shared slots free, 2 tasks ready". `needs_pm.
  idle_slots` holds one entry per such pool (the entry's fields as today,
  plus `model`).
- `pm request wait` wakes for a pool after the same grace period, once
  per situation; a situation is now keyed per pool.
- `pm pm hold` holds every pool (one hold, as today); its line names the
  pools it holds free.
- A full pool never lends slots to another: a task routed to sol waits
  for a sol slot even when Opus slots are free, and the reverse. That is
  the no-silent-fallback rule (3.6); the line says it: "gpt-6.2-sol: 4 of
  4 slots in use; 3 tasks wait for it".

**At the limit**, `pm run start` and `pm worker launch` refuse a run on a
model whose own pool is full, before any claim, worktree or run: "pm did
not start <slug>: model gpt-6.2-sol has 4 of 4 worker slots in use in
project <project> (running: a, b, c, d). Wait for one to end, or change
it with `pm project slots gpt-6.2-sol N`." The shared pool stays as
today (reported, not refused): making `max_workers` refuse would change
every existing PM's behaviour, which this sprint doesn't need.

**Which tasks go to sol when the user gave no rule.** Not the PM's
silent choice: a routing rule the user can see and change. When the user
gives a model its own slots ("max 4 sol") and no rule or task model
routes anything to it, the PM proposes, adds when the user agrees (here
the user's words already say "start routing tasks to it"), and says in
its report:

```
pm route rule add --size S,M --model gpt-6.2-sol
```

Small and medium tasks to sol, large ones (and unsized ones, which no
size rule matches) to Opus. It shows in Settings > Models' rules, in `pm
route rule list`, and on every card it routes (section 7). The PM sets
`--size` on each task it plans (the skill already says so when rules use
size), so the rule has something to match. "As soon as sol becomes
available": the PM adds the rule once a first run on sol has succeeded
(the model shows `verified`, 2.1); until then it routes one task to sol
with `pm task update <slug> --model gpt-6.2-sol` to prove it.

### 6.2 Spend

- No spend cap per runner. A Codex run reports no cost, so a dollar cap on
  it could not be enforced; a cap that holds for one runner only would
  read as a promise it isn't.
- What bounds a run: `claude` keeps `--max-turns` (200 by default); every
  runner gets a **wall-clock cap** (task 2): `options.max_minutes` on the
  model, default 90, `pm worker launch --max-minutes N` for one run;
  `worker_wrap.py` gets `--deadline SECONDS`, sends SIGTERM to the
  process group at the deadline and SIGKILL 10 seconds later, and writes
  `"deadline": true` in `exit.json`; `stop_reason` is `time_limit`.
- What the user sees: tokens (and cost when priced) per run in `pm worker
  ps`, the run's transcript, and Insights' per-model figures from the run
  records.

### 6.3 The real-agent guard in the user's real setup

**Allowed today**, with no override. The code path: `cmd_launch` →
`agent_guard.which("codex", "PM_CODEX_BIN")` → `problem(exe, var)`:

1. `var` is `PM_CODEX_BIN`, unset in real use, so the guard goes on;
2. `temp_home(env)`: `HOME` is the user's home folder and `PM_HOME`/
   `PM_DB` unset or under `~/.skillpm`, none in a temp folder: None;
3. `linked_worktree()`: the running `pmtool` is the main checkout
   (`~/.local/bin/pm` → `~/.skillpm/app` → the main checkout), whose `.git`
   is a folder: None;
4. both None → `return None`: approved. The override (`PM_ALLOW_REAL_AGENT`)
   and the agent markers (`CLAUDECODE`) are read only after step 4 fails,
   so a Claude Code PM's marker does not matter here.

Checked without launching anything:
`problem("/x/codex", "PM_CODEX_BIN", env={"HOME": <home>, "CLAUDECODE":
"1"}, checkout=<main checkout>)` returns None; the same with this
worktree's code returns "its code runs from the git worktree ...". The
same holds for the `claude` runner. Rule 4 (`host_trial`) is only reached
in a temp home. A PM that runs pm from a worktree's `bin/pm` is refused,
as intended. In a host trial the launch needs the user's
`scripts/host_trial.sh --allow-real-agent` (rule 4); the user ran worker
runs 1 and 2 at their own terminal instead.

### 6.4 What confines a Codex worker

Nothing technical confines a worker on `sandbox: none`: it has the user's
full file and network access, as a Claude Code Agent-tool worker or a
`claude`-runner worker (`--permission-mode dontAsk` with an allow-list,
but no file sandbox) already does. What confines it is the same as for
every worker:

- **Its brief's rules**, from the skill's prompt list, unchanged for any
  runner: work only in its worktree; commit on `pm/<slug>` only; no push,
  no merge, no change to the base branch or the main checkout; the task
  store only through `pm`; never a pm home other than the one in its
  environment, and never `~/.skillpm`, `~/.servicepm` or `~/.claude/pm`
  directly; out-of-scope problems to triage. `pm worker launch` adds the
  knowledge base's brief and the squad type's text as for every runner.
- **pm's role checks:** the child's environment is
  `squad_runtime.lead_env()`: the host's session variables dropped
  (`CLAUDECODE`, `CODEX_THREAD_ID`, ...), `PM_AGENT=1` and
  `PM_WORKER_TASK` set, so `hosts.detect` gives it role `worker`:
  PM-only commands (`pm merge`, `pm run finish`, `pm worker launch`,
  `pm route rule`, ...) are refused, it can't grant plugin trust, and it
  is never recorded as a host session that could claim the PM role.
- **The real-agent guard** (6.3): no worker starts from a temp home or a
  worktree's code without the user's opt-in.
- **The PM's review**: `pm review` shows every change on the branch, and
  only `pm merge` lands it.

Where the user reads this: `docs/hosts.md`, new section "Codex: launched
workers" (task 7), and `pm model show` and the dry run for a `codex`
model on `sandbox: none` (task 1), each with the sentence: "A Codex
worker runs with your full file and network access: only its brief's
rules, pm's role checks and the review stand between it and the rest of
your machine, as for a Claude worker."

### 6.5 Codex CLI missing or not logged in

- Missing: `pm worker launch` refuses (exists, unchanged); `pm route`
  says `how: "none"`, "the codex program is not on PATH" (task 3).
- Not logged in: task 2 runs `codex login status` (through the agent
  guard, with a 20-second timeout, output dropped) before the claim, and
  refuses on a non-zero exit: "codex is not logged in (`codex login
  status` exited 1): run `codex login` at your terminal, or store a key
  with `pm model set-key <name>`". Skipped when a key is stored or
  `options.command` replaces the template. Codex's "Developer commands"
  page says only that it exits 0 when credentials are present; any other
  exit is read as not logged in.
- Either way the task stays ready, and there is no fallback unless the
  user set one (3.6).

## 7. The board

- **Card:** a route chip on each open card whose routed model is not the
  project's default: `gpt-6.2-sol · Codex` (runner `codex`), `opus · Claude`
  (runner `claude`), or `<model>` (a sub-agent model), with the title
  "Routed to gpt-6.2-sol (set on this task); starts with pm worker launch (runner
  codex)". A task that can't start shows `gpt-6.2-sol · can't start` in the
  failed-chip style, title the `why`. Default-routed cards show none (most
  cards; no noise). Data from a new `GET /api/route-map/<project>?host=`
  (task 6), read again only after a task, model, rule or project event.
- **Task sheet, runs table:** the Model column shows `gpt-6.2-sol (codex)`,
  `opus (claude)` or `opus (sub-agent, Claude Code)`, and when the run's
  model differs from `routed_model`, "routed to <routed_model>" under it.
  Needs `runner` and `host` in `runs.list_runs` (task 5).
- **Task sheet, Model row:** unchanged (it already says the routed model
  and why).
- **Settings > Project:** "Slots per model" under Max workers (6.1).
- **Where the user changes a route:** the task sheet's Model select, the
  bulk command, Settings > Models (rules, and a model's options, sandbox
  included, in the model form's options field: no new control this
  sprint).

## 8. Build list

Three waves; within a wave the tasks run in parallel (distinct files, or
distinct functions as noted). Every task follows CONTRIBUTING.md's
"Adding a feature without touching shared files", adds
`changes/<slug>.md`, and its tests use fake binaries (`PM_CODEX_BIN`,
`PM_CLAUDE_BIN`) only.

**Before wave A:** the three in-flight branches are merged (tasks 1 and 2
edit `worker_runtime.py`, which `hosts-codex-transcripts-no-cost` changes;
task 9 edits `scripts/host_trial.sh`, which
`hosts-trial-worker-launch-needs-terminal-optin` changes).

Order: wave A = 1, 2, 3, 4, 10 (10 first among them when workers are
short: the user wants sol routed as soon as it works); wave B = 5, 6, 9
(after A); wave C = 7 (after B), then 8 (the real sprint). Task numbers
are names, not order.

### Wave A (parallel)

**1. `codex-runner-full-access`: the codex runner commits; its sandbox is
a setting of the model.**
Files: `pmtool/worker_runtime.py` (`_template`, `build`, the dry run's
lines), a new `pmtool/codex_sandbox.py` (the setting, its sentences),
`pmtool/model_registry.py` (preset `codex`: provider `openai`, runner
`codex`, `options.sandbox: "none"`, host alias `codex=<model-id>` when
`--model-id` is given), `pmtool/model_cli.py` (`pm model show`'s sandbox
line), `tests/test_codex_sandbox.py`.
Shapes: 4.2 exactly; the sentence of 6.4 in `pm model show` and the dry
run; `--json` of the dry run and the launch gains `sandbox` and, for
`workspace-write`/`read-only`, `warning`.
Done when: with a fake `codex` that prints its argv, `pm worker launch
--dry-run` and a real launch in a temp project print `codex exec --model
gpt-6.2-sol --cd <wt> --sandbox danger-full-access --json
--skip-git-repo-check -`, and with no model id the same without
`--model`; `sandbox=workspace-write` launches with the warning; a bad
value is refused before any worktree or run exists; `pm model add gpt-6.2-sol
--preset codex --model-id gpt-6.2-sol` shows runner codex, sandbox none
with the sentence, host alias codex=gpt-6.2-sol; `test_agent_guard`
passes.

**2. `codex-runner-preflight`: login check, time cap, the runner's own
error.**
Files: new `pmtool/codex_preflight.py`, `pmtool/worker_wrap.py`
(`--deadline`), `pmtool/worker_runtime.py` (in `cmd_launch` one call to
the preflight after the guard; in `refresh`/`exit_text` the `time_limit`
reason and the quoted message; `format: "codex-json"`),
`pmtool/model_cli.py` (`pm model test` for runner `codex`: a new branch
in its own function), `tests/test_codex_preflight.py`.
Shapes: 6.5's refusal text; `pm model test gpt-6.2-sol` prints `codex: <path>
(<first line of codex --version>)` and `login: logged in | not logged
in`, exit 1 when not; `pm worker launch --max-minutes N`,
`options.max_minutes` (default 90, 1..1440); the verdict of 5.
Done when: a fake `codex` whose `login status` exits 1 makes the launch
refuse with no claim, worktree or run; one that sleeps past `--deadline 2`
ends as `failed`/`time_limit` with the run closed; a fake run that prints
worker run 1's two lines and exits 1 gets the verdict `pm worker: exited
with an error (exit 1): "The 'gpt-5-codex' model is not supported when
using Codex with a ChatGPT account."`; `pm worker logs` summarizes a
`codex-json` transcript; the tests leave no process behind.
Parallel with 1: other functions of the same file; whichever lands
second rebases.

**3. `route-launch-plan`: `pm route` says how each task starts, for a
sprint.**
Files: `pmtool/routing.py` (`host_choice` gains `launch`, 3.4; Opus under
a non-Claude-Code host → `worker_launch` with runner `claude`; the
model's `options.fallback`), `pmtool/route_cli.py` (`--sprint [NAME]`, the
`launch:` line), `tests/test_route_launch.py`, `docs/routing.md` (a "How a
task starts" section replacing the fallback paragraph).
Shapes: 2.3 and 3.4 exactly. Program checks use `shutil.which` only.
Done when: in a temp project with `opus`, `gpt-6.2-astra` and `gpt-6.2-sol` and the rules
of 2.2, `pm route --sprint --host claude-code` and `--host codex` print
the two tables of 2.3; with no `codex` on PATH the Codex rows say `can't
start: the codex program is not on PATH`; `options.fallback=gpt-6.2-astra` on gpt-6.2-sol
turns its row into gpt-6.2-astra's; `pm route --sprint --json` over 200 tasks
keeps `test_batch_reads`' budget.

**4. `workers-ended-wake-pm`: a launched worker's end wakes the PM.**
Files: new `pmtool/workers_ended.py`, `pmtool/needs_pm.py` (one `KINDS`
entry `workers_ended`, its `WORDED` text and `TEXT_DECISIONS` entry),
`pmtool/request_wait.py` (each interval, `os.stat` the `exit.json` of each
`pm worker` state that says `running`; a new one forces a full check),
`tests/test_workers_ended.py`.
Shapes: `needs_pm.workers_ended: [{slug, run, model, runner, status:
"exited" | "ended", exit_code, commits, transcript}]` (`commits`: commits
on `pm/<slug>` not on the base, one `git rev-list --count`); text line
`worker <slug> (<model>, <runner>) ended with <commits> commit(s): run pm
worker ps --json, then review it`. Reads only (no `refresh()`).
Done when: a fake runner that exits after 1 second makes a running `pm
request wait --interval 0.2` return 0 with `workers_ended` within 2
seconds; `pm worker ps` closing a failed run, or `pm run finish` on an
exited one, clears it; `test_status_line_fence` passes.

**10. `model-slots`: worker slots per model.**
Files: new `pmtool/model_slots.py` (the pref, the pools, the check),
new `pmtool/model_slots_cli.py` (`pm project slots`), `pmtool/idle_slots.py`
(`entry` per pool; the situation key per pool; the hold's line),
`pmtool/runs_cli.py` (one call to the check in `pm run start`),
`pmtool/worker_runtime.py` (one call in `cmd_launch`, before the claim),
`pmtool/pm_gate.py` (setting slots is refused for workers, leads and
sub-agents), new `pmtool/routes/model_slots.py` (`GET|POST
/api/model-slots/<project>`), new `pmtool/static/settings-model-slots.js`,
`tests/test_model_slots.py`, `reference/model-slots.md` (command and
route rows).
Shapes: 6.1 exactly (command, text, `--json`, the refusal, the line,
`pm next`'s `slots` and `pool`).
Done when: in a temp project with `max_workers` 3 and `pm project slots
gpt-6.2-sol 4`, three open Opus runs and four open sol runs make a fifth
sol `pm run start` refuse with the sentence and a fourth Opus one go on
as today (reported); `pm status` shows "2 of 4 gpt-6.2-sol slots free, 3
tasks ready for it" when two sol runs are open and three tasks route to
sol; `pm request wait` wakes once for that situation, not again for the
same one; `pm project slots gpt-6.2-sol -` puts sol back in the shared
pool; the Settings row sets and removes a count with the keyboard,
light and dark, 390/1024/1440; `test_batch_reads` keeps its budget.
Parallel with 1 to 4: one-line calls in `runs_cli.py` and
`worker_runtime.py`; it rebases on whichever lands first.

(Five tasks in wave A: 1 and 2 share a file and are small; with three
workers free, start 10, 1 and 3, then 4 and 2 as they land.)

### Wave B (parallel, after wave A)

**5. `runs-show-runner`: every run records how it ran.**
Files: `pmtool/runs.py` (`_pair` returns `runner`, `host`),
`pmtool/runs_cli.py` (`pm run start` records `runner: "subagent"` and
`host: <host kind or null>`), `pmtool/static/runs.js` (Model column, 7),
`tests/test_runs_runner.py`.
Done when: `pm run list --json` shows `runner`/`host` for a sub-agent
run and a launched run, null for old runs; the sheet's runs table reads
`gpt-6.2-sol (codex)` and "routed to opus" for a fallback run, light and dark,
390/1024/1440 px, in `scripts/board_shots.py` screenshots.
Depends on: nothing in code; in wave B to keep wave A small.

**6. `card-route-chip`: the card says where a task will go.**
Files: new `pmtool/routes/route_map.py` (`GET
/api/route-map/<project>?host=` → `{project, host, tasks: {slug: {model,
by, default, launch}}}`, one `routing.load`), new
`pmtool/static/card-route.js`, `pmtool/static/runs.js` (`runChips` adds
the chip from `card-route.js`, and `runKey` includes it), a new
`pmtool/static/css/<NNN>-card-route.css`, `reference/card-route-chip.md`
(json-api row), `tests/test_card_route.py`.
Done when: on a seeded board, a card routed by task model or rule shows
`gpt-6.2-sol · Codex`, a default-routed card shows none, a can't-start card shows
the failed style; the chip updates after a Model change on the sheet
without losing focus; screenshots at 390/1024/1440, light and dark; the
chip fits one line at 1024.
Depends on: 3. Edits `runs.js` like 5: different functions; the second to
land rebases.

**9. `codex-model-discover`: Codex says which models to register.**
Files: new `pmtool/codex_models.py` (run `codex debug models` through the
agent guard with a 30-second timeout, then `--bundled` on failure; parse
defensively; compare with the registry; register), new
`pmtool/model_discover_cli.py` (`pm model discover codex [--register]
[--all] [--json]`, added under `pm model` the way CONTRIBUTING.md says a
subcommand is added), `pmtool/pm_gate.py` (`--register` PM-only, like
`pm route rule add`), `pmtool/worker_runtime.py` (`refresh`: an exit 0 of
a run whose model has `options.discovered` sets `verified: true` and
`verified_at`, one `update_model`), `pmtool/model_cli.py` (`pm model
test`: `in Codex's catalog | not in Codex's catalog`; `list`/`show`: the
"unverified" line), `pmtool/static/settings-models.js` (the "unverified:
from Codex's catalog, no run yet" note), `scripts/host_trial.sh`
(discovers and registers instead of `gpt-5-codex`; task 3 on the first
registered slug by priority; `claude` when there is no `codex` or no
list), `tests/test_codex_models.py`, `reference/codex-model-discover.md`
(the command's row).
Shapes: 2.1 exactly (text, `--json`, the registered fields, the hint
sentence "run `pm model discover codex` to see the models your Codex can
use", which task 2's verdict appends when the quoted error contains the
run's model id).
Done when: with a fake `codex` whose `debug models` prints a catalog
fixture copied from the shape in 2.1 (no real catalog text beyond slugs
and display names), `pm model discover codex` lists new / registered /
taken / missing rows; `--register` adds the new ones with every field of
2.1 and changes no existing model (a hand-registered model of the same
name, and one with the same id under another name, are byte-for-byte the
same after); a fake whose `debug models` fails falls back to `--bundled`
and says so, and one with no `debug` command registers nothing and says
"Codex did not give a model list"; `--register` from a worker
environment (`PM_AGENT=1`, `PM_WORKER_TASK`) is refused; a fake run's
exit 0 marks its model verified; `host_trial.sh --dry-run` with the fake
shows the discovered slug for task 3.
Depends on: 1 (preset fields), 2 (the verdict's hint).

**7. `skill-mixed-routing`: the skill and docs follow sections 2 to 6.**
Files: `skills/pm/SKILL.md` (the bullets "Launch each worker on its
task's routed model", "Workers on other models", the Claude Code and
Codex bullets: the sentences of 3.2 and 3.3, `launch.how`, the
no-fallback rule of 3.6, `workers_ended`; a launched worker's brief says
its worktree exists; `pm model discover codex --register` when the user
asks for Codex workers and none is registered, and after a model-id
failure), `docs/hosts.md` (new "Codex: launched workers":
4.2 and 6.4, with the sentence of 6.4; and "a Codex PM session runs with
full access", 3.3), `docs/hosts-checklist.md` (step 9's command line),
`README_AGENTS.md` fragments under `reference/`,
`tests/test_host_neutral_wording.py` entries if a new line names Claude.
Done when: the skill has no `fallback_model` step; `test_host_neutral_wording`
and the reference checks pass; a fresh sub-agent given the skill and a
four-task scenario (2.3) writes the steps of 3.2 and 3.3 (the PM pastes
its answer in the run's verdict).
Depends on: 1, 3, 4, 9.

### Wave C

**8. `mixed-sprint-trial`: a real mixed sprint (the PM runs it, with the
user's leave).**
Not a worker task: real paid agents on the user's logins.
Steps:
1. The user, at their terminal: `scripts/host_trial.sh --host claude-code
   --allow-real-agent` (which now discovers and registers the Codex
   models, task 9); `<trial>/bin/pm model list` shows `gpt-6.2-sol` and
   `gpt-6.2-astra` among them, unverified; `<trial>/bin/pm model test
   gpt-6.2-sol`.
2. A Claude Code PM session on the trial project, goal of three tasks:
   one with no model (project default `opus`, an Agent-tool sub-agent),
   one with `--model gpt-6.2-astra`, one with `--model gpt-6.2-sol` (both `pm worker
   launch`, runner `codex`, `sandbox: none`), with `max_workers` 1 and
   `pm project slots gpt-6.2-sol 1` (so the Opus and astra tasks share
   the one shared slot, and sol has its own: the line and a refusal at
   the limit are part of the evidence).
3. All reviewed and merged by the PM; sprint closed.
Evidence to collect, into `docs/hosts-checklist.md`'s results (steps 9
and 11, Claude Code column) and the task's verdict: `pm route --sprint
--json` before starting; each `pm worker launch --json`; `pm worker ps
--json` after the ends (status, tokens, cost or "cost not known"); `pm
run list <slug> --json` for each task (model, runner, routed_model); each
codex transcript's first and last 20 lines (`pm worker logs`); `git -C
<trial>/project log --merges --oneline main` (three merges); the `pm
request wait` output that returned with `workers_ended`; screenshots of
the cards and the runs table.
Done when: the three tasks are merged, each run's model and runner are
right in `pm run list`, both codex runs show tokens, and both Codex
models now show as verified. Then, if the
user wants it, the same with `--host codex` (the Opus task through
`--runner claude`).
Depends on: 1 to 7, 9 and 10.

## 9. Probes for the PM to run

None was run for this spike: 9.1 and 9.2 start a real `codex` on the
user's login, which a worker may not do. (`codex --help`, its
subcommands' help and `codex debug models --bundled` were run, with a
temp `HOME` and `CODEX_HOME`: no session, no login, no network.)

### 9.1 Does the new command line commit? (before wave C, after task 1)

In the trial of worker runs 1 and 2 (or a new one prepared with
`--allow-real-agent`), at the user's terminal or with their leave:

```sh
<trial>/bin/pm model update trial-cli --model-id gpt-6.2-astra --option sandbox=none
<trial>/bin/pm worker launch cli --force --brief <trial>/cli-brief.txt --dry-run   # read the argv: --sandbox danger-full-access
<trial>/bin/pm worker launch cli --force --brief <trial>/cli-brief.txt --json
<trial>/bin/pm worker ps --json        # until status is exited or failed
git -C <trial>/project log --oneline main..pm/cli
```

Passes when the worker exits 0 and `pm/cli` has its commit. (`--force`
abandons worker run 2's open run.)

(9.1 types the id `gpt-6.2-astra` only because it runs before task 9;
afterwards the trial registers it by discovery.)

### 9.2 Does the user's login see the same catalog?

Free, before task 9 is built: at the user's terminal (their real
`CODEX_HOME`, so the refresh uses their login; it runs no model):

```sh
codex debug models | python3 -c 'import json,sys; [print(m["slug"], m.get("visibility")) for m in json.load(sys.stdin)["models"]]'
```

Passes when `gpt-6.2-sol` and `gpt-6.2-astra` are listed with
`visibility` `list`, and `gpt-5-codex` is not (worker run 1's refusal).
If the refreshed list differs from the bundled one, task 9's fixture
keeps the shape only; nothing else changes. If the command fails, record
its error: task 9's fallback to `--bundled` is then the normal path.

### 9.3 Does a worker launched from a Claude Code PM write `.git`?

Part of build task 8, step 2: the codex workers' commits on `pm/<slug>`
prove it. If the PM's Bash tool runs sandboxed and a commit fails with a
permission error, record it: the fix is the PM's Bash setting, not pm.

## 10. Rejected alternatives

- **A second routing table for runners** (route "to Codex" separately from
  "to a model"): rejected. A model already carries its runner; one
  decision gives both.
- **A path condition on rules:** rejected (2.2); squads cover paths.
- **"The host's own models as sub-agents, all else through `pm worker
  launch`" read as "by provider":** rejected for the host-alias test
  (3.1), which already says what a host can run and which the user
  controls.
- **Falling back to the host's own model when the routed one can't run**
  (today's `fallback_model`): rejected as a default; it ran PM run 2's
  "opus" tasks on Codex while the user had routed them to Opus. Kept only
  as an explicit per-model `options.fallback`.
- **Opus under a Codex PM as `inherit`:** rejected; `pm worker launch
  --runner claude` runs the model the user chose.
- **`--sandbox workspace-write` (today's template), with or without
  writable roots:** rejected as the default; documented and proven (worker
  run 2) to keep `.git` read-only. Kept as an opt-in value with a plain
  warning.
- **A Codex permission profile granting only `.git` and the pm home
  (`-c default_permissions=...`), and the probe that would have tested
  it:** dropped by the user's decision ("let's not use sandbox").
- **pm commits the worker's uncommitted changes when the run ends** (pm
  runs outside the sandbox): dropped by the same decision; it would also
  give pm a second way to author commits.
- **Hard-coding the sandbox flag in the template:** rejected; the sandbox
  is the model's `options.sandbox`.
- **Worker slots per runner:** rejected for slots per model (6.1), as the
  user spoke ("max 4 sol").
- **Slot counts in the model's options:** rejected; the registry is
  shared by every project, and slots are a project's (6.1).
- **A full pool borrowing another's free slots:** rejected; it would run
  a task on a model it wasn't routed to (3.6).
- **The PM picking which tasks go to sol by its own judgement:**
  rejected for a visible size rule (6.1).
- **Dollar caps per runner:** rejected (6.2); a time cap applies to every
  runner instead.
- **Registering Codex models by hand-typed ids:** rejected by the user
  ("make codex register their models"); `pm model discover codex` (2.1).
  `pm model add --preset codex` stays for models Codex's catalog lacks.
- **Asking a model (`codex exec`) to list the ids it can run as:**
  rejected while `codex debug models` exists: it costs a run, needs the
  user's leave, and gives a model's claim instead of Codex's catalog. The
  fallback if a later Codex drops `debug models`: a one-off `codex exec`
  with the user's leave, each id registered unverified.
- **Polling `pm worker ps` in the PM's loop as the only notice** (today's
  skill): rejected for `workers_ended` in `pm request wait`, which the PM
  already keeps running; a Claude Code PM would otherwise sleep through a
  finished Codex worker until another event woke it.
- **`PM_ALLOW_REAL_AGENT=1` for an agent session:** stays refused; the
  real setup needs no override (6.3), and trials use the
  `--allow-real-agent` opt-in.
