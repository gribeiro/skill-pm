# Spike: running squad leads as headless Claude Code sessions

Date: 2026-11-26. Claude Code 2.1.332 (`claude --version`), macOS.
Goal: find out whether a supervisor PM can run each squad lead as a separate
`claude -p` session, and what the launch, stop, resume and messaging contract
should be for `pm squad launch`.

## Setup and safety

- Every session ran in a throwaway git repo made with `mktemp -d -t squadspike`
  (`git init`, one empty commit), with `PM_DB=$T/pm.db`. The `pm` CLI honoured
  it: `pm status` created `$T/pm.db` and reported `(project not in the DB yet)`.
  The real `~/.claude/pm/pm.db` was not touched.
- No `--dangerously-skip-permissions` and no `bypassPermissions`. Permission
  modes used: `dontAsk` (all runs but one) and the user's default (`auto`, from
  `~/.claude/settings.json`), in one run with no `--permission-mode` flag.
- Every run was wrapped in `timeout 300` (or less) and had `--max-turns N`. The
  flag isn't listed in `claude --help` but it is accepted.
- 9 sessions in total: 8 on `--model haiku`, 1 on `--model opus` (a resume).
- `docs/spike/summarize_stream.py` is the throwaway parser used to read the
  stream-json logs below.

Command skeleton used throughout (`$T` = the temp dir, cwd = `$T/repo`):

```sh
export PM_DB=$T/pm.db
timeout 300 claude -p "<prompt>" --model haiku --max-turns 12 \
  --output-format stream-json --verbose --strict-mcp-config \
  --tools "Bash,Read,Write,Edit,Agent,ListAgents,SendMessage" \
  --permission-mode dontAsk \
  --allowedTools "Bash(git *)" "Bash(python3 *)" "Bash(pm *)" Read Write Edit Agent ListAgents SendMessage \
  < /dev/null > $T/lead.jsonl 2> $T/lead.err
```

## 1. Non-interactive runs, output formats, session ids

**Yes. `claude -p` runs, does the work and exits with code 0.** A small task
takes 4 to 10 s of wall time on haiku.

```sh
SID=d52c1fc8-f1d8-4954-bc11-57169ef94552
timeout 300 claude -p "Create a file hello.txt containing 'hi', then run git status --short ..." \
  --model haiku --session-id $SID --output-format json --max-turns 8 \
  --permission-mode dontAsk --allowedTools "Bash(git *)" Write Read > e1.json
# exit=0 secs=9
```

The output formats:

- `text` gives only the final answer. It isn't enough for a supervisor.
- `json` gives one object at exit:
  `{"type":"result","subtype":"success","is_error":false,"num_turns":3,"session_id":"d52c…","total_cost_usd":0.0047,"duration_ms":6648,"permission_denials":[…],"terminal_reason":"completed","subagent_stats":{…},"result":"…"}`.
  It's good for short one-shot calls, but nothing is written until the session exits.
- `stream-json` needs `--verbose` and writes one JSON event per line, as the
  session runs. **This is the format to use for squad leads.** The first line is
  `{"type":"system","subtype":"init",…}`, with `session_id`, `tools`, `skills`,
  `slash_commands`, `agents`, `permissionMode`, `model`, `cwd` and
  `messaging_socket_path` (for example `/tmp/cc-socks/97863.sock`). Then come
  `assistant` and `user` messages (tool calls and results; subagent events carry
  `parent_tool_use_id`), `system` events (`task_started`, `task_progress`,
  `task_notification`, `permission_denied`, `background_tasks_changed`),
  `rate_limit_event`, and one or more `result` events.

**A session can emit more than one `result` event.** When background subagents
finish, or a cross-session message arrives after the first turn ends, the session
wakes up, runs another turn and emits another `result`. The process exits only
once nothing is pending. The supervisor should treat "process exited" plus "last
`result` line" as the final state, not the first `result`.

