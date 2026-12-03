# Spike on the Skill board

Task skills-spike, 2026-12-03.

Decision: Add project-scoped saved jobs to the Skill board. Run starts the selected model in the background. Each run owns its result, history and Needs you question. Reuse the worker supervisor and use an isolated execution profile with a host-side broker for the saved job's permissions.

## 1. Name

The menu and page title are **Skill board**. A card or editor calls the object a **saved job**. The CLI is **pm skill**, with help text “Manage saved jobs for the Skill board”. Docs say “Skill board saved job” on first use and “saved job” thereafter. The instruction bundle at *skills/pm* is a **host skill**. The checked-out CLI lists no skill command and rejects *pm skill --help* (exit 2). Discovered core modules, checked-in plugin commands and board routes have neither this command nor */skills*. Reserve the root for core under the existing plugin collision rules. Test the collision with an enabled fixture plugin.

Rejected “Skills” as the card noun because it already describes host instruction bundles. Rejected *pm job* because the requested namespace is available and identifiable.

## 2. Definition and storage

A saved job says what to do in plain words, which project data and folders may be read or changed, and where the result goes. Every outcome goes in the run's history. Explicitly permitted actions can also publish a sprint update, change board data or export a new file. Instructions have no general interpolation or executable syntax.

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
| read_folders, write_folders | At most 8 normalized paths each. Default []. Sort on save. Write folders and the *skill export* permission require each other. |
| model | Enabled eligible registry name (1–64 bytes) or null, default null. Later registry changes may make a saved selection unavailable. |
| max_minutes | Integer 1–60, default 10. |
| budget_cents | Integer US cents 1–10,000, default 100. Null turns off recorded-spend stopping. |

Trim text ends. Reject NUL, other C0 controls except LF and TAB in instructions, unknown keys, duplicate permissions and wrong types (including bool as int). Limit to 100 active custom jobs per project, plus the 3 built-ins. List built-ins in §8 order, then custom jobs by title COLLATE NOCASE and slug. Include deleted jobs only on request. Copy is available while a run is open. Edit and delete are refused while open. Edit requires the current revision and increments it only on change. Delete is soft and increments revision. Keep definitions and history indefinitely within the project. History is newest first, 20 runs by default, allowable range 1–100, with an exclusive descending run ID cursor.

