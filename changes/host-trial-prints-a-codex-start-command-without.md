section: Fixed
- Host trial: the printed Codex start command now ends with
  `codex -s danger-full-access`, the full access docs/hosts-checklist.md
  prescribes so the PM can write `.git`; a test checks it against the
  checklist's text, in the dry run and after making the trial
  (`scripts/host_trial.sh`).
- Host trial report: step 5 no longer says "works" for a board record
  (`serve.json`) with no `db`; it is "works with limits: ... its database
  could not be verified" (`scripts/host_trial_report.py`).
