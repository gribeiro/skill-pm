# Model routing

Which registered model a task's worker runs on, and why. Code:
`pmtool/routing.py` (decision, rules, host mapping, size suggestion),
`pmtool/route_cli.py` (`pm route`), `pmtool/routes/routing.py` (API),
`pmtool/static/task-model.js` (the task sheet's Model row and bulk
commands), `pmtool/static/settings-routing.js` (the rules in
Settings > Models). The user's choice: rules plus an override. Rules in
Settings pick the model by label, priority, size or squad, and a model set
on one task wins.

## The decision

First answer wins:

1. **The task's own model** (`tasks.model`, set with `pm task add|update
   --model`, on the task sheet or in bulk). It overrides everything.
2. **The project's rules**, in order. A rule has one or more conditions,
   and all of them must hold: *label* (the task has any of the rule's
   labels), *priority*, *size*, *squad* (the task's value is one of the
   rule's). The first rule that holds names the model.
3. **The squad default**: a task in a squad gets the squad's
   `worker_model`. This is what squad leads used before routing existed.
4. **The project default**: the project's `worker_model` (today's
   setting).

Step 1 or 2 is skipped with a warning, never an error at launch, when its
model can't run: removed from the registry, or turned off. The next step
then decides. `pm route`, `pm run start` and the task sheet show the
warning. Values are checked when they are written: a task model or a
rule's model must be registered and on, labels must be valid labels, and
squads must exist. A rule must have at least one condition, because a rule
with none would be the project default under another name.

## What a "model" is here

A model is a row of the registry (`pm model`, Settings > Models): a name,
a provider, a model id and a **runner**, which says how `pm worker launch`
runs it (`claude`, `codex`, `command`; `agent` means only the host's
sub-agent tool runs it). A routing decision always names a registry
model. A worker can start in two ways, and `pm route` says what each one
does with that model:

- **`pm worker launch`** runs any registered model whose runner isn't
  `agent`, with that runner. For an `agent` model it says to use the
  host's sub-agent tool, or `--runner claude` to run it headless.
- **Host sub-agents** (the PM's own Agent tool or its equivalent) can run
  only what the host offers. The mapping is `options.host_alias` on the
  registry model, an object from host kind to that host's model name, for
  example `{"claude-code": "opus", "codex": "gpt-5-codex", "antigravity":
  "pro"}`. It needs no migration, because options are already a JSON
  object. There is one convention: in Claude Code, a model with the
  `agent` runner is the Agent tool's model named by its model id, so the
  seeded `opus`, `sonnet` and `haiku` need no alias. A model with no
  mapping is **not available in this host**. `pm route` then says: "run
  it with pm worker launch (runner X)" when that can run it, and what a
  sub-agent would run on: the fallback. The fallback is the default's
  mapping when it has one, else the session's own model (Codex and
  Antigravity: `inherit`; Claude Code: leave the Agent tool's model
  unset), "the task runs as a sub-agent on the session's own model"
  (`session_model: true`). What such a run records, and the model it
  really ran on: [hosts.md](hosts.md), "Which model a sub-agent runs on".

Setting the mapping: Settings > Models' form has a "Name in each host"
group for every provider (Claude Code, Codex, Antigravity, each optional;
the model list's "Sub-agent in" row shows the result), or `pm model
update NAME --host-alias codex=gpt-5-codex --host-alias antigravity=pro`
(or on `pm model add`; `HOST=` removes one, `--unset-option host_alias`
drops them all; `--option 'host_alias={...}'` still works). Names are
checked like other identifiers (`model_registry.check_host_alias`: 1-64
letters, digits, `.`, `_`, `:`, `-`; refused when one looks like a
secret); an empty name means the host can't run it. Without a mapping a routed model is not
available as a Codex or Antigravity sub-agent, so routing it there means
`pm worker launch` (when its runner can run it) or the fallback.

`pm route SLUG` prints this for the host pm runs in, or for all three
(Claude Code, Codex, Antigravity) when it runs in none. `--host` picks one,
and `--json` always gives all three under `hosts`.

## Task size

I chose an **explicit size**: `S`, `M` or `L`, set by the PM or the user
and optional (`tasks.size`, NULL when it isn't set). A task with no size
never matches a size condition. A silent estimate that changes which model
runs would be hard to trust or explain: the same task could switch models
because someone added a paragraph. So the estimate is only a
**suggestion**, labelled as one. `pm route` shows it ("size: not set
(suggested M from detail 1,820 characters, 2 sub-tasks, 3 files named; a
suggestion only ...)"), and so do the task sheet's Size select and
`pm task lint` (a "no size (suggested ...)" line that never fails it). It is
based on the detail's length, its sub-task count and the distinct file
paths it names: `L` from 3,000 characters, 4 sub-tasks or 8 files; `S`
under 600 characters with no sub-task and at most 2 files; `M` otherwise.

## Storage

Migration **v15**, additive only:

- `tasks.model`: a model name, or NULL (route by the rules).
- `tasks.size`: `S`, `M`, `L`, or NULL, with a CHECK constraint.
- `route_rules (id, project, position, labels, priorities, sizes, squads,
  model, created, updated)`. Each condition is a JSON list, and an empty
  list means no condition.

The rules get a table, not a JSON pref, because a migration was needed for
the two task columns anyway. A table also lets each rule be one row with
its own position, so add, move and remove happen under the write lock
(`db.write_tx`) and nothing is rewritten wholesale. Existing tasks get NULL
for both columns and route exactly as before.

`secret_columns.py` classifies the columns: model, labels, squads and
values are identifiers, refused if they hold a secret, and size is an
enum. The rule writers are registered in `text_mask.WRITERS`. `pm project
rename` carries `route_rules.project`.

Routing many tasks (`pm next`) reads the rules, the models, the project and
its squads once: four statements whatever the number of tasks
(`routing.load`), so `tests/test_batch_reads.py`'s budgets hold.

## Who may edit rules

Rules are a project setting. The user (the board, or `pm` at a terminal)
and the PM may edit them. Workers, squad leads and the request assistant
are refused: `pm route rule add|update|remove|move` is a PM-only command
in `pmtool/pm_gate.py` (`docs/hosts.md`, "Who may run what"). Reading them
(`pm route`, `pm route rule list`) is open to everyone. A task's own model
and size are task fields, so anyone who may edit the task may set them.

## Where routing takes effect

- `pm next --json` and `pm task show --json` carry `routed_model`,
  `routed_by` (`task`, `rule`, `squad`, `project`) and `routed_rule`.
- `pm run start` defaults `--model` to the routed model. The run records
  `routed_model` and `routed_by` next to `model` (the model it actually
  used). When the routed model wasn't available in the host and the PM
  fell back, the two differ, and Insights' per-model figures can later be
  read as "did the rule help".
- `pm worker launch` uses the routed model and its runner (unless
  `--model`), and records the same two fields.
- Squad leads' system prompt lists each open task's routed model.
- `skills/pm/SKILL.md` has the PM launch each worker on its routed model,
  map it to the host's choice with `pm route`, and say so in the run note
  when it falls back.
