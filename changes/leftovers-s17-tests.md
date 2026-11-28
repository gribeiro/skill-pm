- Tests: `scripts/run_tests.py` gives a unit of several modules 120 s per
  module (at least 900 s), so `--serial` (all 180 modules in one process,
  6 hours at most) no longer times out on a loaded machine.
