section: Fixed
- A machine sleep no longer lets a second `pm squad launch`, `resume` or `pm worker launch` start while the
  first is frozen between its claim and its record: a launch claim older than 120 s still counts while its
  holder is the same live process on this machine (its pid and start time; `pmtool/launch_claim.py`). A
  holder that is gone, on another machine or that `ps` can't answer for is judged by the 120 s as before.
- Test fakes and waits are bounded by the monotonic clock, which a sleep does not move; the wall-clock
  jump a sleep causes can be reproduced in tests with `tests/clock_jump.py`.
