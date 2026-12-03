section: Fixed
- Host trial report: six more steps say "works" only on evidence that pm
  did the thing (`scripts/host_trial_report.py`, docs/hosts-checklist.md).
  Step 15 needs pm's `merge` event per task with its merge commit on the
  base (the "Merged into" notes alone are "works with limits"). Step 9
  needs the launched worker's exit 0 and its commits on the task's branch:
  exit 0 with no commit reads "works with limits: ... the worker ran and
  could not commit", and the time limit (`time_limit`) "does not work".
  Step 7 needs a sub-agent session's write to each task and commits on its
  branch since the run started; step 8 needs each sub-agent's id under the
  PM's; step 5 needs `serve.json` from after the trial was made, for the
  trial's database, with its process running or a served request in
  `serve.log`; step 10 needs pm's archive of each run's transcript with
  items. On data shaped like the first real Codex trial, steps 5 and 7 no
  longer read "works".
