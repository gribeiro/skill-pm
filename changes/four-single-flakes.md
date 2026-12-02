section: Fixed
- Three tests that failed once and passed on retry no longer do:
  `test_needs_setup`'s Node check waits for the row's click to open the
  thread instead of pausing 10 ms (a slow module load printed the result
  without it: `KeyError: 'opened'`); `test_serve_lifeline`'s fake board
  server is handed back once it runs its script (a framework Python execs
  a second time after start, and `ps` shows no arguments meanwhile, so the
  server was not found); `test_squads_page_data`'s "starting" squad no
  longer turns "not started" after a machine sleep (the claim's TTL is
  wall-clock time, and the test's fake `ps` can't vouch for its holder).