> **Corrected 2026-11-27:** real squad runs did not behave like this; see
> [What real runs showed](#what-real-runs-showed-2026-11-26-to-27) at the end.

Session ids and resume:

- `--session-id <uuid>` sets the id up front. The supervisor can make the UUID
  itself and store it before launch; it shows up as `session_id` in every event.
- `--resume <uuid>` continues it:

  ```sh
  timeout 300 claude -p "What file did you create earlier? Now: (1) use the Agent tool ..." \
    --model haiku --resume $SID --output-format stream-json --verbose ...
  # result: "- **Earlier file:** I created `hello.txt` containing `hi` ... in the previous turn"
  ```

  The session keeps its id across resumes. `--fork-session` would give it a new one.
- `--name squad-b` sets the display name, which is also the address other
  sessions use with `SendMessage` (see 6).
- Transcripts are written to `~/.claude/projects/<cwd-slug>/<session-id>.jsonl`
  (here `-private-var-folders-…-squadspike-…-repo/`), plus a per-session folder
  for subagent transcripts. `--no-session-persistence` turns this off, but then
  the session can't be resumed.
- Pass stdin `< /dev/null`. Without it, `-p` prints
  `Warning: no stdin data received in 3s, proceeding without it` and waits 3 s.

## 2. Skills in headless sessions

**Yes. The user-level `pm` skill loads, and `/pm …` works as the prompt.** The
init event of every headless run lists `"skills": ["pm", …]` and
`"slash_commands": ["pm", …]`. That is the `~/.claude/skills/pm` symlink.

```sh
timeout 300 claude -p "/pm status" --model haiku --output-format stream-json --verbose \
  --max-turns 10 --strict-mcp-config --tools "Bash,Read,Write,Edit,Agent,Skill,Glob,Grep" \
  --permission-mode dontAsk --allowedTools "Bash(git *)" "Bash(python3 *)" "Bash(pm *)" Read Write Edit Agent Skill
# lead CALL Bash {"command": "pm orient --json; echo \"---\"; pm recover --json", ...}
# RESULT "**PM status: no project set up yet for this repo.** ... base is `master` ..."
```

The session followed the skill's own steps (`pm orient --json`, `pm recover`), so
it got the skill body with `$ARGUMENTS` = `status`. I did not test
`--append-system-prompt-file skills/pm/SKILL.md`, because `/pm` already works. It
remains a fallback for running a different skill version, or with `--bare` or
`--disable-slash-commands`. With `--bare`, the help text says skills still
resolve through `/skill-name`, but auth then has to come from `ANTHROPIC_API_KEY`
(no OAuth or keychain), so `--bare` isn't usable on this subscription login.

## 3. Subagents from a headless session

**Yes. A headless session can start subagents with the Agent tool, in the
foreground or in the background.**

Foreground (`e2`): the lead called `Agent`, the subagent wrote `sub.txt`
(`from sub` on disk), and the lead got the hand-back and carried on. Result:
`subagent_stats: {"spawned":1,"requested":{"foreground":1},"completed":1}`.

Background (`e4`): the prompt asked for `run_in_background: true`, a subagent
that sleeps 25 s and then writes `bg.txt`, and then to end the turn without
waiting.

```
lead CALL Agent {... run_in_background ...}
lead RESULT "Async agent launched successfully. agentId: a924c1d92a999ff3d ..."
lead CALL Bash {"command": "curl --version"}  -> denied (see 4)
RESULT #1  turns=4  "(2) Background subagent started ..."        <- first turn ends
sub  CALL Bash python3 -c "import time; time.sleep(25)"
sub  CALL Write bg.txt
SYS task_notification completed
RESULT #2  turns=1  "The background subagent finished ..."      <- woken by the notification
# process exit=0 after 34 s; bg.txt = "bg done"
```

So **background subagents don't block the lead's turn, but they do keep the `-p`
process alive** until they finish. Then the lead gets one more turn to react.
That is the behaviour a squad lead needs. The subagents got the same `dontAsk`
plus allow-list as their parent: the subagent's `Bash(python3 *)` and `Write`
calls were allowed. The `subagent_stats.refused` block has `depth_limit`,
`concurrency_limit` and `budget` counters, which means there are limits on
subagent depth and count. None were hit here.

> **Corrected 2026-11-27:** "that is the behaviour a squad lead needs" was wrong: in real
> squad runs the lead's session ended with its turn and its background
> workers died with it; see
> [What real runs showed](#what-real-runs-showed-2026-11-26-to-27) at the end.

## 4. Permissions

**Minimal working combination (tested):**

```
--permission-mode dontAsk
--tools "Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage"
--allowedTools "Bash(git *)" "Bash(python3 *)" "Bash(pm *)" Read Write Edit Glob Grep Agent Skill ListAgents SendMessage
--strict-mcp-config
```

With this, the lead ran `git status`, `python3 -c …`, `pm status`,
`pm orient --json`, wrote and edited files, started foreground and background
subagents, and sent and received cross-session messages. It never prompted and
never hung.

Each flag does a different job:

- `--allowedTools` only pre-approves calls. It doesn't hide tools. Without
  `--tools`, the `e2` init still listed every tool and every MCP tool from the
  user's account (Gmail, Drive, Calendar, Docs, and so on).
- `--tools` sets which built-in tools exist at all.
- `--strict-mcp-config` with no `--mcp-config` drops all MCP servers
  (`"mcp": []`).
- `dontAsk` denies anything not pre-approved.
- **Always pass `--permission-mode` explicitly.** In run `e8` there was no
  `--permission-mode` and only `Bash(git *)` was allowed. The session inherited
  the user's `defaultMode: "auto"` from `~/.claude/settings.json`, and the
  auto-mode classifier let it run `ls` and `Write` (`permission_denials: []`).
  That works, but it isn't deterministic, and it depends on the user's settings.

**When the session hits a tool it isn't allowed, it fails fast and the model
works around it.** Nothing hangs and nothing is skipped silently:

- `e1`: the model chained `printf 'hi' > hello.txt && git status --short && echo
  "---" && ls -la`. The whole compound command was denied, because `ls`, `echo`
  and the redirect aren't covered by `Bash(git *)`. The model then used the
  `Write` tool for the file and said it couldn't run `ls`.
- `e4`: `curl --version` got the tool result `Permission to use Bash has been
  denied because Claude Code is running in don't ask mode…` plus a
  `system/permission_denied` event.

Every denial is also listed in the result's `permission_denials` array, with the
full tool input. The supervisor can surface these. Note that `pm orient --json;
echo "---"; pm recover --json` was allowed in `e3`, so some plain builtins like
`echo` seem to be accepted inside a chain. Don't rely on that. The squad-lead
prompt should tell the lead to run one command per Bash call.

Other modes. `acceptEdits` and `--permission-prompts none` are documented
alternatives ("anything that would prompt is denied automatically") that I
didn't test. `dontAsk` already gives the right behaviour. `auto` works as shown
above, but isn't deterministic.

## 5. Process control

Background launch (`e5b`):

```sh
nohup timeout 300 claude -p "You are squad lead B ..." --session-id $SIDB --name squad-b \
  --output-format stream-json --verbose ... < /dev/null > $T/e5b.jsonl 2> $T/e5b.err &
echo $!     # 722 = the `timeout` wrapper; the claude process is its child, 724
```

- **pid:** `$!` is the pid of the wrapper (here `timeout`). Get the claude pid
  with `pgrep -f "session-id $SID"`, or skip the wrapper. `pgrep -f` takes a
  regex, so escape `(`.
- **Logs:** the stdout `.jsonl` grows as the session runs. `tail -f` works on it.
  stderr stayed empty in every run except for the stdin warning.
- **SIGTERM** (sent to claude pid 724 while a background subagent was in the
  middle of a 90 s `sleep`): the process and its tool child exited within about
  2 s. The subagent's Bash call was recorded as `"Exit code 137"`,
  `keepalive.txt` was never written, and **no `result` event was emitted for
  the interrupted work**. The log ends on that tool result. The transcript
  stayed resumable.
- **SIGINT** (`e7`, sent during a foreground 60 s Bash call): a clean stop. The
  log ends with `{"type":"user",…"[Request interrupted by user for tool use]"}`
  and then a final
  `{"type":"result","subtype":"error_during_execution","is_error":true,"terminal_reason":"aborted_tools"}`.
  The `sh -c` wrapper recorded exit code **0**, so the exit code doesn't show
  that the session was interrupted; the `result` line does. The tool's child
  process was killed (`pgrep` found nothing afterwards).
- **Resume after a kill** (`e6`, opus): `claude -p "You were stopped ..." --model
  opus --resume $SIDB ...` worked under the same `session_id`, and the model can
  be changed on resume. The lead remembered its work ("Later squad-a sent me
  'hello from A'. I wrote that exact text to msg.txt ... The subagent was
  stopped before it finished. keepalive.txt doesn't exist") and then wrote
  `resumed.txt`. **Killed background subagents are not restarted on resume.** The
  lead has to re-check its tasks (`pm recover`) and start the work again.
- Not tested: the built-in `claude --bg` / `claude agents` / `claude stop <id>` /
  `claude logs <id>` / `claude attach <id>` background manager. It looks like a
  ready-made alternative, but it is aimed at interactive sessions (attach), and
  its interaction with `-p`, stream-json logs and `dontAsk` is unknown. It's worth
  a follow-up spike.

## 6. Communication between supervisor and leads

- **The shared SQLite DB through `pm`:** works. A headless lead ran `pm status` and
  `pm orient --json` with `Bash(pm *)` allowed, against the `PM_DB` from its
  environment. Two leads and a supervisor writing at the same time was not
  tested here. That is SQLite locking, which `pm` already relies on with
  parallel workers.
- **`ListAgents` works headless.** It returned
  `This session is repo-66 [875182] — the name other sessions use to message it`
  and the peer sessions on the machine, **including the user's own interactive
  sessions** (`vibekanban-3b … busy`, `ncm-6e`, `dory-b0`, `shiren6-83`). A
  headless session started with `--name squad-b` showed up as
  `squad-b [14c081] · interactive · busy`.
- **`SendMessage` between two headless sessions works in both directions.** Lead A
  (`--name squad-a`, `--tools "ListAgents,SendMessage"`) sent `hello from A` to
  `squad-b [14c081]`:
  `{"success":true,"message":"… → squad-b (another Claude session on this machine; in that session's inbox, not yet read by its Claude …)"}`.
  B was idle, waiting on its background subagent. It woke up, wrote `msg.txt` =
  `hello from A` and replied with `SendMessage {"to": "uds:/tmp/cc-socks/2358.sock", "message": "ack from B"}`.
  A, which hadn't exited yet, got a second turn: `squad-b replied "ack from B"`.
  **A message only wakes a session whose process is still running.** A session
  that has exited needs a `--resume` with the message as the prompt.
- **Not tested: interactive supervisor to headless lead.** The `SendMessage` tool
  docs say "a session running in a different permission mode than yours holds
  cross-session messages for its user's approval (and may let them expire)". The
  supervisor (an interactive session in `auto` mode) and a `dontAsk` lead are in
  different modes, so messages between them may be held for approval, and nobody
  can approve them in a headless lead. I didn't send from this worker, because a
  subagent's sends go out under its parent session's address and the reply would
  have landed in the real PM conversation.

## 7. Cost, duration, limits

| Run | Model | What | Wall time | Cost |
|---|---|---|---|---|
| e1 | haiku | write file + denied Bash | 9 s | $0.0047 |
| e2 | haiku | resume + foreground subagent + pm/python3/git | 10 s | $0.0097 |
| e3 | haiku | `/pm status` | 10 s | $0.0054 |
| e4 | haiku | ListAgents + background subagent (25 s sleep) | 34 s | $0.0082 |
| e5a/b | haiku | two leads messaging | 6 s / about 40 s (killed) | about $0.01 |
| e6 | opus | resume of the killed lead | 8 s | $0.142 |
| e7 | haiku | SIGINT test | 12 s | $0.0008 |
| e8 | haiku | default (auto) permission mode | 4 s | small |

- Startup overhead is about 1 to 2 s (`ttft_ms` 1523 in e1). Each fresh session
  writes 13 to 18k tokens of system prompt to the cache; on opus that is most of
  the $0.14.
- Every stream has `rate_limit_event` lines, for example
  `{"status":"allowed","rateLimitType":"seven_day",…}`. Parallel headless
  sessions share the user's subscription limits. That is the real ceiling on how
  many squads can run at once. The supervisor should watch for `status` other
  than `allowed`.
- `subagent_stats.refused.{depth_limit,concurrency_limit,budget}` shows that
  subagent depth and concurrency limits exist inside a session. Their values
  weren't hit or measured.
- `--max-budget-usd <amount>` (print mode only) caps spend per session.
  `--max-turns` caps turns. Both suit squad leads. `--max-turns` is per run, so
  set it high for a real lead.
- At most 2 headless sessions ran at once here, so I couldn't find a hard
  parallel-session limit.

## Recommendation

**Launch (`pm squad launch <squad>`):**

```sh
SID=$(python3 -c 'import uuid; print(uuid.uuid4())')     # generated and stored before launch
cd "$SQUAD_WORKTREE"
PM_DB="$PM_DB" nohup claude -p "/pm <squad goal, or 'continue squad <name>'>" \
  --session-id "$SID" --name "squad-<name>" \
  --model opus --max-turns 400 --max-budget-usd <cap> \
  --output-format stream-json --verbose \
  --permission-mode dontAsk --strict-mcp-config \
  --tools "Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop" \
  --allowedTools "Bash(git *)" "Bash(python3 *)" "Bash(pm *)" Read Write Edit Glob Grep Agent Skill ListAgents SendMessage TaskStop \
  --append-system-prompt "You are squad lead <name> under supervisor <supervisor-name>. Run one shell command per Bash call. Report progress through pm, not chat." \
  < /dev/null > "$LOGDIR/<squad>-$SID.jsonl" 2> "$LOGDIR/<squad>-$SID.err" &
echo $! > "$LOGDIR/<squad>.pid"          # no timeout wrapper, so $! is the claude pid
```

`TaskStop` (for stopping its own background subagents) was not exercised in the spike. Add more `Bash(<cmd> *)` entries per project (for example `Bash(npm *)`,
`Bash(pytest *)`). Lead and workers get exactly this list. `pm squad launch`
should take extra allow entries from the squad's config and never fall back to
the user's default mode.

**Store in the pm DB, per squad:** `session_id`, `name`, `pid`, `cwd`, log path,
model, launch time, status (`running` / `exited` / `stopped`), and the last
`result` line's `subtype`, `terminal_reason`, `total_cost_usd` and
`permission_denials`. Liveness is `kill -0 $pid` plus the log's mtime. "Done" is
process exit plus the last `result` line.

**Stop:** `kill -INT <pid>`, then wait up to about 10 s, then `kill -TERM`.
SIGINT ends the session with a final `result` (`terminal_reason:
"aborted_tools"`), so the stop is recorded in the log. In both cases running tool
processes and background subagents are killed, and their work is lost unless
committed. Mark the squad `stopped` in the DB.

**Resume:** `claude -p "<what changed; run pm recover and continue>" --resume <SID>`
with the same flags. Append to the same log (`>>`) or use a new log per run.
After a kill, background subagents are not restarted, so the resume prompt
should tell the lead to run `pm recover` and restart its in-progress tasks.

**Talking to leads:** use the pm DB as the main channel (tasks, notes, status),
because it works whether the lead is running or not. Use `SendMessage` to a lead
by its `--name` only as a "wake up and look at the DB" nudge while its process
is alive. For a lead that has exited, use `--resume` with the instruction.

**Open risks:**

1. Supervisor to lead `SendMessage` across permission modes (interactive `auto`
   to headless `dontAsk`) may be held for approval that nobody can give. This
   needs a test before relying on it.
2. `ListAgents` and `SendMessage` in a lead can reach the user's unrelated
   interactive sessions. The lead prompt must limit sends to the supervisor and
   its own workers. Leaving the tools out is the safe default if the DB channel
   is enough.
3. A `dontAsk` denial isn't fatal, but the lead may quietly work around it or
   stall. Surface `permission_denials` on the board.
4. Parallel leads share one subscription rate limit, and concurrent `pm` writes
   from several sessions to one SQLite file weren't stress-tested.
5. SIGTERM leaves no final `result` line, and SIGINT exits with code 0. Don't
   use exit codes to judge how a lead ended.
6. Transcripts pile up in `~/.claude/projects/<slug>/`. `claude purge <path>`
   cleans them per directory.
7. `claude --bg` / `claude stop` / `claude agents` is a built-in alternative to
   nohup and pids that wasn't evaluated.

## What real runs showed (2026-11-26 to 27)

Added after the spike; the sections above are left as they were written.

Sections 1 and 3 say that background subagents keep a headless `claude -p`
lead's process alive and that their completion notification wakes the lead
for another turn (`e4`, a single 25 s subagent; the live dogfood in
`docs/squad-live-dogfood.md` saw the same on a toy repo). Three real squad
runs on 2026-11-26 showed the opposite:

- The lead started its workers with `run_in_background: true` and ended its
  turn. Its session ended with that turn (a final `result`, then the
  process exited).
- Nothing re-invoked it when a worker finished: no second turn, no review,
  no merge.
- The workers died with the lead, leaving their tasks `in_progress` with
  uncommitted work in their worktrees.

Why `e4` behaved differently was not established. The lead's contract does
not rely on it any more: a headless lead starts its workers as
**foreground** `Agent` calls (all the parallel ones in one message, never
`run_in_background`), so the calls return when the workers finish, then
reviews and merges, and never ends its turn while a worker is running. This
is `FOREGROUND_RULE` / `LEAD_RULES` in `pmtool/squad_runtime.py` (passed with
`--append-system-prompt` on every launch and resume, and in the default and
cut-off resume messages) and *Squad-lead mode* in `skills/pm/SKILL.md`. A
lead that exits 0 with tasks still in progress is reported as
`stop_reason: ended_early` (`pm squad ps`, `pm status --squads`, the
`squad_exit` event, the Inbox). Commit `1f49176`.

What still holds from this spike: one `result` per turn segment (a resume or
a message to a running lead starts another), SIGINT/SIGTERM behaviour, and
that killed subagents are not restarted on resume.
