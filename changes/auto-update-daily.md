- The board keeps pm on the newest release by itself: about once a day,
  when no worker, squad lead, merge or request assistant is running, the
  board server started by `pm serve --ensure` does what `pm update` does
  and moves to the new code; busy, it tries again about every hour. The
  switch is **Update automatically** in the new Settings > Updates section
  (the global pref `update.auto`, on by default; `pm prefs set update.auto
  false --global` turns it off, and then nothing is checked or fetched).
  Settings shows the installed version, the newest release, the last check
  and why it did not update, in plain words, with a Check now button. A
  refusal (local changes, a development checkout, no network) is a quiet
  skip until the next day. Automatic updates keep the last 5 database
  backups `pm update` made, and each update shows in Activity.