Package the three presets as versioned JSON in *pmtool/templates/skills/*. A missing preset is synthesized on read with null id/created/updated and revision 0. The first edit, delete or run materializes it inside the write transaction, accepting displayed revision 0. Store revision 1 after a first run or a no-op edit, and revision 2 after a changed edit or deletion. Copy reads the effective source without materializing it. Existing untouched presets preview an available version as stored revision + 1. Within the next edit, delete or run transaction, compare to the preview revision, then materialize the upgrade and apply the usual mutation increment, if any. Store SHA-256 of normalized editable recipe fields (every field in the table except model and slug), as shipped at materialization or upgrade. Compare the saved fields against that hash to determine customization. Preserve model, slug, deletion and run history across version changes. Leave a customized or deleted definition alone. “Copy built-in version” creates a plain new job from the currently packaged recipe, carries over the source model, and is available even for a deleted preset. No in-place reset. Rejected overwriting local edits and reseeding deleted definitions.

### User CLI

Global flags precede the namespace, for example *pm -p PROJECT --json skill list*. File arguments read a UTF-8 JSON object, at most 32 KiB, from PATH or stdin with '-'. Add uses the definition fields and requires slug, title and instructions. Edit takes a partial definition without slug. Copy defaults to the source title plus “ (copy)”, truncating the source title at a UTF-8 boundary to fit 80 bytes. All user-facing commands have the corresponding API JSON in §9.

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

Reuse detached launch, argv assembly and process supervision from *worker_runtime.py*, *worker_wrap.py* and *squad_runtime.py*. Factor a runner profile with fixed tools, working directory and stdin mode. Keep existing task-worker behavior. Reuse *codex_preflight* for the API-key versus login decision and deadline conversion. Reuse the assistant's question, fencing and Claude stream conventions and Insights' separation of background execution, settlement and display.

Select the saved registry row by name and snapshot it at claim. Allow Anthropic runner agent or claude via the headless Claude profile with model_id or seeded alias, and OpenAI runner codex with an explicit model_id. Refuse missing/disabled models, other runners, command overrides and custom base URLs. Ignore worker-specific sandbox, stdin, environment, tools and routing options. Resolve only the selected model's dedicated API key with the registry resolver used by *worker_runtime.child_env*. Pass it only under ANTHROPIC_API_KEY or OPENAI_API_KEY as appropriate. Key auth skips the usual Codex login check. Ambient subscription login is ineligible because it would require importing private account state into the runner. Never fall back to another model. Use the real-agent guard against the host installation and database before any real invocation. Classify packaged runners as default binaries for the existing terminal/trial guard, with the normal opt-in rules. Fake-agent injection belongs only to fixtures, outside the public launch/configuration interface.

Preflight checks model, folders, isolated runtime availability, credential existence, and price for a finite Codex limit. No credential network probe. In one immediate transaction, compare revision, materialize the preset if necessary, snapshot definition/model/active sprint and reserve a run. Use the unique index for one open run per job, including waiting. Add skill starting/running/stopping to *model_slots.open_runs* and the existing worker slot calculation once per run, sharing the atomic claim with task starts. Waiting releases its model slot. Answer checks and reacquires a slot atomically. A full worker pool yields 409 “No worker slot is free for this model.” No queue, automatic schedules or retries.

A successful claim writes starting, including the segment nonce before any external process is created, and emits skill_run_start. The host wrapper receives the run ID and nonce and checks the durable starting claim before creating the container. Persist its PID and exact container ID before launching the model. A late or revoked handoff closes the channel and removes that container without invoking the model. Identify a partially created container by exact segment nonce when the ID was not yet saved. The supervisor records running after spawn. A start returns 202 with the current row. A failed spawn after claim is recorded as failed. Reconcile an unhanded-off starting run after 30 seconds, using reason launch_lost. Exit 0 with a staged result succeeds, exit 0 without either staged output fails with no_result, and nonzero exit fails with runner_error. Missing supervisor plus confirmed container removal and no exit record fails with runner_lost. A normal exit with a staged question switches to waiting. Stop sets stopping and revokes the broker immediately, sends TERM to the verified wrapper, waits 10 seconds and then escalates, with the container cleanup in §4. Stop while waiting closes immediately. Stop on an already terminal run is a successful no-op. A repeated Delete using the new revision is a successful no-op. An obsolete revision still gets 409. Repeating Stop returns the current row. Each transition checks expected state and segment inside a transaction. If a terminal result races Stop, the first committed transition out of running wins. Preserve mutations that already committed in every terminal state.

Use *worker_wrap --deadline* and its monotonic clock, with remaining whole seconds on the second segment. Round each completed segment's elapsed seconds up. Pending time takes none. Settle an expired time limit as timed_out. Unanswered questions expire after 7 UTC days and settle timed_out with reason answer_expired. Reuse the worker wake pattern with a trusted *--then* finalizer and a per-segment end stamp in *workers_ended.watch_paths/appeared*. The supervisor calls the same idempotent finalizer on its ordinary exit paths. Board poll, CLI read and server startup can settle missing exit notifications or cleanup and cannot start an agent. Terminal states record ended once. If the container cannot be inspected or removed, retain the claim and the slot in stopping until cleanup is confirmed.

Rejected a task worktree or synthetic task, which introduces task run numbers, review and commit privileges. Rejected the request launcher as the primary path because its state is tied to request IDs and its runner is Claude-only. Rejected a separate slot pool and elapsed wall time that includes the user's wait.

## 4. Enforced permissions

### Isolation and transport

Use a local Linux Docker Engine or Docker Desktop Linux containers as a prerequisite for Run only. pm remains stdlib Python, and the user installs the engine and builds the image from *pmtool/templates/skills/runtime/Dockerfile*. Use the runtime template directory as the Docker build context. The file takes explicit user-selected *CLAUDE_VERSION* and *CODEX_VERSION* build args, has no implicit latest values, and installs the official npm packages *@anthropic-ai/claude-code* and *@openai/codex* at those versions, Python 3 and the guest bootstrap. The runtime template includes *bootstrap.py* and *pm-shim.py*, installed at */opt/skillpm/bootstrap* and */opt/skillpm/bin/pm*. Document the exact tested versions after the real check. Start only an already-built local image with label *org.skillpm.skill-runtime=1*, selected by *PM_SKILL_IMAGE* (default *skillpm-skill-runtime:1*). Resolve to its local immutable image ID before claim. Accept only local Unix-socket Docker contexts. List, edit and history work without the engine. Run fails closed with “Set up the isolated skill runner on this computer.” if the engine, image or isolation preflight is missing. It never pulls an image or installs a plugin.

