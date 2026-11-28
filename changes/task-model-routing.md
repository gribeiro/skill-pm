- Model routing: a task's worker runs on the model its routing decides. A
  model set on the task (`pm task add|update --model`, the task sheet,
  bulk edit) wins; else the project's ordered rules (`pm route rule
  add|list|update|remove|move`, Settings > Models: label, priority, size
  and squad conditions, first match wins); else the squad's or project's
  worker model. A rule whose model was removed is skipped with a warning.
  `pm route SLUG` explains the choice and what each host's sub-agent tool
  or `pm worker launch` would run. `pm run start` and `pm worker launch`
  default to the routed model and record `routed_model` / `routed_by` on
  the run; `pm next --json` and `pm task show --json` carry them. Tasks
  get an optional size (S, M, L), with a suggested one shown, never
  applied. Schema v15 (`tasks.model`, `tasks.size`, `route_rules`); see
  `docs/routing.md`.
