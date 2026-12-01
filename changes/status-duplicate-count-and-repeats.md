section: Fixed
- `pm status` (also `--all` and `--squads`) counts by the same rule as every
  other count: a task done as a duplicate is in neither the total nor done
  (`db.count_tasks()`), and the head line says how many were left out in
  `pm sprint show`'s words ("3 done, 1 duplicate left out"; before, "4 done
  (1 closed as duplicate)"). Done still lists the duplicate's slug, as the
  board's Done lane shows its card; `duplicates` in `--json` is unchanged,
  `counts.done` and `total` no longer hold it. QA: tests/qa
  test_cli_sprint13 (`test_pm_status_lane_counts`) and test_cli_sprint14
  (`RetestDuplicateCounts`) pin the old head line and counts.
- A done duplicate's card says "Duplicate of <task>" once: pm's own note
  "Duplicate of <slug>" is hidden when the relation line shows it.
- On a phone, the open Filters disclosure lists Roadmap in the header's page
  order (after Triage, before Insights), and Tab reaches it there; before,
  it came last, after Command menu.
- A Needs you row with no task (a squad's question, a request, a squad
  waiting in a terminal) is named as a task row is: its title (the squad's
  name), its badge, then the question.
