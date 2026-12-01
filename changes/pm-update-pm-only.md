section: Fixed
- `pm update` is a PM-only command (`pm_gate.PM_ONLY`): the user at a terminal
  and the PM session run it; another host session, a squad lead, a worker, the
  request assistant or a sub-agent is refused before anything runs. `--check`
  and `--dry-run` stay open to everyone. The automatic update runs without the
  agent markers the board server inherited, so it is never refused nor counted
  as a PM claim.
