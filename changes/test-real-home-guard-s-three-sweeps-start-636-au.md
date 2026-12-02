section: Changed
- Tests: the real-home guard's copy of `pmtool` now carries bytecode compiled once from its own files, so the three every-command sweeps (636 traced `pm` processes) no longer recompile each module in every process. Every command is still run from the copy in all three home layouts, under the same audit hook and the same checks.
