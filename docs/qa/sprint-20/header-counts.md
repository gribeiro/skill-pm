# TouchHeaderCounts.test_two_then_three_digit_counts: flake under load

Cause: on 2026-11-30 the stopped run's log (`/tmp/qa-s19-tidy-run2f/test_board_s11.py.log`) recorded the error as a `TimeoutError` from the Chrome DevTools socket (`board_shots.wait_rendered`, then `Runtime.evaluate`, then `sock.recv`) inside `fresh()` while it opened the last subtest's page (digits=3, 1440, dark, mouse, /inbox). That run took 642 s, with the machine under load. No header assertion failed: the header did not wrap, overflow or clip, and there was no missing count or small touch target.
Re-run on squad/qa on 2026-12-01 (`run_modules.py --browser -k TouchHeaderCounts`): OK, ran 1, 0 failures, 0 errors, 148 s.
The test does not pin a width in px or a set of steps. It asserts behaviour: one row, no overflow, no overlap, nothing past the bar and 44 px touch targets at 1024 and 1440. Nothing was changed, and no product bug was filed.
