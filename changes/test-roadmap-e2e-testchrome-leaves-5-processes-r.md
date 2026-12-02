section: Fixed
- `pm update` drops the cached bytecode of each Python file the switch changed. Python treats a `.pyc` as current
  when its source has the same size and the same mtime (to the second) as when it was compiled, so two
  switches within one second (`pm update`, then `pm update --to` the release before) could run the first
  version's `pmtool/__init__.py` and print the wrong `pm --version` (`pmtool/update.py`).
- The roadmap's Chrome checks stop every owner run, wrapper watchdog and fake `pm` call left in their folder
  when the class ends, also when a test or the class setup fails (`tests/serve_procs.py` `stop_in`).