Start one Linux container per segment, fixed entry point */opt/skillpm/bootstrap*, named *skillpm-skill-HEX* with a fresh 128-bit random hex nonce also recorded as label *org.skillpm.skill-run*. Use *--network none --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 --pids-limit 96 --memory 1g --cpus 1 --tmpfs /tmp:rw,nosuid,nodev,size=128m,mode=1777 --init --pull never*, with stdin attached and no TTY. Set *--log-driver none* and attach stdin/stdout/stderr. No host mounts, daemon socket, host namespaces, published ports, extra devices, CLI configurations, logs or sockets. The bootstrap creates disposable home and working directories under /tmp. Verify the inspected configuration and exact label before starting agent commands. The only direct network interface in the container is loopback. The host runner supervises the container separately from its attached Docker client. See [Docker none networking](https://docs.docker.com/engine/network/drivers/none/) and [Docker run controls](https://docs.docker.com/reference/cli/docker/container/run/).

Use *docker create -i* with the fixed entry point, then *docker start -ai* for a single framed channel. Bootstrap and host exchange compact newline-delimited JSON with a maximum frame of 128 KiB, including boot data. Send boot once with *{argv,env,brief,remaining_seconds}*, then zero or more *input* frames with *{path,base64}* (48 KiB raw chunks at most, append to that guest path), then *launch* with *{}*. For an empty file send one empty chunk. Frames are *{type, id, data}*. Positive integer IDs are scoped to a segment. The host uses even IDs and the guest odd IDs for opening exchanges. Replies and subsequent tunnel data/close use the opening ID. Opening IDs are never reused. Use id 0 for boot, input, launch, ready, agent_line, cancel and exit. The bootstrap sends *ready* with *{}* after receiving launch and starting the runner. Guest sends *command* with *data:{argv:[...] }*, *proxy_open* with *data:{authority}*, *proxy_data* with *data:{base64}*, *proxy_close* with *data:{}*, and *agent_line* with *data:{stream,line}*. Host sends *command_reply* with *data:{exit, body}*, *proxy_opened* with *data:{ok}*, outbound *proxy_data/proxy_close*, and *cancel*. Bootstrap sends an *exit* frame with *data:{returncode}* and exits with the same code. Only the bootstrap owns Docker stdin/stdout. The agent's stdout and stderr are pipes to it, and the agent gets neither the channel's descriptors nor the Docker client. Regardless of source, validate every frame and fail closed on invalid frames, repeated opens or out-of-sequence frames. The agent's local pm shim and HTTPS proxy are separate guest loopback services supplied by the bootstrap. Auth to the host broker is the identity of the attached run and segment, not a token the model can set.

Set HTTP_PROXY and HTTPS_PROXY to the guest loopback proxy and clear bypass lists. Relay only HTTPS CONNECT for the chosen provider's exact authority on port 443 (*api.anthropic.com:443* or *api.openai.com:443*), in at most 8 concurrent tunnels with 15-second connect and 60-second idle timeouts. Resolve on the host, refuse non-global addresses, connect to the validated address, and relay bytes with provider TLS end to end. Never accept an agent-selected IP, arbitrary domain, plain HTTP or local listener. Stream and bound per-tunnel buffers at 64 KiB. Close all tunnels on stop, timeout, budget stop, isolation failure or exit. Staging a result or question closes only the command channel, allowing the runner to flush its final usage. Pass only the dedicated key, clear inherited CLI configuration, disable optional integrations and telemetry, and keep the key out of argv, reports and persistable logs. The agent can make provider requests under that key, so document provider-side billing controls separately from the recorded-spend limit. Keep the dedicated key in memory only. Compare a process-local fingerprint at resume only if still available, otherwise resolve the current dedicated key for the snapshotted registry row again. Resume may use a rotated key for the same provider. Trust the installed image, engine and kernel. Scope of isolation is host projects and host services.

Reuse the worker Claude stream profile with Bash only, pre-allowed for “Bash(pm *)”, 40 turns per segment, the existing no-questions permission mode and strict empty MCP configuration. Run Codex with *--ask-for-approval never* and *--sandbox danger-full-access* inside the verified container, JSON output, a fresh empty configuration home, and the brief on stdin. Here full access covers the guest only. The container and broker enforce host permissions. A second runner sandbox would depend on container support for nested namespaces and is unnecessary for the host boundary. Before releasing a claim, inspect/remove the exact labeled container using *docker rm -f*, including ordinary exit and unexpected supervisor exit. The guest bootstrap also has a monotonic deadline and a control-channel EOF watchdog that exits the container. The trusted host supervisor has a 2-second broker tick and kills the container when the wrapper dies, based on the recorded wrapper identity. Reconciliation can finish teardown even after both host processes die. Never signal or remove by an unverified PID/name.

### Folder permissions

Use normalized project-relative directory names in both lists. Components match *[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}*, total 240 bytes. No empty, dot or parent component. The host resolves the project root using pm's existing project/repo lookup (folder projects use their registered root). Folder permission requires an existing root. Walk directories with descriptor-relative *open* and O_NOFOLLOW. Refuse symlinks, mount/device crossings, hard-linked regular files, special files and any component starting with a dot. Also refuse canonical overlap with pm data homes, runner state, agent home directories or the project root itself. Exclude subtrees named *node_modules* or *__pycache__*. Check the same rules again at execution. The user selects roots knowing all eligible files in them are exposed to the selected model.

Copy read roots into the guest at */tmp/work/input/<relative path>*, as regular byte copies, before invoking the model. Cap the whole snapshot at 256 files, 256 KiB per file and 4 MiB total. Fail preflight if it exceeds a limit or contains a forbidden entry (explicitly excluded subtrees are skipped). Keep the same private host snapshot for both segments. No other project folders are visible. Model writes in scratch are disposable.

A permitted *pm skill export ROOT NAME TEXT* creates a UTF-8 file under the exact allowed write root with single-component NAME under the same grammar, maximum 64 bytes. TEXT is at most 16,384 bytes and goes through the existing agent-text sanitizer. Require an open verified run and check path again. Use an exclusive create with no symlink follow and mode 0600. Refuse existing files, overwrites and deletes. Remove a partial file if the write fails. Record skill_export with its relative path. If file creation succeeded but its event cannot commit, clean up the file in the same request and fail. A crash between the two resources can leave a complete export without a receipt. Preserve it as an existing file and never overwrite or silently retry it.

### Command capabilities and attribution

The guest receives only the shim named *pm*. It sends argv and prints one JSON body to stdout and exits 0 or 2. The broker chooses the project, current run and segment from the attachment. It does not invoke a shell or forward argv to the general CLI dispatcher. Refusals use *{error}* with exit 2. Denied capability: “This saved job does not allow COMMAND.” Inactive segment: “This saved job run is no longer accepting commands.” The host maps an exact argv prefix to a typed validator and calls the corresponding existing domain function with a trusted connection. The following is the entire v1 capability vocabulary. Reads default to at most 25 returned rows (stable ascending slug for tasks and knowledge, ascending ID for triage, descending ID for updates). Clip records to at most 1 KiB per text field with a truncation marker. Detail reads use the same limit. Numeric IDs are positive decimal. Use no positional defaults other than those shown. Broker responses are bounded to 64 KiB.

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

Have *hosts.role_of* recognize skill in the trusted broker dispatch and require *pm_gate.check_skill* before each call. That check matches the capability string and exact validated arguments, confirms the open state, segment and snapshot and runs before any permissive host-off branch or exception handler. Guest environment and supplied options cannot confer authority. Reject project overrides, environment or argv global flags such as *--force-pm* and *--repo*, arbitrary input file args, aliases, shell statements and any command not listed. Treat arguments as data. Revocation is effective before the next mutation by using *db.write_tx* to share the state predicate with the mutation. At most 100 command attempts, 20 successful mutations and 256 KiB total UTF-8 bytes in attempted argument strings per run across both segments, counted in runtime_json. The first attempt over a limit is refused. Ask and done count as commands and can still be used when the mutation cap is reached. Bound text arguments by the tighter of the domain limit and 16 KiB. Actor “worker” is the domain author where required. Scope read/write data to the selected project. Check *kb.enabled* before every KB dispatch. No plugin hooks, API routes or enable/install actions in the broker. For the repo's own built-in KB use its existing domain functions after the enabled check.

Decorate *db._log* via a scoped host context with integer *skill_run* and *skill_segment* fields after masking. Replace any caller-supplied fields of those names while in the broker. Only trusted broker/task-owned lifecycle writes can set them. Preserve existing event types and side effects. Broker output enters the prompt as data. No result links are accepted from the agent. Rejected marker-only gating because a full-access process can unset its role, open SQLite or call the board. Rejected passing host directory mounts or normal agent homes into the guest. Rejected direct host writes or an unrestricted pm CLI proxy because both would bypass argument and project checks.

## 5. Outcome, links and usage

Stage a result with the allowed *pm skill done* command. Its summary is one line, 1–240 UTF-8 bytes, and its detail is plain text, 0–8,192 bytes, default empty. Mask both using the existing agent writer. Render as text. The first accepted question or result closes the segment's command channel. Both remain tentative until that segment exits successfully. On failed or stopped runs show the reason and links to any changes that committed. Rejected scraping the final assistant message as a result because the message is unstructured and does not establish what changed.

- Public run: *{id, project, job_id, slug, title, job_revision, model, runner, state, reason, started, updated, ended, segment, max_minutes, budget_cents, sprint, question, answer, result, usage, links}*. Slug, title, model, runner, sprint and limits are from the snapshot. Question, answer, result and usage are null until available. Result is *{summary,detail}*. Question is *{ask_id,text,since}*. Answer is *{text,at}*.
- *snapshot_json*: *{slug,title,description,instructions,commands,read_folders,write_folders,model,model_id,runner,provider,price,max_minutes,budget_cents,sprint,builtin_key,image_id}*. Price is a registry price copy or null. Credentials and host paths are absent. Model config on resume must still resolve to this model ID/provider/runner with an eligible key. Reuse the captured price and image ID. Preflight failures leave the question pending.
- *runtime_json*: *{nonce,wrapper_pid,container_id,elapsed_seconds,commands,mutations,argument_bytes,finish,staged}*. Identity values and finish default null, counters default 0, staged defaults null and otherwise is *{kind:"question"|"result",data}*. Finish is null or *"stop"|"deadline"|"budget"*. Counters accumulate across segments. Scratch belongs to *<PM_HOME>/skills/runs/<id>/* with 0700 directories and 0600 files. Store the initial private input snapshot under *input/* and per-segment *exit.json* and *done* stamps there (segment directories *1* and *2*). Hold raw model streams in bounded memory and persist only normalized usage, sanitized errors and results. Maximum 64 MiB model stream per segment and 16 KiB per raw line. A limit breach fails with stream_limit. Remove scratch including exit files and snapshots after terminal settlement and wake observation, or after 24 hours if missed. The database is permanent history. Pass the key and rendered prompt to the guest through the active boot channel. Never persist the key, rendered prompt, argv, provider traffic or full transcript.
- Link shape *{kind,ref,action,event_id,available}*. Ref is a task slug, triage integer ID, KB slug, sprint update integer ID or relative export path. Query project events with exact integer skill_run, in event ID order. Map task_add to task/created (event slug or the task ID resolved in the same project), triage_add to triage/created, triage_accept and triage_duplicate to triage/accepted and triage/duplicate and their respective task slug to task/created and task/linked. Map kb_add to knowledge/created, kb_edit to knowledge/updated, sprint_update to sprint_update/created, skill_export to file/created. Deduplicate by (kind,ref,action), keep earliest event ID, cap 100 links. Set available by current existence and visibility in that project, including plugin state for KB. Links survive job deletion and may become unavailable. For exports show the path as text. No model-generated URLs. Count only run-tagged events, never a timestamp window that could capture another writer's work.
- Usage is *{input_tokens,cached_input_tokens,cache_creation_input_tokens,output_tokens,cost_usd,cost_source,partial}*. Counts and cost are numeric or null. Cost source is *claude_reported*, *registry_estimate*, *mixed* or null (mixed is reserved for aggregate views, never emitted for one run). Parse the latest cumulative Claude result for each segment and reuse the existing Claude stream parser conventions. Record uncached plus cached plus cache-creation input as input_tokens when those counters are supplied. Keep cache creation separate. Use Codex turn usage via *run_usage.Tally*, ignoring duplicate end records and using its cached-subset cost formula against the captured price. Codex cache_creation_input_tokens is null. Sum segment counts where present and known cost where available. If some segment data is absent or a segment is interrupted, set partial true, label known totals as “Recorded so far”, and never turn missing numbers into zero. Cost with no valid report or price is null and displays “Cost unknown”. Use “Runner reported $0.0123” or “Estimated $0.0123” with up to six decimals, trimming trailing zeros down to two decimals. Never imply an invoice or a subscription charge.

For bounded Claude runs also pass *--max-budget-usd* with the remaining recorded USD and recognize its budget exit. For Codex require valid registry pricing if a cap is set. Check the cumulative reported or estimated total whenever a usage record arrives. When it reaches or exceeds the configured cents, revoke commands, close the relay and settle budget_reached after teardown. Recheck before resuming and never resume a run at the cap. Poll-independent enforcement lives in the supervisor. UI helper “Stops when reported or estimated spend reaches this amount. A model call can go over.” A blank cap explicitly means “No spend limit”. The provider can bill in-flight work after a stop. A time limit applies even with no cost data. Rejected claiming a hard provider-dollar ceiling or guessing prices and token counts.

Use quiet configuration events skill_job_add/skill_job_edit/skill_job_copy/skill_job_delete with *{slug,revision}*. Use skill_run_start/skill_run_running/skill_run_question/skill_run_answer/skill_run_stopping/skill_run_end with *{skill_run,skill_segment,slug,state,reason}* (reason nullable). No raw question, answer, tool input or command line in these events. skill_export adds *{path}* with broker attribution. Register event kinds with feature hooks, keep the events in the project's normal poll cursor.

## 6. Needs you

Attach questions to the **run ID**, with key *skill:RUN*. There is one optional question per run, only in segment 1 and only with permission. Text is 1–1,000 UTF-8 bytes, plain and masked. The waiting transition sets ask_id to the skill_run_question event ID in the same transaction. Neither a live process nor a model slot stays open while waiting. No mid-turn interactive prompt. A second ask is refused. The guest brief says to submit a question and exit promptly if blocked.

Extend *needs_ask.items* and dispatch in *needs_ask.answer* and its route. The item has *{key,kind:"skill",project,run,task:null,since,ask_id,asker:{who:"skill",squad:null,label:TITLE},header:"Saved job needs you",question:TEXT,context:TITLE,questions:[{header:"Saved job needs you",question:TEXT,multi_select:false,other:true,options:[]}],images:[]}*. Render a textbox labelled “Your answer” and “Send answer”. Omit choices, attachments, Undo and Keep it. The item remains in brief reads with zero task rows. Board uses existing *POST /api/needs/PROJECT/answer* with *{key,seen:{ask_id},answers:[{selected:[],other:TEXT}]}* and existing optional rows. Requires a 1–1,000 UTF-8 byte answer. Images and confirm are refused for this kind. Return existing *{answer,needs}*, with *answer:{key,kind:"skill",said:"Answer saved. The saved job is continuing.",reader:"skill",choice:null,images:0,run:ID}*. Reject stale IDs and repeat sends with 409 *{error:"This question has changed.",stale:true}*. Apply loopback-only before any answer side effect. Route CLI *pm skill answer RUN --file PATH* through the same validator. CLI body is *{ask_id,text}*.

Answer atomically stores the user's wording, increments segment to 2, takes a slot and sets starting. A fresh container gets the snapshotted recipe, prior question, user's answer and current event-derived links, so it can continue without repeating already committed work. Keep question and answer visible in history. If enqueue succeeds and the process then fails, preserve the answer and settle failed. A failed preflight or slot refusal keeps the question and form open. Fence user data where inserted in the agent prompt. It cannot amend permissions. Rejected a synthetic task and assistant request because they imply another workflow, create unrelated records and grant unrelated commands. Rejected keeping a runner occupied while the user deliberates.

## 7. Limits and labels

| State | Board label | Reason for a terminal state |
| --- | --- | --- |
| starting | Starting… | |
| running | Running | |
| waiting | Needs you | |
| stopping | Stopping… | |
| succeeded | Finished | null |
| failed | Failed | launch_lost, runner_lost, spawn_failed, runner_error, no_result, stream_limit or isolation_failed |
| stopped | Stopped | user_stopped |
| timed_out | Time limit reached | deadline or answer_expired (display “Question expired” for the latter) |
| budget_reached | Spend limit reached | budget |

Failed reason text, respectively: “The runner did not start in time.”, “The runner disappeared.”, “The runner could not start.”, “The agent exited with an error.”, “The agent did not send a result.”, “The agent output exceeded the limit.”, “The isolated runner did not pass its checks.” Append a sanitized runner diagnostic only when available, at most 240 bytes, as a separate text line. While stopping, a cleanup error displays “Waiting for the isolated runner to stop.” Result and history always show timestamps, model, state and usage. Waiting belongs to the run, so it occupies the one-run claim. A new Run after settlement uses a fresh ID and the latest definition. Rejected rollback of completed project mutations because another user may already have used them. Rejected parallel runs of one job and deletion of run history.

## 8. Shipped saved jobs

All three ship at version 1, max_minutes 10, budget_cents 100, model null, with both folder lists empty. Preset filename is the key with *.json*, its slug is *builtin-KEY*. Each includes *skill ask* and *skill done* explicitly. Instructions below are the shipped text. Every job has the same history destination. A preset requiring the active sprint or KB is unavailable before launch when absent. The card says “Choose an active sprint first.” or “The knowledge base is off for this project.” The runner also rechecks the prerequisite at dispatch. Renaming/closing the snapshotted sprint invalidates posting for that run.

### sort-triage

Title **Sort new triage items**. Description “Turn clear findings into backlog tasks and link clear duplicates.”

> Read the first 25 new triage items and look for matching tasks in the project. Act on at most 10 items. Mark an item a duplicate only when an existing task describes the same problem. Accept a clear, actionable item into the unscheduled backlog if you can rule out a duplicate from the records you saw. Leave unclear or uncertain items new. If one decision needs the user's answer to proceed, ask one focused question. Report counts of items examined, accepted, marked duplicate and left new, including why items were left. Use only the recorded actions for the counts.

Additional permissions: *triage list, triage show, task list, task show, triage accept, triage duplicate*. Broker limits the preset to 10 changes across both segments. Result shows triage and task links for actual actions. Rejected auto-decline or assigning a sprint/owner because these are planning decisions.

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

*models* contains the eligible enabled choices *[{name,model_id,runner,priced}]* sorted by name. Priced is true for the Claude runner or when Codex has valid registry pricing. Expose no options or credentials. *jobs* on the list route adds *latest_run* (null or *{id,state,updated}*) and *run_disabled_reason* (string or null). Show and mutations return the plain job. The reason priority is deleted, open run, no enabled eligible selected model, finite unpriced Codex cap, missing active sprint, KB disabled. Strings respectively “This saved job was deleted.”, “This saved job already has an open run.”, “Choose an available model.”, “Set a model price or clear the spend limit.”, “Choose an active sprint.” and “Enable Knowledge for this project to run this job.” Check engine, credentials and folders only on Run. Read history with limit+1 and return the last included ID in *next_before* only when another page exists. Unknown project, job or run is 404. Invalid inputs use 400 *{error,field}*. Unauthenticated and unauthorized requests follow board conventions, including 403 “Use the board on this computer to change or run saved jobs.” on the network listener. Revision, open-run and slot conflicts use 409 *{error}*. Stale revision says “This saved job changed. Reload it and try again.” A lost or stale answer uses the shared question wording. Other preflight failures use 400 with *field* respectively *model*, *runtime*, *read_folders*, *write_folders*, *budget_cents* or *sprint*. Missing key says “Set an API key for this model to run saved jobs.” Conflicts have no side effects.

### Page

Register *pageRoute("skills", "/skills")* and “Go to Skill board” via the command menu. Add “Skill board” after Insights in the desktop views with the existing fitting rules and in the phone navigation disclosure, using the same accessibility behavior as Insights. No single-key shortcut. Page heading “Skill board”, primary “New saved job”, secondary “History”. With all projects selected display “Choose a project to see its saved jobs.” New job unavailable. An empty custom list needs no extra heading. If no jobs are available at all show “No saved jobs yet.” Add a “Show deleted” checkbox in History, default off, which adds deleted definitions to the job-filter choices. Global History includes runs of deleted definitions by default. Job history links open the same History view filtered by slug.

Card shows title, description if present, selected model or “Choose a model”, state of latest run when present, and latest run time. Primary “Run” starts immediately on that revision. Replace it with “Stop” while starting, running or waiting. The stopping state shows disabled “Stopping…”. “Result” opens the last run when one exists. The card menu has “Edit”, “Copy”, “History”, “Delete”, and “Copy built-in version” when applicable. Preview disabled reasons beside Run with accessible description. “Needs you” on a waiting card opens its existing Needs you form. Stop is immediate and retains history. Open edits of a job that starts in another tab keep the draft and get 409 on save.

Use native dialogs with “New saved job”, “Edit saved job”, “Copy saved job”, and “Delete saved job?” headings. Field labels in this order: “Name”, “Slug” (creation and copy), “Description”, “Instructions”, “Model”, “Allowed pm commands”, “Folders to read”, “Folders for new files”, “Time limit (minutes)”, “Spend limit (USD)”. Model placeholder “Choose a model”. Save with null permitted. Commands are checkboxes sorted by capability. Folders are one relative path per line. Trim blank lines. Spend converts base-10 decimal dollars with at most two fractional digits to integer cents, blank to null. Show the §5 helper text. Save is last after Cancel. Copy shows only Name and Slug, with suggested slug source plus *-copy* (truncate at a slug boundary, and allow user editing on collision). Copy action is last after Cancel. Delete dialog says “Delete TITLE? You can still see its previous runs.” Actions “Cancel”, “Delete saved job”. Focus the title or first editable field when a dialog opens, then return focus to its trigger or next card heading after delete. On stale edit show the server message and a “Reload saved job” button, which discards the draft only when clicked.

History rows show state, title, model, start and end, and the cost label, with “Load more” using next_before. The newest run appears after a start without replacing a selected historical run. Empty state “No runs yet.” Result detail shows state, model, start/end, active limits, token counts and cost status, then summary, optional detail, question and answer if present, and “Changes” with the event links. Show “No changes recorded.” if empty. For aborted runs show any committed changes and the final state even without a result payload. Reuse the task detail sheet via task slug resolved to current task ID, Triage via */triage?project=PROJECT#item=ID* (select the item's current status and open its detail), KB via *entryUrl/openUrl*, and the existing sprint update popover via */?project=PROJECT#update=ID* (select that update's sprint, open the popover and scroll to its update). For unavailable links render “Unavailable” after the reference. Build links only from validated project object identities. Result detail can be bookmarked as */skills?project=PROJECT#run=ID*. Follow the Knowledge deep-link pattern to preserve the hash on in-page navigation. Back restores list/history position and focus.

Use one card column at 390 px with wrapping actions and 44 px touch targets, two columns at 1024 px, three columns at 1440 px. Switch at 768 and 1280 px. Keep 16 px gutters on phones and 24 px on larger widths. History uses stacked rows below 768 px. Dialogs fit the viewport at 390 px and cap at 640 px on desktop. Use the board's existing component classes and tokens, visible focus and at least 24 px non-touch targets. Plain DOM text nodes for agent/user text and pre-wrap for paragraphs. Announce “Saved job started”, “Stopping saved job”, “Saved job finished”, “Saved job needs you”, or the server refusal via the existing announce helper. Poll only while the view is visible, driven by project skill events and the existing exit wake, with a 2-second fallback while an active row is present. Key cards and history rows by slug/run ID. Ignore responses from the previous project and preserve the open editor, its draft, scroll and focus across polls. Disable each submitted button until its response. No horizontal overflow in light and dark, no animation required.

Rejected copying the task board's lanes because saved jobs have definitions and runs, rather than task status transitions. Rejected a confirmation on every Run because the saved definition already shows the model, access and limits.

## 10. Six build tasks

Dependencies are explicit. Use feature-file discovery and per-task changelog/reference fragments. Keep each JS module under 400 lines, use CSS numbers below 900, and avoid shared dispatcher and generated-file edits. Docs and tests use the contracts above. Where shared code appears below the change is a narrow integration hook.

1. **skills-store-cli** (first). Implement *pmtool/skills.py*, *pmtool/skill_cli.py*, one migration in *pmtool/db.py*, rename/delete integration, and *pmtool/routes/skills.py* for definition routes. Include *reference/skills-store-cli.md*, *docs/storage.md* and *tests/test_skills_store.py*. Define data and error contracts as in §§2 and 9. Starter manifests are shipped by task 5. Unit tests use fixture manifests and no product placeholders are installed. Done when upgrading the previous schema preserves data, cross-project reads and mutations are refused, a stale edit and double delete preserve the original, an enabled conflicting plugin cannot claim *skill*, and fixture preset upgrade/customization/deletion invariants pass through both CLI and routes. Verify the agent-managed surface rejects writes even with the general PM gate disabled.

2. **skills-run-engine** (after 1). Implement *pmtool/skill_runtime.py*, *skill_isolation.py*, *skill_broker.py*, *skill_results.py*, *skill_run_cmd.py* (registration called from *skill_cli.py*, no second root), the runtime template under *pmtool/templates/skills/runtime/* and run routes in *pmtool/routes/skill_runs.py*. Add small hooks to the worker profile, agent guard, host role/gate, model slots/launch claims, event attribution and *workers_ended.py*. Extend *needs_ask.py*, *routes/needs_ask.py* and relevant LAN guard registrations. Document the operator setup in *docs/skill-board.md* and *docs/agent-guard.md*. Done when *test_skill_runtime*, *test_skill_broker*, *test_skill_isolation* and *test_skill_needs* verify both argv profiles, guard, provider relay scope, fail-closed operation, all capability schemas, hostile guest requests with altered markers/project, forbidden paths, simultaneous CLI/API launches, worker slot contention, exact event correlation, normal/failed/missing exit, stop/deadline/budget races and child cleanup, question expiry, single answer/resume and unknown/partial cost. Use fakes in automated tests, plus real isolation with fake binaries in task 6. There must be no native full-access fallback.

3. **skills-board-page** (after 1, parallel with 2). Implement *pmtool/static/skills.js*, *skills-editor.js*, *css/550-skills.css* and *tests/test_skills_board.py*. Register navigation and page frame, CRUD and deleted definitions using the §9 payloads. Export the current project/list reconciler for task 4. Done when real browser input creates, edits, copies and deletes a fixture job, shows why a mutation is disabled, keeps a typed draft on poll and stale conflict, restores focus and has no overflow or contrast failures at 390/1024/1440 in both themes.

4. **skills-board-run** (after 2 and 3). Add *pmtool/static/skill-runs.js*, *skill-run-detail.js*, *css/551-skill-runs.css*, hooks in *needs-ask.js* and its existing data module for the skill form, plus Triage and sprint update deep links. Use *tests/test_skills_board_run.py*. Done when one click starts one fake run, the model and access remain as recorded, Stop removes the process, Needs you handles the one answer with the same run ID, and result history shows only its event-derived links and accurate cost labels. Test keyboard focus, back/reload, concurrent board updates, stale answers, LAN refusal, deleted-job runs and all three viewports in both themes.

5. **skills-builtins** (after 1 and 2, parallel with 3 or 4 when their dependencies are met). Add the exact §8 manifests under *pmtool/templates/skills/*, preset availability and per-preset limits in *pmtool/skills.py* and *skill_broker.py*, *tests/test_skill_builtins.py*, a README feature line and the built-in recipe section in *docs/skill-board.md*. Done when a clean project has exactly the three presets, a fixture model exercises each permitted action and no extra capability, events lead to the correct existing objects, and preset updates preserve edits, deletions, model selection and history. With KB disabled, Run is refused without enabling it.

6. **skills-real-check** (last, after 1–5). Use *tests/test_skill_isolation_container.py* with fake executables against the real isolated container. Test host canaries, path and env escape attempts, host/loopback board and arbitrary egress denial, stopping a descendant in a different process group, and zero lingering containers. Use fresh trial data and the normal real-agent guard. Only after separate user authorization and a user-prepared runner image/trial and dedicated keys passed through test environment variables, run one Claude model and one Codex model on seeded data. Exercise all three recipes with fakes, and use the shortest triage fixture on the two real models, one with a question/resume. Record versions, registry names, terminal states, masked result links, actual observed tokens and cost source and measured time in *docs/qa/skill-board.md*. Include browser screenshots at 390, 1024 and 1440 in light and dark from fake data. Done when these observations and the isolation checks pass. If a supported CLI cannot run within the boundary, report the failing step and keep that runner refused. If real authorization or keys are absent, record the real check as pending. Never mark an unrun check as passed.

Rejected shipping the UI ahead of an enforceable runner or treating fake outputs as proof of real provider behavior. This spike used only a local CLI namespace probe. It did not launch an agent, contact a provider or validate the proposed Docker profile.
