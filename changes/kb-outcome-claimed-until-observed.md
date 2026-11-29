- Knowledge base: every outcome says who saw it, **claimed** (by the
  change's author or whoever merged it, from its own tests) or
  **observed** (by QA, you, or a later task or run), derived from who
  wrote it and where, for existing outcomes too (no migration, nothing
  rewritten; `kb.outcome_basis`, docs/kb/design.md section 7). A claimed
  "worked" never reads as a plain one in `pm kb show`, `list`, `search`,
  briefs, exports, the Knowledge page, the findings engine (a claimed
  latest fix no longer ranks a problem lower) or the analyst's sources.
- `pm kb confirm ENTRY N --observed "..." [--status S] [--observed-by
  TASK[#RUN]]` records an observation and keeps the claim; it refuses
  another claim before writing. `--observed-by` also on `pm kb outcome`.
- `pm kb list --claimed` lists the claims nobody else has observed,
  oldest first, with task and merge; `pm status --json` counts them
  (`knowledge.claimed`); `pm run finish`/`pm merge`'s reminder says an
  outcome recorded now is a claim; QA's sprint task lists the delivered
  tasks' claims to confirm or refute.
- `--observer "QA: qa-sprint-20"` on a claim names who will observe it;
  a claim naming nobody is marked "no observer named" / "NO OBSERVER
  NAMED" in `pm kb show`, `--claimed` and QA's brief.
- `pm kb export --format import` writes the import format; `pm kb
  import` takes `outcomes` (a claim and its observations), `author`,
  `basis` and `expected_observer` on an outcome.
- Knowledge page: a claimed status is an outlined, dashed badge with
  "Claimed, not yet observed"; a Claimed filter; Confirm and Refute on a
  waiting claim (your click is an observation).
