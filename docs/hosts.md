# Connected hosts and the PM role

Several AI hosts (Claude Code, Codex, Antigravity) can run `/pm` on the same
project at once. This page is the design of how pm knows who is connected
and which one session is the project's PM. The user chooses the PM per
project (Settings > Project > Preferred PM, or `pm pm set --preferred`);
when that host isn't connected, the first connected host to claim the role
gets it. Nothing runs in the background: every `pm` command does its own
bookkeeping. Code: `pmtool/hosts.py` (identity, heartbeat, claims),
`pmtool/pm_gate.py` (the PM-only commands), `pmtool/hosts_cli.py`
(`pm pm`, `pm host`), `pmtool/routes/hosts.py` and
`pmtool/static/hosts-pm.js` (the board). Tests: `tests/test_hosts.py`,
`tests/test_hosts_race.py`, `tests/test_hosts_subagents.py`,
`tests/test_pm_role_s15.py`.

## Design decisions

### What a session is

A **host session** is a host kind plus that host's own session id:

| host | marker (`plugin_trust.HOST_KINDS`) | session id |
|---|---|---|
| Claude Code | `CLAUDECODE` | `CLAUDE_CODE_SESSION_ID` |
| Codex | `CODEX_THREAD_ID` | `CODEX_THREAD_ID` itself |
| Antigravity | `ANTIGRAVITY_AGENT` | `ANTIGRAVITY_CONVERSATION_ID` |

The marker-to-host mapping is the one the knowledge base uses for its
provenance (`kb.detect_host` reads `plugin_trust.HOST_KINDS` too). The id
goes through `text_mask.check_session_id`, like the squads' and requests'
session ids: anything not shaped like an id, or holding a secret, is not
used.

**No id, no role.** A host session whose id variable is missing or
malformed is *anonymous*: it isn't recorded, can't claim, and runs PM-only
commands only while nobody holds the role (so an older host build keeps
working as before on its own). We don't fall back to a process-based id:
pm's parent process is the shell a Bash tool call started, a new one per
call, so `getppid()` changes on every command; walking up to the host's
process needs `ps` on every command (10-20 ms, and it fails in sandboxes),
and pids are reused, so a wrong guess could hand one session's role to
another or lock the real PM out. A wrong identity is worse than none.

**The host's pid is a hint, not an identity.** Claude Code exports
`CLAUDE_PID` (its own process). pm records it with the session and the role
and uses it two ways: a holder whose process has ended can be replaced at
once (`how: ended`), and a new session id with the same pid and host is the
same Claude Code process after `/clear` or a resume, which takes the role
over (`successor`). A reused pid only makes pm think the old holder is
alive, which falls back to the staleness rule below: the safe direction.

**Sub-agents and workers act for the session that started them.** A Claude
Code `Agent` sub-agent runs in its parent's process and sees the parent's
`CLAUDE_CODE_SESSION_ID`, and nothing else in its environment differs
from the PM's ("Sub-agents that share their parent's id" below): to pm
it *is* the PM session (its brief, not pm, keeps it from merging). Codex
sub-agents have their own thread ids, and
Antigravity's `invoke_subagent` workers their own conversation ids, so
the skill tells each of them to run `pm` with
`PM_PARENT_SESSION=<host>:<the PM's id>` (see "Sub-agents" below). Such a
session refreshes the PM's heartbeat and is listed under it.

What the user sees with a Codex PM running three sub-agents: Settings >
Project > Connected lists one row, "Codex session 1a2b3c4d" with the PM
badge and "with 3 sub-agents"; `pm host list` prints the PM's line and,
under it, one "sub-agent 5e6f7a8b  last seen 1 min ago" line per
sub-agent that ran `pm` in the last 10 minutes. A sub-agent's row is
kept as `<parent id>/<its id>` in `host_sessions` (ids never hold a `/`,
so it can't be mistaken for a session; no migration), drops out of the
list after 10 minutes and is deleted after 24 hours like any other.
A sub-agent started without the variable (an older skill) is what it was
before: another Codex session, with its own row, refused PM-only
commands, and not refreshing the PM's heartbeat.
Processes pm itself starts carry `PM_AGENT` and a cleaned environment:
squad leads (`pm squad launch` also sets `PM_SQUAD=<name>`), `pm worker`
runs (`PM_WORKER_TASK`) and the request assistant (`PM_REQUEST`). They are
never recorded and never claim; what each may run is in the table below.
The user (no agent marker at all, at a terminal or in a script) is never
recorded and never refused.

### Sub-agents

`PM_PARENT_SESSION=<host>:<id>` in a host session's environment says
"another session of this host started me". pm takes it
(`hosts.resolve`, called by the gate before every command) only when the
id passes `text_mask.check_session_id`, the host is this session's own
kind, the id is not this session's, and that session is recorded in
this project's `host_sessions` (it ran a `pm` command there in the last
24 hours). Otherwise pm prints "PM_PARENT_SESSION is ignored: <why>; this
session counts as itself" and treats the session as an ordinary host
session. An accepted one is a **sub-agent**:

- its heartbeat refreshes the parent's `last_seen` (only that: the
  parent's pid and a demotion notice waiting for it stay the parent's)
  and its own `<parent id>/<id>` row, each at most once a minute;
- it is listed under the parent, not as a row of its own;
- it never claims (`pm pm claim` answers `won: null`, `acts_for_pm:
  true`, `role: "subagent"`, exit 0), can't release the parent's role
  (`pm pm release --force` included), and
  may run exactly what the **worker** column below allows: every PM-only
  command is refused, `--force-pm` included.

