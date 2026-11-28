- Two `pm squad launch`/`resume` or `pm worker launch` of the same squad or
  task at once now start one process: a "starting" claim is written before
  the spawn, and the other launch exits with a message naming the process
  holding it (`pmtool/launch_claim.py`). Before, six at once started up to
  four squad leads, and losing worker launches left orphan processes.
