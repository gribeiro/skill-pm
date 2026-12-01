section: Fixed
- Three tests no longer fail when the machine sleeps mid-run (the wall clock jumps while every process
  is frozen): `test_standalone_e2e` lists a Codex PM's sub-agents with the connected window widened,
  the fake squad lead of `test_squad_runtime` ends after 120 s of its own running time instead of the
  wall clock, and the racers of `test_launch_claim` judge claims by their live pid only.
