- `pm request wait` follows pm's own code: when a merge changes `pmtool/`
  under a running wait, it waits until the checkout is settled (no `pm
  merge`, git merge or rebase in progress), checks once with the new code
  and exits 0 at once if something waits, else re-executes itself on the
  new code with the time left. A wait started before a merge that adds a
  new kind of thing to wake the PM for (as the Needs you answers did) no
  longer sleeps through it. It exits 4 (`result: "code_changed"`) only
  when it can't follow: "pm was updated, but the new code does not start
  (...): fix it, then start pm request wait again" or "pm was updated:
  start pm request wait again" (`pmtool/request_wait_code.py`).
- `needs_pm` on `pm status`, `pm next`, `pm review`, `pm merge`, `pm run
  finish` and `pm request wait` shows every kind present, also one added
  later with no words of its own yet ("<kind>: <item>", "handle each
  <kind>").
- The /pm skill says what each exit of `pm request wait` means (0, 1, 3, 4)
  and that after `pm merge` a running wait takes care of itself.