Why the worker column and not the PM's: a Codex or Antigravity
sub-agent is a worker the PM started, and the PM records its runs and
merges its branch; and **any local process can set an environment
variable**, so the variable can't be trusted to grant anything. It can
only take away (the session gives up claiming and the PM-only commands
it would otherwise reach as an "other" session) and keep a named session
looking active. That last part is the one thing it adds, and it is no
more than a local process could already do: setting `CODEX_THREAD_ID` to
the PM's id makes a process *be* that session to pm, PM-only commands
included, because a host session is its id (docs above, "What a session
is"). So the variable adds no trust path that wasn't there; pm's
identity model trusts the local processes of the user's own account, as
it always has, and the checks here keep honest mistakes (a wrong id, a
Claude Code id in a Codex session, a parent from another project or one
that never ran `pm`) from doing anything. What a misuse can do is keep a
quiet PM from going stale, which the user ends with `pm pm release` or a
`pm pm claim --force` they ask for.

### Sub-agents that share their parent's id

A Claude Code `Agent` sub-agent inherits its parent's
`CLAUDE_CODE_SESSION_ID` and carries no `PM_AGENT`, `PM_WORKER_TASK` or
`PM_PARENT_SESSION`. `hosts.SUBAGENT_MARKERS` is where a host's marker
would go: per host kind, a variable and the pattern of its value that the
host sets in its sub-agents' tool shells and not in the main session's. A
matching session would be a sub-agent of the session whose id it carries
(no record needed; `PM_PARENT_SESSION` couldn't undo it), with everything
"Sub-agents" above lists, and refusals would name the variable. The
table is **empty**: no host has a marker pm could verify.

| Host | Marker | Checked |
|---|---|---|
| Claude Code | none found | 2.1.332, 2026-12-01: a sub-agent's shell and the main session's shell printed the same variables with the same values |
| Codex | none needed | own thread id, `PM_PARENT_SESSION` |
| Antigravity | none needed | own conversation id, `PM_PARENT_SESSION` |

What was compared for Claude Code, a sub-agent's shell against the main
session's: the variables `AI_AGENT` (`claude-code_<version>_agent` in
both: the `_harness` value in Claude Code's code is its own process's,
never a shell's), `CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PID`,
`CLAUDE_CODE_CHILD_SESSION` (`1` in both), `CLAUDE_CODE_CHILD_NOTES_DIR`,
`CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_EXECPATH`,
`CLAUDE_CODE_MESSAGING_SOCKET`, `CLAUDE_CODE_SESSION_ATTENDED`,
`CLAUDE_EFFORT`, and the bridge session and messaging token (set in
both); the process ancestry (each shell's parent is the Claude Code
process itself, no process in between); the working directory (the
session's start folder); the child notes folder (empty, shared). Add a
row only for a marker printed from both a sub-agent's shell and its main
session's shell.

### Which model a sub-agent runs on

Routing names a registry model (docs/routing.md). A host's sub-agent tool
can only run the host's own models, so what a sub-agent runs on depends on
the host (`pm route SLUG --json`, `hosts.<host>`):

| Host | Routed model with a name in this host | Without one |
|---|---|---|
| Claude Code | the Agent tool's `model`: the seeded `opus`, `sonnet`, `haiku` by their model id, others by `options.host_alias.claude-code` | `pm worker launch` on the model's runner (a Codex model: runner `codex`) |
| Codex | the subagent's model, `options.host_alias.codex` (a model `pm model discover codex --register` added has one) | `pm worker launch` on the model's runner; Opus and the other Anthropic models with `--runner claude` |
| Antigravity | `invoke_subagent`'s `Model`, `options.host_alias.antigravity` | the same as in Codex |

When neither works (no runner can run the model here, or the runner's
program is not on PATH), the task does not start: `launch.how` is `none`
and it stays ready, unless the user set a fallback on the model
(docs/routing.md, "How a task starts"). The PM no longer runs such a task
on the session's own model by itself.

What pm still says and records about the session's own model
(`session_model: true` in `hosts.<host>`: in Codex and Antigravity, a
routed model with no name there):

- `pm route SLUG`'s line for the host follows the launch plan. In Codex,
  for `opus` with a `claude` program on PATH: "opus is not available in
  this host: run it with pm worker launch --runner claude; as a sub-agent
  the task would run on the session's own model (subagent model
  inherit)"; for a model nothing here can start: "... can't start here
  (the claude program is not on PATH): the task stays ready; a sub-agent
  would run on the session's own model (subagent model inherit), only if
  the user says so".
- `pm run start SLUG` follows the current host's launch plan and only
  records a run when the plan calls for a sub-agent. Use `--as-subagent`
  when the user asks for the session's model. It records `inherit` in
  Codex and Antigravity and leaves the model unset in Claude Code, with
  the default note "runs on the session's own model (routed to MODEL)".
  `--model NAME` still records the explicit model.
- The model that really ran: `inherit` says nothing about it, and a Codex
  PM can't always tell its own model. When the run's transcript names it,
  `pm run attach` and the archive at `pm run finish` record it as the
  `run_transcript` event's `model_used` (`pmtool/run_model.py`): `pm run
  list` prints "model: inherit  ran on: <model>", `--json` has
  `model_used`. A Codex session file names it in each `turn_context`
  line's `model` (read with `pmtool/run_usage.py`'s reader, the one the
  token counts use); a sub-agent's file starts with its parent's history,
  so the last one counts, and the archive at finish reads the file again.
  A Claude Code transcript names it on each `assistant` line
  (`message.model`). `codex exec --json` logs and Antigravity transcripts
  name none: `model_used` stays empty.

### Who may run what

Allowed (A) or refused (R). "PM" is the PM session (and its Claude Code
sub-agents, which pm can't tell apart); "other" is any other host
session; "lead" is a squad lead
started by `pm squad launch` (and its sub-agents); "worker" is a `pm
worker` run, and a host's sub-agent that named its parent with
`PM_PARENT_SESSION` ("Sub-agents" above); "assistant" is the request
assistant. A dry run (`--dry-run`), and `pm update --check`,
is never gated. `tests/test_hosts.py`, `WhoMayRun.test_every_cell`, runs
every cell, and checks that the table in `pm_gate.PM_ONLY` names real
handlers. The table is keyed by the pm file that defines a handler, never
by the name Python gave the module, so `python3 -m pmtool.cli`, `python3
pmtool/cli.py`, `runpy` and a symlinked `pm` are gated the same
(`tests/test_gate_entry_points.py` runs every cell through `-m`).

| command | user | PM | other | lead | worker | assistant |
|---|---|---|---|---|---|---|
| `pm merge` (into the base branch, batches, `--prepare`) | A | A | R | R | R | R |
| `pm merge --into squad/NAME` | A | A | R | A (its own squad) | R | R |
| `pm squad integrate` | A | A | R | R | R | R |
| `pm sprint start`, `pm sprint close` | A | A | R | R | R | R |
| `pm squad launch`, `resume`, `stop` | A | A | R | R | R | R |
| `pm request reply`, `ack`, `close` | A | A | R | R | R | R |
| `pm run start`, `pm run finish` | A | A | R | A | R | R |
| `pm worker launch`, `pm worker stop` | A | A | R | A | R | R |
| `pm recover --apply` | A | A | R | A | R | R |
| `pm route rule add`, `update`, `remove`, `move` (the routing rules: [routing.md](routing.md)) | A | A | R | R | R | R |
| `pm update` (not `--check` or `--dry-run`; the PM runs it only when the user asks) | A | A | R | R | R | R |
| `pm pm set`; `pm prefs set\|unset` of a `hosts.*` or `launch.*` key (not PM-only commands: refused for every agent, the PM too) | A | R | R | R | R | R |
| everything else (`pm status`, `pm task ...`, `pm route SLUG`, `pm route rule list`, `pm request result`, `pm recover`, `pm comment`, ...) | A | A | A | A | A | A |

The role is per project, and a project's own command run where pm finds
no project (a folder that is no project, or `-p` naming one that doesn't
exist) is let through to report that itself. `pm update` is the
exception: it moves the install every project shares and runs anywhere.
There, a host session may run it only if it is the PM of some project on
this computer (it could run it from that project anyway); any other host
session is refused, and with `--force-pm` it runs and is logged as a
`pm_force` event under no project. A sub-agent (`PM_PARENT_SESSION`)
is refused there whatever session it names, since there is no project to
check its parent in; workers, leads and the request assistant are refused
as everywhere; the user runs it anywhere (`pm_gate.INSTALL_WIDE`,
`tests/test_update_gate_no_project.py`).

Where the list comes from (callers in the code, not the task's list):
the PM's steps in `skills/pm/SKILL.md`; the lead's rules there (it merges
`--into squad/<name>`, records runs, recovers its own tasks, never touches
sprints, requests or `<base>`); `assistant.py` and its prompt (the
assistant uses `pm request ask|result` and `pm task add`, never `reply` or
`close`); `worker_runtime.py` (`pm worker launch` starts and closes runs
in-process, not through the `pm run` CLI, so gating `pm run start` doesn't
touch it); `squad_runtime.py` (leads are spawned, and integrated, by the
PM). `pm worker launch` and `pm run start/finish` stay open to leads
because a lead runs its own workers. A lead launched before this change
has no `PM_SQUAD`; it may merge into any `squad/*` branch, as before.

Refusals say why and what to do instead. `--force-pm` (stripped by the
dispatcher before parsing, so every command takes it and no parser
changes) lets an *other* host session run a PM-only command when the
user's instruction allows it; it is logged as a `pm_force` event. It does
nothing for leads, workers and the assistant: no user is there to allow
it. On a command that isn't PM-only it is an error. `pm pm release
--force` follows the same rule: an other host session may release the
PM's role with it (on the user's word, `by: forced`), while a sub-agent,
a lead, a `pm worker` run and the request assistant are refused, `--force`
or not ("... can't release the PM role of P (<who> holds it), --force
included: only that session or the user can").

### Claims, demotion and the windows

`hosts.decide` holds the rules; `hosts.claim` reads the facts and writes
the role inside one `db.write_tx` (docs/storage.md, "Making a claim
atomic"), with the write conditional on the holder it read
(`INSERT ... ON CONFLICT (project) DO NOTHING`, or `UPDATE ... WHERE
session_id = <holder read>`), and logs `pm_claim` (and `pm_demote` for a
replaced holder) only on a win.

- **No PM:** the claimant wins (`first`), unless a preferred host is set,
  the claimant isn't it, and a session of the preferred host is
  connected: then it waits for that one to claim.
- **The preferred host claims** while a fallback holds the role: it takes
  it (`preferred`); the fallback is demoted.
- **Someone holds it, among equals:** the claimant is refused with who
  holds it, since when and when it was last seen, unless the holder went
  quiet (`stale`), its process ended (`ended`), the claimant is a new
  session of the holder's process (`successor`), or the claim is forced
  (`pm pm claim --force`, only on the user's word; `forced`).
- **Implicit claims.** A host session that runs a PM-only command while it
  isn't the PM makes the same claim first (`implicit: true` in the event).
  So today's `/pm` needs no new step: the first PM-only command of the
  only session claims the role. The skill's orient step runs `pm pm claim`
  explicitly, so the choice is made, and refused, up front.
- **No project yet.** In a repo whose project doesn't exist yet, `pm pm
  claim` answers `won: null`, `how: "no-project"` with exit 0 ("no project
  P yet: nothing to claim; claim again after `pm project set`"), so the
  orient step needs no special case; the skill claims after creating it.
- **Demotion is visible.** The demoted session's row gets `demoted_at`;
  its next `pm` command, whatever it is, prints "this session is no longer
  the PM of P: <who> took the role at <time> (<why>)" on stderr, once, and
  its PM-only commands are refused from then on. When the demoted session
  is of the preferred host (it was replaced while quiet), the notice says
  so instead and that `pm pm claim` takes the role back; the skill then
  claims (`how: preferred`) and carries on. When nobody took the role (the
  user released it, or it was released with `--force`), the notice says
  "its role was released at <time> and nobody holds it now" and asks the
  session to check with the user before claiming again. `pm pm claim`
  itself never prints the notice (it clears it): its own answer says where
  the session stands, so a claim that wins the role doesn't also tell it
  to act as a worker.
- **A stale PM is never stripped eagerly.** A PM that runs no command for
  a while keeps the role until someone *else* claims after the window.
- **The user** releases the role with `pm pm release` (any holder) and
  chooses the host with `pm pm set` or on the board. An agent can release
  only its own role (or, as an other host session, with `--force` on the
  user's word; never as a sub-agent or one of pm's own agents).

Windows (project prefs; `pm pm set --connected-minutes N --stale-minutes
N`, 1 to 1440):

| setting | default | means |
|---|---|---|
| `hosts.connected_minutes` | 10 | a host session is connected while it ran a pm command this recently (the Connected list, and "is the preferred host here?") |
| `hosts.pm_stale_minutes` | 60 | a PM that ran no pm command for this long can be replaced by the next claim |

Why 60: an interactive PM thinks for 15 minutes between commands as a
matter of course, and ends its turn while background workers run (an hour
is not unusual). In Claude Code its sub-agents' `pm` calls keep the PM
session fresh; in Codex and Antigravity they do when they run `pm` with
`PM_PARENT_SESSION` (the skill tells them to), and otherwise don't. A window shorter than
a worker run would hand the project to a second host while the first PM's
workers are still out. Too long only makes a second host wait, and the
user can release the role at any time.

Both windows are wall-clock time, and a machine sleep counts as time
away: a laptop that slept 15 minutes with its lid closed shows its host
sessions as not connected on wake, and a sleep longer than the stale
minutes lets the next claim take the PM role, until the session runs its
next `pm` command. That is what the user expects (nobody was there while
the machine slept), so they are left as they are. A launch claim is
different: it guards seconds of work inside one live process, so a sleep
between its claim and its record must not free it
(`pmtool/launch_claim.py`, docs/storage.md "Making a claim atomic").

### The heartbeat

Every `pm` command of a host session calls `hosts.touch` before the
command runs (`pm_gate.check`, called once by the dispatcher):

- It reads the session's row first and writes only when it is older than
  `HEARTBEAT_EVERY_S` (60 s), the pid changed, or a demotion notice is
  pending. A board, or an agent running `pm status` many times a minute,
  writes once a minute per session.
- The write waits at most 200 ms for the lock (`HEARTBEAT_BUSY_MS`, the
  connection's timeout restored after) and is skipped on any error: a
  heartbeat never fails or stalls a command.
- With that write it deletes rows not seen for 24 hours, except the PM's.
- Nothing is written for the user, for pm's own agents, for an anonymous
  session, in a project that doesn't exist yet, or when hosts are off.
- Heartbeats are not events.

**Hosts are off for a test or temp database** (`hosts.active`): with
`PM_DB` or `PM_HOME` pointing away from the real home, nothing is recorded
and nothing gated, so the suite and agents' own test runs (often inside a
Claude Code session) see no change. `PM_HOSTS=1` turns it on there (the
tests do). **On the real database hosts are always on**: `PM_HOSTS=0` is
ignored there (pm prints "PM_HOSTS=0 is ignored: this is pm's real
database, where the PM role is always enforced"), because any agent can
set a variable and the PM-only gate must not depend on one, the same rule
as `PM_PLUGIN_TRUST=1` (ignored on the real database). "Real" is
`plugin_trust.real_state()`: no `PM_DB`, or `PM_DB` or `PM_HOME` pointing
into the default home. `PM_HOSTS=0` on a temp database means what unset
does there: off.

Cost, measured with `tests/host_procs.run_commanders` (the contention
test's pattern: each process opens a connection per command, heartbeats,
reads every task of a 30-task project; 4 real writers from
`tests/db_procs.writer` alongside; 40 commands each; machine at load
average 25 to 34 on 10 cores; two runs each):

| processes | heartbeat | command p95 (ms) | heartbeat p95 (ms) | writers' p95 (ms) | errors |
|---|---|---|---|---|---|
| 12 | none | 63 / 12 | - | 60 / 29 | 0 |
| 12 | as shipped (once a minute) | 16 / 22 | 3.0 / 3.0 | 31 / 37 | 0 |
| 12 | written on every command | 100 / 56 | 72 / 39 | 50 / 27 | 0 |
| 24 | none | 29 / 23 | - | 107 / 174 | 0 |
| 24 | as shipped (once a minute) | 27 / 47 | 3.5 / 4.6 | 163 / 138 | 0 |
| 24 | written on every command | 119 / 41 | 63 / 27 | 105 / 51 | 0 |

As shipped, a heartbeat is one indexed read (3 to 5 ms p95 under that
load, mostly the machine) and one write per session per minute; the
differences between the "none" and "as shipped" rows are within the
machine's noise. Even written on every command, 24 processes saw no
error, wrote 957 to 959 of 960 heartbeats, and stayed far under the 500 ms
bound. `tests/test_hosts_race.py`, `HeartbeatCost`, keeps the worst case
(12 processes, every command) in the suite.

### Storage (migration v14)

Additive and idempotent (`CREATE TABLE IF NOT EXISTS`; nothing existing
changes): `host_sessions (project, host, session_id, pid, first_seen,
last_seen, demoted_at)`, key `(project, host, session_id)`, and
`pm_roles (project PRIMARY KEY, host, session_id, pid, since, how)`, both
deleted with their project. The preferred PM and the windows are project
prefs (`hosts.preferred_pm`, `hosts.connected_minutes`,
`hosts.pm_stale_minutes`), so `projects` is unchanged. Columns are in
`secret_columns.py` (session ids are identifiers), writers in
`text_mask.WRITERS`, both tables in `project_rename.TABLES`.

Events (Activity feed sentences in `hosts-pm.js`): `pm_claim` `{host,
session, how, implicit, replaced}`, `pm_demote` `{host, session, by_host,
by_session, why}`, `pm_release` `{host, session, by: self|you|forced}`,
`pm_force` `{host, session, command, pm_host, pm_session}`; and
`role_refused` (below, "Refused claims").

### Events name their host session (migration v20)

Every event carries `events.host_session`, the host session whose `pm`
command wrote it (`pmtool/event_host.py`, filled by `db._log`):
`<host>:<id>` (`codex:1a2b3c4d`), `<host>:<parent>/<id>` for a sub-agent
whose `PM_PARENT_SESSION` names a session recorded in the project (the
shape of its `host_sessions` row), or `<host>` alone for a host session
with no usable id. Ids are cut to 8 characters: every agent reads events
(`pm log --json`), and pm hands full ids only to the user and the PM
("What pm hands out" below). NULL for the user, scripts, the board server
(started from a host session, it still writes for the board's user) and
the processes pm starts (leads, `pm worker` runs, the assistant, the
product owner, the analyst), and for every event older than the
migration. It is recorded whether or not host recording is on (it is
history, not a permission), and it says what the environment said, like
the role itself ("Not covered"). So a report can tell which host started
a run from its `run_start` event (`scripts/host_trial_report.py`, step 7)
instead of guessing from who holds the PM role. The migration adds one
nullable column; `db._log` still writes an event without it to a
database that hasn't been upgraded yet.

### Refused claims

A host session that asks for the role and doesn't get it, by `pm pm
claim` or by a PM-only command's implicit claim, logs `role_refused`
`{host, session, pm_host, pm_session, reason, implicit}`
(`pmtool/claim_refusals.py`), as does a session with no id that runs a
PM-only command while someone holds the role (`session` null). One event
per session per 10 minutes, so a session that keeps trying is one line in
the Activity feed (`hosts-refused.js`), not one per command. It is not a
`pm_*` kind: those are the role's changes, and a refusal changes nothing.
"A second session was refused" (the hosts checklist, step 17) is now in
the data.

### Transcripts of host sub-agents

`pm run attach SLUG --transcript PATH` records a run's transcript, and pm
reads it only inside `transcripts.allowed_roots`: the database's folder,
the temp folders, Claude Code's `~/.claude/projects`, Antigravity's
`~/.gemini/antigravity*/brain`, and Codex's `$CODEX_HOME/sessions`
(`~/.codex/sessions` by default). For Codex, `pm run attach SLUG
--codex-thread ID` finds the thread's session file there
(`sessions/YYYY/MM/DD/rollout-<time>-<ID>.jsonl`, the newest when several
match) and records it. `pmtool/transcript_codex.py` reads its lines
(`session_meta`, `response_item` messages, reasoning summaries, function
calls and their output; `event_msg` for errors and token counts). The
reader follows Codex's published rollout format and is tested with
fixture files only; a line of another shape shows as plain output, never
dropped. Whether the id Codex's spawn tool returns for
a sub-agent names its session file is also unconfirmed, so the skill has
the worker attach its own transcript too, with `--codex-thread
"$CODEX_THREAD_ID"` (the hosts checklist, step 10, checks it).

### Tokens and cost of Codex runs

Codex records no cost, only token counts (checked on the session files of
a real Codex trial, codex-cli 0.172, December 2026: their shape, not their
content). In a session file each `event_msg` of type `token_count` holds
`info.total_token_usage`, the thread's running total (`input_tokens`,
`cached_input_tokens`, `output_tokens`, plus `reasoning_output_tokens`,
`cache_write_input_tokens` and `total_tokens`); `token_usage_record` lines
repeat them per model call; `turn_context` names each turn's `model`. A
sub-agent's file starts with its parent's history (a second
`session_meta`), but its counts are its own, from zero. `codex exec
--json` (the `codex` runner) ends each turn with `turn.completed` and that
turn's `usage`, and names no model. `input_tokens` includes the cached
ones.

pm shows the counts where it shows a run's cost
(`pmtool/run_usage.py`): in the transcript (`pm run transcript`, the
board's task sheet), a system item when the thread's turn completes, and
in `pm worker ps` for the `codex` runner (`tokens`, and `cost_usd`):
"Used 20,000 input tokens (15,000 cached), 1,000 output tokens; cost not
known for gpt-x". There is a cost only when the model registry has a price
for the model the run used, found by its registered name, model id or
Codex name (`options.host_alias.codex`): `options.price`, in US dollars
per million tokens, `{"input": ..., "cached_input": ..., "output": ...}`
(`cached_input` defaults to `input`; `pm model update NAME --option
'price={"input": 1.0, "cached_input": 0.1, "output": 8.0}'`). pm ships no
price; it never shows zero for an unknown cost. The cost is worked out
when the transcript is read, so a price set later applies to earlier
runs. The hosts checklist's step 11 then reads "works with limits: tokens
recorded, cost not known for MODEL".

## A running system on upgrade

Nothing needs to be set up. With the PM session, its squad leads and
workers running when this lands:

1. The next `pm` command of any of them migrates the database to v14 (two
   new tables). No role row exists, the preferred PM is `any`.
2. The PM session's next command (say `pm status`) records its heartbeat
   and shows "PM: nobody yet".
3. Its first PM-only command (`pm merge`, `pm run start`, ...) claims the
   role implicitly and runs; stderr says "this session is now the PM".
4. Squad leads carry `PM_AGENT`, so they are never recorded and keep
   running `pm merge --into squad/NAME`, `pm run start|finish`, `pm worker
   launch` and `pm recover --apply` as before (leads launched before the
   change have no `PM_SQUAD`, so any `squad/*` target is accepted).
5. The Agent-tool workers of a Claude Code PM share its session id; their
   `pm comment`, `pm test`, `pm kb ...` calls refresh the PM's heartbeat.
   `pm worker` runs and the request assistant are unaffected (their
   commands aren't PM-only).
6. The PM's next `/pm` (the new skill) runs `pm pm claim --json` first and
   gets `how: "held"`.

### What pm hands out about other sessions

A session *is* its id ("What a session is"), so a process that learns the
PM's id can set it and be the PM, and one that learns a Claude Code PM's
`CLAUDE_PID` can claim as its `successor`. pm doesn't hand these out to
any agent that asks: for a caller that is neither the user (no agent
marker) nor the PM session, `pm pm status --json`, `pm status --json` and
`pm orient --json` (`pm_role`), `pm host list --json` and a refused `pm pm
claim --json` show every other session's id cut to 8 characters, `pid:
null`, and `ids: "short"`; the text output only ever showed 8 characters.
The caller's own id (`you.session`) stays full (a Codex PM's sub-agent
line needs it). The user and the PM see full ids and the pid, as does the
board (the user's).

This makes impersonation less cheap; it doesn't prevent it. The PM's id
and pid are still in its own processes' environments (readable with `ps`
by any process of the same account) and in the database file, which any
local process can read. pm's identity model still trusts the local
processes of the user's account, as above.

## Codex: a PM needs .git writable

Everything pm does with branches writes the repository's git folder:
`git worktree add` (a branch under `refs/heads`, a folder under
`worktrees`), a worker's commits, `pm merge` (the base branch). Codex's
`workspace-write` sandbox keeps it read-only. In a real trial (codex-cli
0.172.0, `codex exec -s workspace-write` with the trial folder as a
writable root, 2026-12-03) every `git worktree add` failed with "fatal:
cannot lock ref 'refs/heads/pm/top-words': unable to create directory for
.git/refs/heads/pm/top-words"; the session worked in sibling clones, so
`pm test`, `pm review` and `pm merge` could not see the work and nothing
merged.

**What Codex's documentation says** (read 2026-12-02 on
learn.chatgpt.com, where developers.openai.com/codex now redirects; the
pages "Agent approvals & security", "Permissions", "Sandbox", "Rules",
"Non-interactive mode", "Developer commands"):

- "Agent approvals & security", *Protected paths in writable roots*: in
  the default `workspace-write` policy, "`<writable_root>/.git` is
  protected as read-only whether it appears as a directory or file", and
  when `.git` is a pointer file (`gitdir: ...`, as in every worktree) "the
  resolved Git directory path is also protected as read-only";
  protection is recursive. `.agents`, `.codex` and `.aws` are protected
  the same way. So adding folders as writable roots (`--add-dir`,
  `sandbox_workspace_write.writable_roots`) never makes `.git` writable,
  and a Codex sub-agent working in a worktree can't commit either.
- "Non-interactive mode": `codex exec` runs in a read-only sandbox by
  default; `--sandbox workspace-write` allows edits (with the rule
  above); `--sandbox danger-full-access` "only in a controlled
  environment"; `--full-auto` is no longer supported.
- Approvals: with `on-request` (the interactive default for a
  version-controlled folder, the `Auto` preset) "Codex asks for approval
  to edit files outside the workspace or to run commands that require
  network access"; an approved escalation runs that command outside the
  sandbox.
- "Rules": a `prefix_rule(pattern = [...], decision = "allow")` in
  `~/.codex/rules/*.rules` runs matching commands "outside the sandbox
  without prompting". `codex exec` has `--ignore-rules` to skip them, so
  it reads them.
- "Permissions" (beta): permission profiles (`default_permissions`,
  `[permissions.<name>]`) replace the older settings, and are ignored
  when `--sandbox` is passed or `sandbox_mode` is set in any loaded
  config. Extending `:workspace` "keeps the workspace root's `.git`,
  `.agents`, `.codex`, and `.aws` paths read-only unless you explicitly
  override those rules"; "more specific entries override broader
  entries" and `write` beats `read`.

**What lets a PM session write `.git`, and what each costs:**

| setting | interactive (`codex`) | headless (`codex exec`) | what it costs |
|---|---|---|---|
| `workspace-write` alone (the trial) | no: `.git` stays read-only | no | nothing works: pm says so (below) |
| `workspace-write` + `on-request` approvals, approving each git or `pm merge` command | yes, one approval per command | no: nobody can approve | each approved command runs with no sandbox at all (whole disk, network); many prompts |
| a rule `prefix_rule(pattern = ["git"], decision = "allow")` (and one for the `pm` command, which runs git itself) | should work, no prompts | should work | every `git` and `pm` command runs outside the sandbox, with what they can start: git hooks and config (`core.fsmonitor`, aliases), `pm test`'s test command. A command written with a variable in front (`PM_PARENT_SESSION=... pm ...`) isn't split, so the rule doesn't match it |
| a permission profile extending `:workspace` with `".git" = "write"` under `[permissions.<name>.filesystem.":workspace_roots"]`, and no `--sandbox` | should work | should work (`-c default_permissions=...`, no `-s`) | the smallest: only `.git` is added. But a written `.git` is a way out of any sandbox: a hook or a config line written there runs, unsandboxed, the next time you run git yourself |
| `--sandbox danger-full-access` (or `--dangerously-bypass-approvals-and-sandbox`) | yes | yes | no sandbox and, with `-a never`, no approvals: the whole disk and the network. Codex's docs: only in an isolated runner or container |

What the documentation confirms: that `.git` (and a worktree's resolved
git folder) is read-only under `workspace-write` whatever the writable
roots; that `danger-full-access` has no sandbox; that `codex exec`
defaults to read-only; that an allow rule runs a command outside the
sandbox. What it does **not** confirm, and needs a real probe: whether a
profile's `".git" = "write"` actually lifts the protection (no example
in the docs does it), and whether it covers a worktree's resolved git
folder under the main repository's `.git`; whether `codex exec` honours
an `allow` rule with no one to approve; and whether a Codex session
offers an escalation by itself when a git write fails. Until the probe
below passes, the one setting known to work for a Codex PM is
`danger-full-access`, run on a project you trust.

**So a Codex PM session runs with full access** (`codex -s
danger-full-access`, or `codex exec -s danger-full-access`; SkillPM's
decision of 2026-12-03, docs/spikes/mixed-model-routing.md, 3.3): it must
write `.git` to make worktrees and merge, and every process it starts,
`pm worker launch` workers included, runs inside whatever sandbox the
session has. Run it on a project you trust.

The probe (the user runs it, or allows the PM to; it starts a real
`codex exec` on their login, in a throwaway folder):

```sh
P="$(mktemp -d)" && git init -q "$P/repo" && git -C "$P/repo" config user.name probe &&
  git -C "$P/repo" config user.email probe@example.invalid && git -C "$P/repo" commit -q --allow-empty -m init
codex exec --json -C "$P/repo" --add-dir "$P" \
  -c 'permissions={pmgit={extends=":workspace", filesystem={":workspace_roots"={".git"="write"}}}}' \
  -c 'default_permissions="pmgit"' \
  'Run these three commands one at a time and report each exit code: git worktree add ../wt -b probe; git -C ../wt commit --allow-empty -m probe; git -C ../wt log --oneline -1' \
  > "$P/probe.jsonl" 2>&1
grep -o '"exit_code":[0-9]*' "$P/probe.jsonl"; grep -c 'cannot lock ref\|Operation not permitted\|Read-only' "$P/probe.jsonl"
```

It passes when the three `command_execution` items end with
`"exit_code":0` and none of the errors appears. `cannot lock ref` on
the first command means the profile didn't lift the protection;
a failure only on the commit means the worktree's resolved git folder
stays protected (workers in worktrees can't commit). If your
`~/.codex/config.toml` sets `sandbox_mode`, the profile is ignored
("Permissions"): the probe then fails like the trial. Remove the folder
afterwards (`rm -rf "$P"`).

**What pm does about it:** `pm orient` (the skill's first step) checks
that the repository's common git folder takes a file (an `access(2)` call,
then one temporary file created and removed at once; nothing is left) and,
when it doesn't, prints one line right after the repository's lines
(`repo:`, `base:`, `dirty:`):

> pm can't write this repository's git folder (<path>): Codex's
> workspace-write sandbox keeps .git read-only even in a writable folder,
> so worktrees, commits, review and merge will all fail. Fix: restart the
> session with .git writable (SkillPM's docs/hosts.md, "Codex: a PM needs
> .git writable") or fix the folder's permissions; start no workers, and
> never work in clones, until `pm orient` stops saying this.

(outside Codex the cause reads "the likely cause is a host sandbox that
keeps .git read-only (Codex's workspace-write does), else the folder's
permissions"). `--json` has it as `git_not_writable` `{path, reason,
host, message}`, null when the folder is writable
(`pmtool/git_writable.py`, `tests/test_git_writable.py`). The skill tells
a PM that sees it, or whose worktree creation fails, to stop and report
instead of working in clones or copies.

## Codex: launched workers

A task routed to a Codex model starts as a Claude Code PM's `pm worker
launch` worker (and as a Codex PM's own sub-agent when the model has a
Codex name; `pm route --sprint` says which). `pm worker launch` on the
`codex` runner runs (`pmtool/worker_runtime.py`, `pmtool/codex_sandbox.py`):

```
codex exec [--model <model-id>] --cd <worktree> --sandbox danger-full-access --json --skip-git-repo-check -
```

The brief goes on stdin. `--model` is passed only when the model has a
model id (else Codex uses its own default). No approval flag: `codex exec`
is non-interactive. `--max-turns` does not apply (the dry run says so);
the time limit below does. `--ephemeral` is not passed, so Codex keeps its
own session file under `~/.codex/sessions`.

**No sandbox by default.** A model's `options.sandbox` unset or `none` (what
`pm model discover codex --register` and the `codex` preset write) means
`--sandbox danger-full-access`: the worker can commit on `pm/<slug>` in
its worktree like every other worker. Under `workspace-write` it can't:
Codex keeps `.git` read-only, and a worktree's git folder is inside the
main repository's `.git` ("Codex: a PM needs .git writable"). `pm model
show` and the dry run say it:

> sandbox: none: a Codex worker on this model runs with your full file and
> network access
>
> A Codex worker runs with your full file and network access: only its
> brief's rules, pm's role checks and the review stand between it and the
> rest of your machine, as for a Claude worker.

What confines it, then, is what confines every worker: its brief's rules
(its worktree only; no push, merge or change to the base branch; the task
store only through `pm`, never a pm home other than its own); pm's role
checks (the child gets `PM_AGENT=1` and `PM_WORKER_TASK`, and the host's
session variables are dropped, so pm-only commands such as `pm merge`, `pm
run finish` and `pm worker launch` are refused to it); the agent guard
(docs/agent-guard.md); and the PM's review, since only `pm merge` lands
its branch.

**A sandbox, if you want one:** `pm model update NAME --option
sandbox=workspace-write` (or `read-only`). The launch then goes on, saying
first (stderr, and `warning` in `--json`): "sandbox workspace-write: Codex
keeps .git read-only there, so this worker can't commit; its work stays
uncommitted in <worktree> and pm can't review or merge it" (`read-only`
adds "and can't change files"). Any other value is refused when it is set
and before a launch creates anything.

**Login.** Before it claims the task, `pm worker launch` runs `codex login
status` (20 seconds at most; it reads the saved login and starts no
session). A non-zero exit refuses the launch with nothing claimed or
created: "codex is not logged in (`codex login status` exited 1): run
`codex login` at your terminal, or store a key with `pm model set-key
NAME`". Skipped when a key is stored (the worker gets it as
`CODEX_API_KEY`) or `options.command` replaces the command line. `pm model
test NAME` prints the `codex` program and version, `login: logged in` or
`not logged in` (exit 1), and whether the model id is in Codex's catalog.

**Time limit.** Every launched worker, on any runner, stops at
`--max-minutes N`, else the model's `options.max_minutes`, else 90 minutes
(1 to 1440): SIGTERM to its process group, SIGKILL 10 seconds later. Its
run is closed `failed`, `stop_reason` `time_limit`, verdict "pm worker:
stopped at the time limit (90 minutes)". The PM reports it and does not
relaunch the same brief as it was.

**Its end.** The detached wrapper records the exit and closes the run as
soon as the runner ends. It can do this with both the board and the PM
session closed. Exit 0 closes the run as `ok`. If the branch gained
commits since launch, the card moves to Review, owned by the PM, with
"worker ended (exit 0, N commits): ready for review". Without a new
commit it stays In progress, owned by the PM, with "worker ended without
a commit: look at its worktree".

A failed run stays In progress, owned by the PM, with the failure in
its note and verdict. A non-zero exit quotes the runner's own last error,
for example `pm worker: exited with an error (exit 1): "The 'gpt-5-codex'
model is not supported when using Codex with a ChatGPT account."`.
When the error names the run's model id, the verdict also suggests
`pm model discover codex`. Automatic handoff respects cards moved since
launch and cards owned by you.

`pm request wait` reports the end once in `needs_pm.workers_ended`, with
the card's current status. In Review it says "task is in review". The PM
can read the closed run with `pm run list <slug>`, inspect its transcript
with `pm worker logs <slug>`, and land the reviewed branch with
`pm merge <slug>`.

**Which models: Codex says.** `pm model discover codex` reads the catalog
the installed Codex CLI chooses from (`codex debug models`, refreshed for
your login; `--bundled`, the one shipped with the binary, when that fails,
and it says so). It runs no model and costs nothing. It lists each model
as `new`, `registered as NAME`, `taken` or `can't register`, and the
registered `codex` models the catalog lacks. `--register` (the PM's or
yours, refused to workers and leads) adds each new one: name and model id
the slug, provider `openai`, runner `codex`, host alias `codex=<slug>`,
sandbox `none`, no key and no price. It never changes, renames or removes
a model already there. A discovered model is "unverified: from Codex's
catalog, no run yet" until a `pm worker launch` run on it exits 0. Nobody
types a Codex model id; `pm model add NAME --preset codex [--model-id ID]`
is for a model the catalog doesn't list.

**Tokens and cost** are counted from the transcript as in "Tokens and cost
of Codex runs" above: `pm worker ps` reads "Used 244,607 input tokens
(234,368 cached), 1,316 output tokens; cost not known for gpt-6.2-astra"
until you set the model's `options.price`.

**Slots.** A Codex model can have worker slots of its own beside
`max_workers` (`pm project slots gpt-6.2-sol 4`); a launch on a model whose
own slots are all in use is refused before anything is created.

## Squad leads on Codex

A squad's lead can run as a headless Codex session instead of a Claude
Code one (task squad-lead-on-codex; `pmtool/squad_lead_codex.py`). Only
Codex: Antigravity leads are not built.

**Which host.** Each squad has a lead model: `pm squad update NAME
--lead-model gpt-6.2-sol` (`-` clears it), or Lead model on the squad's
page (`POST /api/squads/<project>/<name>/lead-model`). It is a project
pref, `squad.<name>.lead_model`, so no migration. A launch runs the lead
on `pm squad launch --model`, else the lead model, else the squad's
`worker_model` (as before). A registered model on the `codex` runner (its
`runner`, or provider `openai`/`openai-compatible`) makes it a Codex lead;
any other name runs `claude -p` as it always did, so nothing changes for a
squad with no lead model. A resume, a wake and a board Resume keep the
host the session started on (a `--model` on another host is refused: a
session can't change host). QA at sprint end starts the QA squad with
`pm squad launch` (or a resume), so it runs on the QA squad's lead model.

**How it starts.** The same path as a Codex worker (`pm worker
launch`, "Codex: launched workers" above): the executable through the
agent guard (`$PM_CODEX_BIN`), the `codex login status` check unless the
model has a stored key (then `CODEX_API_KEY`), the model id from the
registry only, the model's sandbox setting (none by default: the user's
decision, so the lead can merge and commit), and `worker_wrap.py` with the
time limit:

```
codex exec [--model <model-id>] --cd <repo> --sandbox danger-full-access --json --skip-git-repo-check -
```

The prompt goes on stdin from a file next to the lead's log
(`<name>-<session>-<run>.prompt.md`, mode 600): `$pm squad-lead NAME:
<goal>` (Codex names the skill with `$pm`), the messages written before
the launch, then the lead's rules, which a Claude lead gets as its system
prompt (Codex has no such flag). The wrapper's `--then` runs `pm squad
wake NAME --after-run EXIT_FILE` when it ends, as for a Claude lead. The
lead's environment is a worker's (`worker_runtime.child_env`) with
`PM_SQUAD=NAME` and `PM_LEAD_MODEL=<its model>`; `PM_CLAUDE_BIN` is never
read, so a Codex lead starts no `claude`.

**Session and resume.** pm can't choose a Codex session id, so pm's own id
(a UUID) names the lead's logs and is the squad's `lead_session`; the Codex
thread id is read from the log's `thread.started` line (stored on the
next resume as `thread`). `pm squad resume`, a wake and the board's Resume
run `codex exec ... resume <thread> -` with the resume message and the
rules again. A lead whose log names no thread can't be resumed: pm says to
launch a new one.

**Stop, liveness, the after-run check.** Unchanged: the squad's pid is the
wrapper's; `pm squad stop` sends SIGINT, SIGTERM, SIGKILL to its process
group. The after-run check counts a Codex run as having taken a turn once
its log has an `item.completed` line; one that ends before that gives its
messages back and says so in the thread, as for a Claude lead.

**Messages.** The same two ways. A running lead runs `pm next`, `pm squad
show` and the other lead commands between tasks; pm knows it as the lead
of its squad from `PM_AGENT` and `PM_SQUAD`, whatever its host, and leads
their output with its unread messages. A stopped lead is woken by the
write (`pm squad wake`), which resumes its Codex thread with the messages
in its prompt; a wake that fails (no `codex`, not logged in, no thread)
is a notice in the thread.

**Its workers.** A Codex lead can't use Claude Code's Agent tool, so it
starts its workers the way the PM starts Codex workers: `pm worker launch
SLUG --brief FILE`. Codex's own sub-agents were the
rejected alternative: pm would not see them as runs, slots or transcripts.
`pm worker launch` and `pm worker stop` were already allowed to a lead
(`pm_gate.PM_ONLY`, `pm-or-lead`); now a lead may run them only for its own
squad's tasks, and a launch only while the squad has fewer open runs than
its `max_workers` (`pm_gate.lead_worker_refusal`, checked again under the
launch claim). A task routed to a model that runs only through a host's
sub-agent tool (runner `agent`, such as `opus`) runs on the lead's own
model (`PM_LEAD_MODEL`), and the launch says so. Launched workers run in
their own session: stopping the lead doesn't stop them. The lead waits
with `pm worker wait --squad NAME` (exit 0 when one ends, at once when
none runs, exit 1 after `--timeout`, default 300 seconds); its rules tell
it to give that command a long enough timeout.

**What differs from a Claude lead.** Said in one sentence on the squad's
page and in `pm squad ps`: "This lead runs on Codex: pm stops it at its
budget of $20 a run (its own tokens at the registry's price plus its
workers' cost, checked every 30 seconds) or at its time limit (90
minutes)." With no budget: "This lead runs on Codex with no cost cap: pm
stops it only at its time limit (90 minutes)." `--max-turns` does not
apply; the time limit is `--max-minutes`, else the model's
`options.max_minutes`, else 90, and a lead stopped at it ends with
`stop_reason` `error`. Its cost is its log's tokens priced from the
registry (`options.price`), else "cost not known". Its log is `codex exec
--json` lines: `pm squad logs NAME` summarizes them as `pm worker logs`
does, and the session totals (turns, denials) stay empty. No permission profile:
`--trust` and `--allow` don't apply to a Codex lead (it runs with the
user's full access, as a Codex worker does).

**Its cost cap** (`pmtool/lead_cost_cap.py`). Codex has no
`--max-budget-usd`, so pm enforces a Codex lead's `--budget` (or, for the
QA squad, the project's QA cap) itself, from what it already reads, with
no model in the loop:

- *What counts:* what this run of the lead spent: its own tokens, read
  from its log after the byte offset where the run started and priced
  from the registry, plus the cost of each worker it launched with `pm
  worker launch` during the run (the run's `run_start` event records
  `lead_squad`): a Claude worker's `total_cost_usd`, a Codex worker's
  tokens at its model's price. A running Claude worker counts what its
  log has said so far.
- *This run:* one launch, resume or wake, as a Claude lead's
  `--max-budget-usd` holds for one `claude -p` process: a resume starts
  again from zero, with the budget it was started with.
- *Who notices:* the wrapper pm already runs around the lead
  (`worker_wrap.py`, which holds the time limit) runs
  `pmtool/lead_cost_check.py` every 30 seconds while the lead runs
  (`--check`, `--check-every`). At the cap it stops the lead as at the
  time limit (SIGTERM to its process group, SIGKILL after 10 seconds), the
  exit record has `cost_cap` (what was spent), and the lead's
  `stop_reason` is `budget`, a Claude lead's: "stopped at the budget cap
  (pass a higher --budget)", or the QA cap's words for the QA squad. This
  runs whether or not anyone runs a command or opens the board, so the cap
  holds within 30 seconds of spending; the wrapper's check was chosen over
  the board's poll, `pm squad ps` or the after-run check, which run only
  when someone looks or after the lead ended. The after-run wake does not
  run after such a stop. Workers already running keep running (they have
  their own session, as when a lead is stopped by hand); their cost still
  counts.
- *Worker launches:* `pm worker launch` by the lead checks the same sum
  first and, at the cap, is refused: "`pm worker launch SLUG` is refused:
  squad NAME's lead has spent $X of its $Y budget this run (its own tokens
  and its workers' cost), so pm stops it and starts no more of its
  workers". Under a cap, a worker on a model whose cost pm can't count (a
  Codex model with no price, a command runner) is refused too
  (`pm_gate.LEAD_WORKER_UNPRICED`).
- *No price:* a capped launch, resume or wake on a Codex model with no
  price is refused before anything starts, in one sentence naming the
  missing price and `pm model update MODEL --option 'price={...}'`. Only
  the user, at a terminal, may run it anyway, with `--no-budget` and an
  explicit `--max-minutes N` (then the time limit is all that stops it);
  an agent is refused, as the QA cap refuses an agent's `--no-budget`.
- *Shown:* `pm squad ps` and the squad's page add "This run spent $X of
  its $Y budget ($A the lead's tokens, $B its N workers)." (`lead_host.spend`
  in `GET /api/squads`).

**Not checked with a real Codex.** The tests use a fake `codex`. The
`resume <thread>` form after `exec`'s options follows the Codex CLI's
non-interactive docs; the first real run on the QA squad is the user's.

## Not covered

- **A session is its id, taken from the environment.** Any local process
  that sets the PM's id (`CODEX_THREAD_ID`, `CLAUDE_CODE_SESSION_ID`,
  `ANTIGRAVITY_CONVERSATION_ID`) is the PM to pm, and one with the PM's
  `CLAUDE_PID` is its successor; `PM_AGENT=1` without `PM_WORKER_TASK`
  makes a process a squad lead. pm no longer hands those ids to other
  agents ("What pm hands out" above) but doesn't verify them: this limit
  is open.

- A Codex or Antigravity sub-agent is tied to its PM only by what it
  says (`PM_PARENT_SESSION`, set from the skill's brief); one that leaves
  it out counts as another session of its host.
- **A Claude Code sub-agent is the PM to pm.** A sub-agent started with
  the host's own Agent tool (not `pm worker`) inherits the host's
  session id and has the same environment as the main session's shells
  (checked on 2026-12-01: "Sub-agents that share their parent's id"), so
  pm sees it as the PM session, PM-only commands and `--author pm`
  included, and `hosts.SUBAGENT_MARKERS` stays empty. Setting
  `PM_PARENT_SESSION` would not help: pm ignores it when it names the
  session's own id, and a sub-agent could leave it out. What limits the
  harm is convention, not a check: the PM's worker brief tells workers to
  write to the task store only through `pm` and to run every `pm`
  command, test and server with a temp `PM_DB`. A sub-agent that ignores
  its brief can run PM-only commands on the real database as the PM:
  this limit is open.
- `pm prefs set|unset` refuses agents the `hosts.*` keys (pointing at
  `pm pm set`) and pm's launch claims, `launch.*`
  (`pmtool/prefs_cli.py`, `AGENT_REFUSED`). The board's `PUT /api/prefs`
  is the user's and takes `hosts.*`; it refuses `launch.*`, which are
  internal (`prefs.INTERNAL_PREFIXES`: left out of `GET /api/prefs` and
  of `pm prefs list` unless `--all`). An agent must not call the board's
  API anyway (skills/pm/SKILL.md).
- Several machines sharing one database are out of scope (one machine,
  docs/db-spike.md).
