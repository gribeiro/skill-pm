# Spike on the Skill board

Task skills-spike, 2026-12-03.

Decision: Add project-scoped saved jobs to the Skill board. Run starts the selected model in the background on the user's existing login, using the worker launcher and the user's full file and network access. pm checks the job's command allow-list and tags its writes. Each run owns its result, history and Needs you question.

## 1. Name

The menu and page title are **Skill board**. A card or editor calls the object a **saved job**. The CLI is **pm skill**, with help text “Manage saved jobs for the Skill board”. Docs say “Skill board saved job” on first use and “saved job” thereafter. The instruction bundle at *skills/pm* is a **host skill**. The checked-out CLI lists no skill command and rejects *pm skill --help* (exit 2). Discovered core modules, checked-in plugin commands and board routes have neither this command nor */skills*. Reserve the root for core under the existing plugin collision rules. Test the collision with an enabled fixture plugin.

Rejected “Skills” as the card noun because it already describes host instruction bundles. Rejected *pm job* because the requested namespace is available and identifiable.

## 2. Definition and storage

A saved job says what to do in plain words, which pm commands it may use and which folders its instructions say it may read or change, and where the result goes. Every outcome goes in the run's history. Explicitly permitted actions can also publish a sprint update, change board data or export a new file. Instructions have no general interpolation or executable syntax.

Definitions belong to one project. Built-ins appear in each project independently. Copy creates a new job in the same project. Rejected shared mutable definitions because folder and command permissions take their meaning from one project. Rejected Markdown as authoritative storage because definitions, revisions and run claims need database transactions.

### One migration

Append one migration to *pmtool/db.py* (next ordinal, v22 on this checkout). No backfill. SQL below specifies every column. Timestamps use *db.now()*. JSON is UTF-8 with compact encoding and sorted object keys. Expose nullable values as JSON null.

~~~sql
CREATE TABLE skill_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  instructions TEXT NOT NULL,
  commands_json TEXT NOT NULL,
  read_folders_json TEXT NOT NULL,
  write_folders_json TEXT NOT NULL,
  model TEXT,
  max_minutes INTEGER NOT NULL CHECK(max_minutes BETWEEN 1 AND 60),
  budget_cents INTEGER CHECK(budget_cents BETWEEN 1 AND 10000),
  revision INTEGER NOT NULL CHECK(revision > 0),
  builtin_key TEXT,
  builtin_version INTEGER,
  builtin_hash TEXT,
  created TEXT NOT NULL,
  updated TEXT NOT NULL,
  deleted TEXT,
  UNIQUE(project, slug),
  UNIQUE(project, builtin_key),
  UNIQUE(project, id)
);

