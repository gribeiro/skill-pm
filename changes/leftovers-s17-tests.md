- Tests: `scripts/run_tests.py` gives a unit of several modules 120 s per
  module (at least 900 s), so `--serial` (all 180 modules in one process,
  6 hours at most) no longer times out on a loaded machine.
- State files: the squad and worker state, the runner's exit file and the
  board server's `serve.json` are written like the request state, through
  a temp file of each write's own (`pmtool/state_file.py`), so two writers
  no longer rename each other's temp file away; readers read only the
  final file and try once more. Starting a request's assistant run now
  holds the request's state lock, so a run started at the same time by
  another process isn't lost.
- Plugins: a hook that times out can no longer use the database: its
  `hctx.conn` raises `HookCancelled` and a connection it opened is refused
  every statement. The store's path is fixed when the hook is called, so
  a late hook never opens another store.
- Fewer git processes: each `pm` command asks git once for what can't
  change while it runs (the work tree's top level and git dir, the base
  branch, git's version) and reads `pm.project` from git only when the
  repository's config has a `[pm]` section. `pm status` runs 1 git
  process instead of 3, `pm merge` 16 instead of 22.
- Faster `pm` start-up: a command imports only the CLI modules it needs
  (the others' names and help come from `pmtool/cli_index.json`, used only
  while each module is unchanged), and never the board server unless it
  serves. `pm next` and `pm --help` take about 0.15 CPU-seconds instead
  of 0.29, `pm status` 0.20 instead of 0.28. A new `*_cli.py` needs no
  index edit; `python3 -m pmtool.cli_index --write` brings it up to date.
- Squads: two `pm squad launch` or `resume` at once could both start a
  lead when one finished launching between the other's running check and
  its claim. The claim now compares with the squad as the running check
  saw it.
