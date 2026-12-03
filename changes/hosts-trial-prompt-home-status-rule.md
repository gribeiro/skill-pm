section: Fixed
- The host trial's prompt no longer stops every run at `pm home status`: only its Data folder and its database must be inside the trial folder; its `Install:` and `pm runs from:` lines name the SkillPM checkout under test and are expected (`scripts/host_trial.sh`, docs/hosts-checklist.md).