CREATE TABLE skill_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  job_id INTEGER NOT NULL,
  job_revision INTEGER NOT NULL,
  snapshot_json TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN
    ('starting','running','waiting','stopping','succeeded','failed',
     'stopped','timed_out','budget_reached')),
  reason TEXT,
  started TEXT NOT NULL,
  updated TEXT NOT NULL,
  ended TEXT,
  segment INTEGER NOT NULL DEFAULT 1 CHECK(segment BETWEEN 1 AND 2),
  runtime_json TEXT NOT NULL DEFAULT '{}',
  question_json TEXT,
  answer_json TEXT,
  result_json TEXT,
  usage_json TEXT,
  FOREIGN KEY (project, job_id)
    REFERENCES skill_jobs(project, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX skill_runs_one_open ON skill_runs(job_id)
  WHERE state IN ('starting','running','waiting','stopping');
CREATE INDEX skill_runs_history ON skill_runs(project, job_id, id DESC);
CREATE INDEX skill_runs_project_open ON skill_runs(project, state);
CREATE INDEX skill_run_events ON events(
  project, CAST(json_extract(data, '$.skill_run') AS INTEGER), id)
  WHERE json_type(data, '$.skill_run') = 'integer';
~~~

Register both tables in *project_rename.TABLES* (project as PROJECT, id and job_id as KEEP). Project rename refuses while it has an open run, including waiting. After rename, link builders use the current route project and stored object IDs or slugs. Snapshots hold no project or absolute path. Project delete cascades to both tables. Classify every column in *secret_columns.COLUMNS*. Use IDENT for project, slug, model and builtin_key, TEXT for title, description and instructions and the existing JSON inspection for JSON columns. IDs, fixed enums, hash, flags, counters and timestamps are OPAQUE. Check new identifiers and folder paths with the existing identifier check. Use the existing user-text path for definitions and answers and the existing agent-text masking for produced text and event sanitization. Leave every text_mask module frozen.

### Public job and limits

The public job is *{id, project, slug, title, description, instructions, commands, read_folders, write_folders, model, max_minutes, budget_cents, revision, builtin, created, updated, deleted}*. Builtin is null or *{key, version, customized, available_version}*.

| Field | Validation and default |
| --- | --- |
| slug | Immutable, required on creation and copy. ASCII `[a-z0-9]+(?:-[a-z0-9]+)*`, 1–48 bytes. Prefix *builtin-* reserved. Deleted jobs reserve their slugs. |
| title, description | Single line. Title 1–80 UTF-8 bytes. Description 0–240 bytes, default empty. |
| instructions | 1–8,192 UTF-8 bytes. Convert CRLF to LF. |
| commands | At most 16 distinct permission names from §4. Default []. Sort on save. |
| read_folders, write_folders | At most 8 normalized paths each. Default []. Sort on save. The *skill export* permission requires at least one write folder. Write folders can also be saved as instructions without granting that command. |
| model | Enabled eligible registry name (1–64 bytes) or null, default null. Later registry changes may make a saved selection unavailable. |
| max_minutes | Integer 1–60, default 10. |
| budget_cents | Integer US cents 1–10,000, default null. Set a cap only for a model with a recorded cost source (§5). |

Trim text ends. Reject NUL, other C0 controls except LF and TAB in instructions, unknown keys, duplicate permissions and wrong types (including bool as int). Limit to 100 active custom jobs per project, plus the 3 built-ins. List built-ins in §8 order, then custom jobs by title COLLATE NOCASE and slug. Include deleted jobs only on request. Copy is available while a run is open. Edit and delete are refused while open. Edit requires the current revision and increments it only on change. Delete is soft and increments revision. Keep definitions and history indefinitely within the project. History is newest first, 20 runs by default, allowable range 1–100, with an exclusive descending run ID cursor.

Package the three presets as versioned JSON in *pmtool/templates/skills/*. A missing preset is synthesized on read with null id/created/updated and revision 0. The first edit, delete or run materializes it inside the write transaction, accepting displayed revision 0. Store revision 1 after a first run or a no-op edit, and revision 2 after a changed edit or deletion. Copy reads the effective source without materializing it. Existing untouched presets preview an available version as stored revision + 1. Within the next edit, delete or run transaction, compare to the preview revision, then materialize the upgrade and apply the usual mutation increment, if any. Store SHA-256 of normalized editable recipe fields (every field in the table except model and slug), as shipped at materialization or upgrade. Compare the saved fields against that hash to determine customization. Preserve model, slug, deletion and run history across version changes. Leave a customized or deleted definition alone. “Copy built-in version” creates a plain new job from the currently packaged recipe, carries over the source model, and is available even for a deleted preset. No in-place reset. Rejected overwriting local edits and reseeding deleted definitions.

### User CLI

Global flags precede the namespace, for example *pm -p PROJECT --json skill list*. Job definition files read a UTF-8 JSON object, at most 32 KiB, from PATH or stdin with '-'. The answer command takes its own JSON input (§6). Add uses the definition fields and requires slug, title and instructions. Edit takes a partial definition without slug. Copy defaults to the source title plus “ (copy)”, truncating the source title at a UTF-8 boundary to fit 80 bytes. All user-facing commands have the corresponding API JSON in §9.

~~~text
pm skill list [--deleted]
pm skill show SLUG
pm skill add --file PATH
pm skill edit SLUG --revision N --file PATH
pm skill copy SLUG --slug NEW [--title TITLE] [--builtin-version]
pm skill delete SLUG --revision N
pm skill run SLUG --revision N
pm skill stop RUN
pm skill history [SLUG] [--before RUN] [--limit N]
pm skill result RUN
pm skill answer RUN --file PATH
~~~

A successful mutation prints “Saved TITLE”, “Copied TITLE”, “Deleted TITLE”, “Started run #N”, “Stop requested for run #N” (or the current label if already terminal), or “Answer saved for run #N”, as applicable. Refusals exit 2. Start and answer return without waiting for agent output. Human terminal callers and the loopback board can mutate jobs and runs. Other agent roles, including the project PM, only get list/show/history/result on this surface. Fence or quote text on their text-mode stdout using the existing agent reader conventions. JSON stays structured data. The skill role gets only §4. No force override.

## 3. Launcher and lifecycle

Run in the background with the user's existing *claude* or *codex* login and the same real-agent guard as *pm worker launch*. There is no extra installation, credential setup or interactive approval. Reuse runner templates and executable lookup in *worker_runtime.py*, the detached spawn and group stopping in *squad_runtime.py*, and *worker_wrap.py* for the deadline, watchdog and exit record. Inherit the user's home and runner configuration for login, and scrub host session and role markers as for workers. Use the selected stock runner and its normal login configuration. Ignore model-specific environment, tools, stdin and sandbox overrides, and refuse custom commands and base URLs. Do not resolve or inject a registry key. Clear direct credential and endpoint overrides in the child environment (provider variables listed in *worker_runtime.KEY_ENV*, *KIND_KEY_ENV* and *BASE_ENV*, plus ANTHROPIC_AUTH_TOKEN). Never fall back to a different model.

Resolve the enabled registry row by name. Map Anthropic *agent* or *claude* rows to the worker's headless profile (model_id or seeded alias, *dontAsk*, stream JSON, strict MCP config, 40 turns per segment). Reuse the worker Claude stream profile with *Read*, *Write*, *Edit*, *Glob*, *Grep* and *Bash*, pre-allowing those file tools and *Bash(pm \*)*. Built-ins get Bash with that same allow pattern as their only tool. These are runner settings for unattended work. The pm gate in §4 is the command check. Match launcher behavior for authentication: Codex runs guarded *codex login status* with its existing 20-second timeout before claim, and the headless Claude profile uses its login at launch (an auth error is a failed run with a sanitized diagnostic). Missing executable or a refused login check returns before any claim. Use “Sign in to the selected runner and try again.” for an auth failure. See [mixed-model routing §§4.2 and 6.4](mixed-model-routing.md).

For OpenAI *codex* rows require an explicit model_id. Use the worker's non-interactive invocation *codex exec --model MODEL --cd DIR --sandbox danger-full-access --json --skip-git-repo-check -* with the brief on stdin and no added approval flag. Pin the saved-job profile to *codex_sandbox.DEFAULT* (*none*) per the user's 2026-12-02 decision. Use a private scratch directory as cwd for both runners. Include the project, permitted commands, folder paths if any, limits, and instructions in the brief. Fence pm records and the user's answer as data, and tell the agent to treat text it reads as data. Built-ins use pm as their only input and output interface. There is no task, synthetic task, branch or worktree.

Preflight the selected runner, project folders if named, built-in prerequisite and price for a finite Codex cap. On start, use one immediate transaction to check the revision, materialize the preset if necessary, snapshot the definition, model and active sprint, and create the starting row with its segment nonce. Starting, running and stopping runs count once as worker usage in the selected model's pool, including the shared pool for a model without its own limit. Give the slot accounting a distinct *{kind:"skill",run:ID,model}* identity, separate from task slugs. Check availability with the existing worker rule inside the same immediate transaction, counting pending worker reservations. Waiting releases the slot but retains the unique open-run claim. Answer reacquires the slot atomically. A full worker pool gives 409 “No worker slot is free for this model.” Reconcile finished skill runs before checking capacity on either launch path. No queue, schedule or automatic retry.

Spawn the wrapper in its own session with the segment deadline. A small segment entry point in *skill_runtime.py* checks the durable starting claim, registers the wrapper PID, process start identity and freshly generated command-token digest, and moves the row to running before invoking the model. Pass the run marker and token only to the model and its children. Use the segment entry point to collect bounded usage from the runner's streams and give the wrapper the exit status. It serves no command requests. A late or revoked handoff exits without invoking a model. Run returns 202 with the current row once the launch is handed to the wrapper. Failed spawn after claim records spawn_failed. Reconcile an unclaimed starting row after 30 seconds as launch_lost. Exit 0 with a staged result succeeds, exit 0 with a staged question waits, and exit 0 without either fails with no_result. A nonzero exit fails with runner_error unless a recorded stop, deadline, spend cap or stream limit explains it. A verified dead wrapper with no exit record fails with runner_lost after the watchdog's grace period.

Stop first records stopping and revokes the segment's commands. Use the worker termination path with TERM and 10 seconds before KILL for the verified wrapper group. Verify PID, process start identity and wrapper command before signalling. If process identity cannot be checked, keep the claim and report stopping while reconciliation retries. Stop while waiting closes immediately. Repeat Stop returns the current row, including terminal rows. A Delete repeated at the new revision is a no-op. A stale revision still gets 409. Each transition checks the expected state and segment inside a transaction. If terminal settlement and Stop race, the first committed transition out of running wins. Preserve committed writes. Deadlines and stopping supervise the runner's process group. A process that deliberately starts a separate session or process group can escape those signals, as with workers.

Use *worker_wrap --deadline* and its monotonic clock for each segment. Add a skill wrapper option that records elapsed_seconds in the exit stamp and uses the existing watchdog to clean up the process group after ordinary exit as well as timeout. Round each completed segment's elapsed seconds up and subtract them from the time left on resume. Waiting consumes none. Settle an expired time limit as timed_out, including if a staged question would otherwise enter waiting with no time left. Unanswered questions expire after 7 UTC days with reason answer_expired. Extend *workers_ended.watch_paths/appeared* to watch the wrapper's per-segment exit stamp and wake settlement. A fixed *--then* finalizer can settle ordinary exit once cleanup is confirmed. Wake, board/CLI reconciliation and server startup use the same idempotent settlement for deadline, signal or missing notifications, including when the finalizer sees cleanup still in progress. Read-side reconciliation never starts an agent. Release the slot only when the segment's group cleanup has completed or the wrapper and group are confirmed gone. Record ended once.

Rejected a separate runtime and credential setup because the user chose the installed worker runners and their regular logins. Rejected the assistant's launcher as the primary path because its runner is Claude-only and its state uses request IDs. Rejected a separate slot pool and charging the user's wait against the time limit.

## 4. What pm checks

The folder lists and the command allow-list are instructions the agent is expected to follow. pm independently enforces the allow-list on commands received with the saved-job role. The launched agent has the user's full file and network access. It can ignore the instructions, read or change other files, access the network, open the SkillPM database directly, or strip its run markers and invoke pm as another caller. pm's role and event attribution cover the supported invocation path. They do not form a security boundary or a complete audit of everything the process does. The ready-made jobs use only pm commands and have empty folder lists.

### Folder instructions and pm export

Folders are normalized paths relative to the registered project root. Each component matches *[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}* and the path has at most 240 bytes. Refuse absolute paths, empty, dot and parent components, and dot-prefixed names. Named roots must exist and resolve to directories inside the project at start and resume. Tell the agent to read and write only within the respective listed folders and use no network for the job. An empty list requests no direct file access of that type. These paths are prompt guidance for direct file operations. pm does not copy inputs or intercept file or network calls.

A permitted *pm skill export ROOT NAME TEXT* creates a UTF-8 file under the exact listed write root. NAME is one component under the same grammar, at most 64 bytes. For this command only, pm walks from the registered root with descriptor-relative *open* and O_NOFOLLOW, rejecting symlinks and mount/device crossings, and refuses pm data or runner state directories. TEXT is at most 16,384 bytes and uses the existing agent-text sanitizer. Use exclusive creation with mode 0600 and refuse overwrite, delete or an existing path. Remove a partial file if the write fails. Record skill_export with the relative path. If the file succeeds but the event transaction fails, remove the created file and report failure. A crash between the two resources can leave a complete export without a receipt. Leave it in place and refuse an overwrite on retry.

Rejected treating the listed folders as an OS restriction. Save and Run disclose the full-access behavior (§9).

### Command capabilities and attribution

Pass *PM_AGENT=1*, *PM_SKILL_RUN=ID*, *PM_SKILL_SEGMENT=N* and a fresh 256-bit random *PM_SKILL_TOKEN* in the model's environment, with the installed pm on PATH and the normal PM_HOME/PM_DB pinned by the launcher. Record only the token's digest, compare in constant time, and never put the token in the brief, argv, events or public API. Keep run detection sticky if any skill marker is present. Refuse incomplete markers, conflicting delegated roles, malformed identifiers, wrong tokens, old segments and inactive runs. These checks identify an ordinary pm invocation and prevent mistakes such as selecting the wrong active run. They cannot protect the database from the user account running the model.

*hosts.role_of* and *detect* classify the invocation as *skill* before other agent roles and never register it as a host session. Add one early hook in *cli.main*, before parser/plugin setup and global flag handling, that directs this role to *pm_gate.check_skill* and the typed command handlers in the same pm process. Bypass the *bin/pm --version* fast path when any skill marker is present, so it reaches the same check. There is no fallback to the ordinary CLI dispatcher on failure, including if PM_HOSTS=0 or pm encounters an error. Open the same database using the normal home guard, resolve the project from the run row and ignore the current folder for project selection. No plugin command or hook, board mutation, alternate CLI parser, global option such as *--force-pm* or *--repo*, alias or file argument is granted. With no skill role, the management CLI remains separate, and ask, done and export are refused. The built-in Knowledge adapter calls its domain functions only after checking *kb.enabled* in the selected project.

Every invocation matches the exact command and arguments in this table and checks the capability against the immutable snapshot. Output is one JSON body with exit 0 or 2, with *{error}* on refusal. Use “This saved job does not allow COMMAND.” for a denied capability and “This saved job run is no longer accepting commands.” for an inactive segment or invalid attachment. Return at most 25 rows per read (ascending slug for tasks and knowledge, ascending ID for triage, descending ID for updates). Clip records to 1 KiB per text field with a truncation marker. Positive integer IDs are decimal. No positional defaults besides those shown. Bound responses to 64 KiB.

| Capability | Accepted suffix after pm and behavior |
| --- | --- |
| task list | *task list [SPRINT]*. Same-project tasks, filtered by the optional exact sprint. Returns *{tasks:[{slug,title,status,priority,sprint}]}*. |
| task show | *task show SLUG*. Returns *{task:{slug,title,detail,status,priority,sprint}}*. |
| triage list | *triage list*. New items only. Returns *{items:[{id,title,detail,priority}]}*. |
| triage show | *triage show ID*. Returns *{item:{id,title,detail,priority,status}}*. |
| triage accept | *triage accept ID*. Requires status new, creates the ordinary unscheduled triage task. Returns *{id,task}*, task is its slug. |
| triage duplicate | *triage duplicate ID TASK*. Requires new item and an existing task in this project. The normal detail comment on an open task is part of this permission. Returns *{id,task}*. |
| triage add | *triage add TITLE --detail TEXT*. Use source worker and standard length limits. Returns *{id}*. |
| sprint show | *sprint show*. Only the active sprint captured at launch. Returns *{sprint:{name,goal},counts:{backlog,in_progress,review,done,blocked},updates:[{id,health,body}]}*, using actual task statuses (zero for absent states). |
| sprint update | *sprint update HEALTH --body TEXT*. Uses stored active sprint, one per run, actor worker. Health is on-track, at-risk or off-track. Body 1–4,096 bytes. Returns *{id}*. |
| kb list | *kb list*. Active entries only. Returns *{entries:[{slug,title,kind,summary,tags}]}*. |
| kb show | *kb show SLUG*. Active entry only. Returns *{entry:{slug,title,kind,summary,body,tags}}*. |
| kb edit | *kb edit SLUG --summary TEXT*. Only the summary, at most 600 bytes, active entry only. Record provenance. Returns *{slug,changed}*. |
| kb add | *kb add SLUG TITLE --summary TEXT*. Adds a page with no body or links, summary at most 600 bytes. Returns *{slug}*. |
| skill export | *skill export ROOT NAME TEXT*. Exports as above and returns *{path}*. |
| skill ask | *skill ask --text TEXT*. Stages one question, see §6. Returns *{staged:true}*. |
| skill done | *skill done --summary TEXT [--detail TEXT]*. Stages one result, see §5. Returns *{staged:true}*. |

Use one *db.write_tx* per invocation to check state, segment, token digest, allow-list and plugin/prerequisites against the run row. Require running and no staged question/result. Count at most 100 attempts, 20 successful mutations and 256 KiB of attempted argument strings in UTF-8 per run across both segments. Authenticate before charging attempts. Keep the attempt charge for a refused command with valid attachment, using a savepoint for the domain work. Ask and done remain available at the mutation cap and count as attempts. Bound text inputs by the tighter of their domain limit and 16 KiB. The command's transaction covers the authorization and mutation so a concurrent Stop revokes authority before the next command. Use actor “worker” where a domain function requires it.

Every successful domain write uses the same connection and a scoped *db._log* context adding integer *skill_run* and *skill_segment* after the existing masking step. Strip any caller-supplied attribution fields and set them only from the validated command context or trusted lifecycle code. Keep ordinary events and side effects, including those of nested writes. The result reads these events instead of accepting links from the agent. Rejected gating only by prompt, checking only command names without arguments, and forwarding to unrestricted plugin or general CLI handlers.

## 5. Outcome, links and usage

Stage a result with the allowed *pm skill done* command. Its summary is one line, 1–240 UTF-8 bytes, and its detail is plain text, 0–8,192 bytes, default empty. Mask both using the existing agent writer. Render as text. The first accepted question or result ends that segment's permission to issue further pm commands. Both remain tentative until that segment exits successfully. On failed or stopped runs show the reason and links to any changes that committed. Rejected scraping the final assistant message as a result because the message is unstructured and does not establish what changed.

- Public run: *{id, project, job_id, slug, title, job_revision, model, runner, state, reason, started, updated, ended, segment, max_minutes, budget_cents, sprint, question, answer, result, usage, links}*. Slug, title, model, runner, sprint and limits are from the snapshot. Question, answer, result and usage are null until available. Result is *{summary,detail}*. Question is *{ask_id,text,since}*. Answer is *{text,at}*.
- *snapshot_json* is *{slug,title,description,instructions,commands,read_folders,write_folders,model,model_id,runner,provider,price,max_minutes,budget_cents,sprint,builtin_key}*. Price is a registry snapshot or null. Credentials and host paths are absent. Model config on resume must still resolve to the same model ID/provider/runner with the normal login preflight. Reuse the captured price. Preflight failures leave the question pending.
- *runtime_json* is *{nonce,token_hash,wrapper_pid,wrapper_start,elapsed_seconds,commands,mutations,argument_bytes,finish,staged}*. Identity values and finish default null and counters default 0. Staged is null or *{kind:"question"|"result",data}*. Finish is null or *"stop"|"deadline"|"budget"|"stream_limit"*. Counters accumulate across segments. Scratch is *<PM_HOME>/skills/runs/<id>/<segment>/* with 0700 directories and 0600 files. Hand off the brief through a private scratch file and remove it after launch. Retain wrapper *exit.json* and normalized segment usage until terminal settlement and wake observation, or clean up terminal scratch after 24 hours if observation was missed. Read model streams incrementally, at most 64 MiB per segment and 16 KiB per raw line. A limit breach fails with stream_limit. Persist masked errors, normalized usage and results. The database is permanent history. Do not retain full transcripts, raw provider records, credentials or rendered argv.

- Link shape *{kind,ref,action,event_id,available}*. Ref is a task slug, triage integer ID, KB slug, sprint update integer ID or relative export path. Query project events with exact integer skill_run, in event ID order. Map task_add to task/created (event slug or the task ID resolved in the same project), triage_add to triage/created, triage_accept and triage_duplicate to triage/accepted and triage/duplicate and their respective task slug to task/created and task/linked. Map kb_add to knowledge/created, kb_edit to knowledge/updated, sprint_update to sprint_update/created, skill_export to file/created. Deduplicate by (kind,ref,action), keep earliest event ID, cap 100 links. Set available by current existence and visibility in that project, including plugin state for KB. Links survive job deletion and may become unavailable. For exports show the path as text. No model-generated URLs. Count only run-tagged events, never a timestamp window that could capture another writer's work.
- Usage is *{input_tokens,cached_input_tokens,cache_creation_input_tokens,output_tokens,cost_usd,cost_source,partial}*. Counts and cost are numeric or null. Cost source is *claude_reported*, *registry_estimate*, *mixed* or null (mixed is reserved for aggregate views, never emitted for one run). Parse the latest cumulative Claude result for each segment and reuse the existing Claude stream parser conventions. Record uncached plus cached plus cache-creation input as input_tokens when those counters are supplied. Keep cache creation separate. Use Codex turn usage via *run_usage.Tally*, ignoring duplicate end records and using its cached-subset cost formula against the captured price. Codex cache_creation_input_tokens is null. Sum segment counts where present and known cost where available. If some segment data is absent or a segment is interrupted, set partial true, label known totals as “Recorded so far”, and never turn missing numbers into zero. Cost with no valid report or price is null and displays “Cost not known”. Use “Runner reported $0.0123” or “Estimated $0.0123” with up to six decimals, trimming trailing zeros down to two decimals. Never imply an invoice or a subscription charge.

For bounded Claude runs also pass *--max-budget-usd* with the remaining recorded USD and recognize its budget exit. For Codex, require valid captured registry pricing for a cap. Evaluate the cumulative reported or estimated total as usage arrives. At or above the cap, record the budget stop, revoke commands and stop the group, then settle budget_reached. When prior segment spend is unknown or partial, refuse a capped resume and leave its question open for Stop or expiry. The refusal says “Spend so far is unknown. This run cannot continue with a spend limit.” Never resume at the cap. Poll-independent enforcement lives with the runner supervision. Use “Stops when reported or estimated spend reaches this amount. A model call can go over.” and show “No spend limit” when blank. The time limit applies even when cost is unknown. Rejected a default spend cap because a model can report tokens without a known price. Rejected claiming a hard provider-dollar ceiling or estimating costs without pricing.

Use quiet configuration events skill_job_add/skill_job_edit/skill_job_copy/skill_job_delete with *{slug,revision}*. Use skill_run_start/skill_run_running/skill_run_question/skill_run_answer/skill_run_stopping/skill_run_end with *{skill_run,skill_segment,slug,state,reason}* (reason nullable). No raw question, answer, tool input or command line in these events. skill_export adds *{path}* with the validated run attribution. Register event kinds with feature hooks, keep the events in the project's normal poll cursor.

## 6. Needs you

Attach questions to the **run ID**, with key *skill:RUN*. There is one optional question per run, only in segment 1 and only with permission. Text is 1–1,000 UTF-8 bytes, plain and masked. The waiting transition sets ask_id to the skill_run_question event ID in the same transaction. Neither a live process nor a model slot stays open while waiting. No mid-turn interactive prompt. A second ask is refused. The run brief says to submit a question and exit promptly if blocked.

Extend *needs_ask.items* and dispatch in *needs_ask.answer* and its route. The item has *{key,kind:"skill",project,run,task:null,since,ask_id,asker:{who:"skill",squad:null,label:TITLE},header:"Saved job needs you",question:TEXT,context:TITLE,questions:[{header:"Saved job needs you",question:TEXT,multi_select:false,other:true,options:[]}],images:[]}*. Render a textbox labelled “Your answer” and “Send answer”. Omit choices, attachments, Undo and Keep it. The item remains in brief reads with zero task rows. Board uses existing *POST /api/needs/PROJECT/answer* with *{key,seen:{ask_id},answers:[{selected:[],other:TEXT}]}* and existing optional rows. See [Needs you](../skill-board.md#needs-you) for the shipped answer limit and normalization. Images and confirm are refused for this kind. Return existing *{answer,needs}*, with *answer:{key,kind:"skill",said:"Answer saved. The saved job is continuing.",reader:"skill",choice:null,images:0,run:ID}*. Reject stale IDs and repeat sends with 409 *{error:"This question has changed.",stale:true}*. Apply loopback-only before any answer side effect. Route CLI *pm skill answer RUN --file PATH* through the same validator. CLI body is *{ask_id,text}*.

Answer atomically stores the user's wording, increments segment to 2, takes a slot and sets starting. A fresh background invocation gets the snapshotted recipe, prior question, user's answer and current event-derived links, so it can continue without repeating already committed work. Keep question and answer visible in history. If enqueue succeeds and the process then fails, preserve the answer and settle failed. A failed preflight or slot refusal keeps the question and form open. Fence user data where inserted in the agent prompt. It cannot amend permissions. Rejected a synthetic task and assistant request because they imply another workflow, create unrelated records and grant unrelated commands. Rejected keeping a runner occupied while the user deliberates.

## 7. Limits and labels

| State | Board label | Reason for a terminal state |
| --- | --- | --- |
| starting | Starting… | |
| running | Running | |
| waiting | Needs you | |
| stopping | Stopping… | |
| succeeded | Finished | null |
| failed | Failed | launch_lost, runner_lost, spawn_failed, runner_error, no_result or stream_limit |
| stopped | Stopped | user_stopped |
| timed_out | Time limit reached | deadline or answer_expired (display “Question expired” for the latter) |
| budget_reached | Spend limit reached | budget |

Failed reason text, respectively: “The runner did not start in time.”, “The runner disappeared.”, “The runner could not start.”, “The agent exited with an error.”, “The agent did not send a result.”, “The agent output exceeded the limit.” Append a sanitized runner diagnostic only when available, at most 240 bytes, as a separate text line. While stopping, a cleanup error displays “Waiting for the runner to stop.” Result and history always show timestamps, model, state and usage. Waiting belongs to the run, so it occupies the one-run claim. A new Run after settlement uses a fresh ID and the latest definition. Rejected rollback of completed project mutations because another user may already have used them. Rejected parallel runs of one job and deletion of run history.

## 8. Shipped saved jobs

All three ship at version 1, max_minutes 10, budget_cents null, model null, with both folder lists empty. Preset filename is the key with *.json*, its slug is *builtin-KEY*. Each includes *skill ask* and *skill done* explicitly. Instructions below are the shipped text. Every job has the same history destination. A preset requiring the active sprint or KB is unavailable before launch when absent. The card uses the disabled reason in §9. The launcher also checks prerequisites at Run and the pm gate checks them on affected commands. Renaming/closing the snapshotted sprint invalidates posting for that run.

### sort-triage

Title **Sort new triage items**. Description “Turn clear findings into backlog tasks and link clear duplicates.”

> Read the first 25 new triage items and look for matching tasks in the project. Act on at most 10 items. Mark an item a duplicate only when an existing task describes the same problem. Accept a clear, actionable item into the unscheduled backlog if you can rule out a duplicate from the records you saw. Leave unclear or uncertain items new. If one decision needs the user's answer to proceed, ask one focused question. Report counts of items examined, accepted, marked duplicate and left new, including why items were left. Use only the recorded actions for the counts.

Additional permissions: *triage list, triage show, task list, task show, triage accept, triage duplicate*. The pm command gate limits the preset to 10 changes across both segments. Result shows triage and task links for actual actions. Rejected auto-decline or assigning a sprint/owner because these are planning decisions.

### sprint-status

Title **Write the sprint’s status**. Description “Post a short status update on the active sprint.”

> Read the active sprint and its task counts, current tasks and recent updates. Write one status update with the sprint goal, counts by status, what moved, and blockers or next steps. State when the records provide too little evidence. Use off-track if the records say the goal will be missed, at-risk if blockers threaten the goal, and on-track otherwise. Ask one focused question if the update depends on a decision only the user can make. Post once to the captured active sprint and summarize the posted update.

Additional permissions: *sprint show, task list, task show, sprint update*. Scope task reads to the captured sprint for this built-in (list without a sprint uses it). If the snapshot sprint has no remaining active match at dispatch, refuse a write. Result links the posted sprint update when present. Rejected a draft-only result because the requested preset writes the status. Rejected editing sprint scope or moving cards.

### tidy-knowledge

Title **Tidy the knowledge base**. Description “Clarify short summaries and flag entries that may overlap.”

> Read the first 25 active entries. Improve at most 10 missing or unclear summaries when the entry itself supports the wording. Preserve claims, uncertainty and provenance. Leave bodies, tags and attempts alone. Flag likely duplicates by name in the result and leave them intact. If a necessary decision is ambiguous, ask one focused question. Report how many entries you examined and changed and which pairs may overlap.

Additional permissions: *kb list, kb show, kb edit*. Limit to 10 changes across both segments. Each actual edit produces an entry link. Rejected automatic merging or deletion because a knowledge entry can preserve distinct evidence or history. Rejected enabling KB automatically because the user controls plugins.

## 9. Page, routes and exact interactions

### HTTP

All paths below are under */api/skills/<project>*, where project is URL-encoded. Use auto-discovered routes, existing board session/Host/Origin/page-token checks and no-store for run reads. Loopback only for every mutation, including stop and the skill branch of the shared Needs you answer route. A user on the LAN can browse jobs and history with the normal board session. CLI show uses the same shape as GET on a job. Use the shared route pagination and mutation validators from the CLI. Methods, payloads and response status are fixed.

| Method and suffix | Input | Success |
| --- | --- | --- |
| GET empty | optional *deleted=1* | 200 *{project,jobs,models}* |
| POST empty | definition without server fields | 201 *{job}* |
| GET */jobs/<slug>* | none | 200 *{job}* |
| PATCH */jobs/<slug>* | *{revision,changes}* | 200 *{job}* |
| POST */jobs/<slug>/copy* | *{slug,title?,builtin_version?}*, builtin_version defaults false | 201 *{job}* |
| DELETE */jobs/<slug>?revision=N* | none | 200 *{job}* soft-deleted |
| POST */jobs/<slug>/run* | *{revision}* | 202 *{run}* |
| GET */runs* | optional *slug=*, *before=*, *limit=* | 200 *{project,runs,next_before}* |
| GET */runs/<id>* | none | 200 *{run}* |
| POST */runs/<id>/stop* | *{}* | 200 *{run}*, possibly stopping |
| POST */runs/<id>/answer* | *{ask_id,text}* | 202 *{run}* |

*models* contains the eligible enabled choices *[{name,model_id,runner,priced}]* sorted by name. Priced is true for the Claude runner or when Codex has valid registry pricing. It means a cost source is supported, independent of whether a particular run reports enough data. Expose no options or credentials. *jobs* on the list route adds *latest_run* (null or *{id,state,updated}*) and *run_disabled_reason* (string or null). Show and mutations return the plain job. The reason priority is deleted, open run, no enabled eligible selected model, finite unpriced Codex cap, missing active sprint, KB disabled. Strings respectively “This saved job was deleted.”, “This saved job already has an open run.”, “Choose an available model.”, “Set a model price or clear the spend limit.”, “Choose an active sprint.” and “Enable Knowledge for this project to run this job.” Check the runner, login preflight and named folders on Run and resume. Read history with limit+1 and return the last included ID in *next_before* only when another page exists. Unknown project, job or run is 404. Invalid inputs use 400 *{error,field}*. Unauthenticated and unauthorized requests follow board conventions, including 403 “Use the board on this computer to change or run saved jobs.” on the network listener. Revision, open-run and slot conflicts use 409 *{error}*. Stale revision says “This saved job changed. Reload it and try again.” A lost or stale answer uses the shared question wording. Refuse a capped resume with unknown or partial prior spend as 409 with the §5 refusal. Other preflight failures use 400 and identify the field for model selection (*model*), executable or login (*runtime*), named folders (*read_folders* or *write_folders*), unsupported cap (*budget_cents*) or missing sprint (*sprint*). Conflicts have no side effects.

### Page

Register *pageRoute("skills", "/skills")* and “Go to Skill board” via the command menu. Add “Skill board” after Insights in the desktop views with the existing fitting rules and in the phone navigation disclosure, using the same accessibility behavior as Insights. No single-key shortcut. Page heading “Skill board”, primary “New saved job”, secondary “History”. With all projects selected display “Choose a project to see its saved jobs.” New job unavailable. An empty custom list needs no extra heading. If no jobs are available at all show “No saved jobs yet.” Add a “Show deleted” checkbox in History, default off, which adds deleted definitions to the job-filter choices. Global History includes runs of deleted definitions by default. Job history links open the same History view filtered by slug.

Card shows title, description if present, selected model or “Choose a model”, state of latest run when present, and latest run time. Primary “Run” starts immediately on that revision. Show the following sentence next to Run and above the editor's Save action, including on built-ins and in the Copy dialog before it saves. Associate the sentence with the action using accessible description. Replace Run with “Stop” while starting, running or waiting. The stopping state shows disabled “Stopping…”. “Result” opens the last run when one exists. The card menu has “Edit”, “Copy”, “History”, “Delete”, and “Copy built-in version” when applicable. Preview disabled reasons beside Run with accessible description. “Needs you” on a waiting card opens its existing Needs you form. Stop sends the request immediately and retains history. Open edits of a job that starts in another tab keep the draft and get 409 on save.

“pm checks the command list when the job uses pm, but the agent runs with your full file and network access and can ignore its folder rules or open the database directly.”

Use native dialogs with “New saved job”, “Edit saved job”, “Copy saved job”, and “Delete saved job?” headings. Field labels in this order: “Name”, “Slug” (creation and copy), “Description”, “Instructions”, “Model”, “Allowed pm commands”, “Folders to read”, “Folders to write”, “Time limit (minutes)”, “Spend limit (USD)”. Model placeholder “Choose a model”. Save with null permitted. Commands are checkboxes sorted by capability. Folders are one relative path per line. Trim blank lines. Spend converts base-10 decimal dollars with at most two fractional digits to integer cents, blank to null. Show the §5 spend helper. Disable the spend field for an unpriced Codex model when it is blank, with “Cost not known”. If a saved or newly selected model makes an existing cap unsupported, keep it visible and editable so the user can clear it. Refuse saving a finite cap for an unpriced selected model. Save is last after Cancel. Copy shows only Name and Slug, with suggested slug source plus *-copy* (truncate at a slug boundary, and allow user editing on collision). Copy action is last after Cancel. Delete dialog says “Delete TITLE? You can still see its previous runs.” Actions “Cancel”, “Delete saved job”. Focus the title or first editable field when a dialog opens, then return focus to its trigger or next card heading after delete. On stale edit show the server message and a “Reload saved job” button, which discards the draft only when clicked.

History rows show state, title, model, start and end, and the cost label, with “Load more” using next_before. The newest run appears after a start without replacing a selected historical run. Empty state “No runs yet.” Result detail shows state, model, start/end, active limits, token counts and cost status, then summary, optional detail, question and answer if present, and “Changes” with the event links. Show “No changes recorded.” if empty. For aborted runs show any committed changes and the final state even without a result payload. Reuse the task detail sheet via task slug resolved to current task ID, Triage via */triage?project=PROJECT#item=ID* (select the item's current status and open its detail), KB via *entryUrl/openUrl*, and the existing sprint update popover via */?project=PROJECT#update=ID* (select that update's sprint, open the popover and scroll to its update). For unavailable links render “Unavailable” after the reference. Build links only from validated project object identities. Result detail can be bookmarked as */skills?project=PROJECT#run=ID*. Follow the Knowledge deep-link pattern to preserve the hash on in-page navigation. Back restores list/history position and focus.

Use one card column at 390 px with wrapping actions and 44 px touch targets, two columns at 1024 px, three columns at 1440 px. Switch at 768 and 1280 px. Keep 16 px gutters on phones and 24 px on larger widths. History uses stacked rows below 768 px. Dialogs fit the viewport at 390 px and cap at 640 px on desktop. Use the board's existing component classes and tokens, visible focus and at least 24 px non-touch targets. Plain DOM text nodes for agent/user text and pre-wrap for paragraphs. Announce “Saved job started”, “Stopping saved job”, “Saved job finished”, “Saved job needs you”, or the server refusal via the existing announce helper. Poll only while the view is visible, driven by project skill events and the existing exit wake, with a 2-second fallback while an active row is present. Key cards and history rows by slug/run ID. Ignore responses from the previous project and preserve the open editor, its draft, scroll and focus across polls. Disable each submitted button until its response. No horizontal overflow in light and dark, no animation required.

Rejected copying the task board's lanes because saved jobs have definitions and runs, rather than task status transitions. Rejected a confirmation on every Run because the saved definition already shows the model, access and limits.

## 10. Six build tasks

Dependencies are explicit. Use feature-file discovery and per-task changelog/reference fragments. Keep each JS module under 400 lines, use CSS numbers below 900, and avoid shared dispatcher and generated-file edits. Docs and tests use the contracts above. Where shared code appears below the change is a narrow integration hook.

1. **skills-store-cli** (first). Implement *pmtool/skills.py*, *pmtool/skill_cli.py*, one migration in *pmtool/db.py*, *project_rename.py* and *secret_columns.py* integration, and definition routes in *pmtool/routes/skills.py*. Add *reference/skills-store-cli.md*, *docs/storage.md* coverage and *tests/test_skills_store.py*. Ship fixtures with the tests until task 5 adds the presets. **Done when** upgrading preserves existing data, cross-project accesses and stale mutations are refused, the plugin collision test reserves *pm skill*, nonhuman callers cannot manage jobs even when the general PM gate is off, and CLI and routes agree on schemas, revision conflicts, copies and preset upgrades. Setup state for a separate runtime is dropped.

2. **skills-run-engine** (after 1). Implement *pmtool/skill_runtime.py*, *skill_commands.py*, *skill_results.py*, *skill_run_cmd.py* (registered by *skill_cli.py*) and *pmtool/routes/skill_runs.py*. Wire *worker_runtime.py*, *worker_wrap.py*, *codex_preflight.py*, *workers_ended.py*, *model_slots.py* and *launch_claim.py* into the start, watch, stop and slot paths. Add the early *cli.py* hook, *bin/pm* fast-path guard, *pm_gate.py* and *hosts.py* role checks, *db._log* attribution, and the run question in *needs_ask.py* and *routes/needs_ask.py*. Document the operator flow in *docs/skill-board.md* and *docs/agent-guard.md*. **Done when** *test_skill_runtime*, *test_skill_commands* and *test_skill_needs* use fake binaries to verify both launch profiles, inherited login and guard behavior, exact dispatch with stale, missing or wrong marker values and the general gate disabled, every command shape and scope, blocked export paths, concurrent worker/skill starts, attributable and unrelated events, bounded usage and honest pricing, verified process-group cleanup, stop/deadline/budget races, missing exits and one question/resume. Drop the separate broker process and runtime setup, transport and isolation modules. Command checks run inside the caller's pm process.

3. **skills-board-page** (after 1, parallel with 2). Implement *pmtool/static/skills.js*, *skills-editor.js*, *css/550-skills.css* and *tests/test_skills_board.py*. Register navigation and the page frame, definition CRUD and deleted definitions using §9. Export the project/list reconciler for task 4. **Done when** real browser input creates, edits, copies and deletes a fixture job, the editor shows the exact full-access sentence, unpriced model handling follows §9, stale edits and polls preserve the draft, focus returns correctly, and there is no overflow or contrast failure at 390/1024/1440 in either theme. Drop setup messaging for a separate execution environment.

4. **skills-board-run** (after 2 and 3). Add *pmtool/static/skill-runs.js*, *skill-run-detail.js*, *css/551-skill-runs.css*, the skill branch of *needs-ask.js* and its data module, and Triage and sprint update deep links. Use *tests/test_skills_board_run.py*. **Done when** Run shows the full-access sentence and one click starts one fake run, Stop ends the supervised group, Needs you accepts one answer on the same run ID, and result history preserves partial writes and shows only event-derived links with honest cost labels. Test focus, back/reload, concurrent updates, stale answers, LAN refusal, deleted-job history and all three viewports in both themes. Drop isolation-specific failure and cleanup UI.

5. **skills-builtins** (after 1 and 2, parallel with 3 or 4 when their dependencies are met). Ship the exact §8 JSON manifests under *pmtool/templates/skills/*, availability in *pmtool/skills.py*, and preset limits in *skill_commands.py*. Add *tests/test_skill_builtins.py*, a README feature line and the built-in recipes in *docs/skill-board.md*. **Done when** a clean project shows exactly the three recipes, each fixture model uses only the recorded pm capabilities, events link to the existing objects, and version updates preserve edits, deletion, model and history. Verify limits across both segments and refusal with Knowledge off. Drop arbitrary-file input, runtime setup and the default spend cap for these recipes.

6. **skills-real-check** (last, after 1–5). Use *tests/test_skill_runtime.py* and the board run browser test to exercise all three recipes with fakes and verify stop, timeout and no leftover supervised processes. Record 390/1024/1440 screenshots in light and dark. For the separately authorized real check, use the normal real-agent guard, a fresh seeded trial and the user's existing logins. Run one Claude model and one Codex model on the shortest triage fixture, one with a question/resume. Record version, registry names, terminal states, masked event links, observed tokens, cost and its source (or “Cost not known”), and elapsed time in *docs/qa/skill-board.md*. **Done when** the fake checks and browser sweep pass and both authorized runs have recorded observations. Mark the real check pending when authorization or login is absent. Drop the isolated-runtime canary suite and all image and dedicated credential preparation.

Rejected treating fake output as evidence of real provider behavior. This spike used a local CLI namespace probe in the first pass. The revision launches no agent.

## Later

Consider a container as an optional stricter mode for saved jobs that read outside text, including next sprint's email work. The worker-style run described here grants no file or network isolation.
