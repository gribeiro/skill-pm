section: Fixed
- `scripts/browser_sweep.py` retries a failed Chrome class the same way as its first run, without
  screenshots, so "flaky" now means the same test failed and passed under the same conditions. A class
  that fails twice gets a separate screenshot run that never changes the verdict: when only that run
  passes, the summary says "fails without screenshots, passes with them: a timing problem in the test"
  and the class still fails the sweep. Before, the retry saved screenshots, whose pauses hid a test that
  failed every time as flaky.
