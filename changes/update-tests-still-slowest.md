section: Changed
- The `pm update` tests take about half the time and CPU: each test's copy
  of the update world is one clonefile(2) per folder on APFS instead of
  `cp -cpR` cloning about 3,600 files one by one (0.7 s of system time a
  test), the world's repositories are packed (about 1,600 files to copy and
  remove instead of 3,600), and their indexes no longer make git hash every
  file again at each test's first `git status` or `git add` (core.checkStat
  minimal, the checked-out files a minute old). StrayTagTest makes its 290
  annotated tags with one `git fast-import` instead of 290 `git tag` calls.
  Same tests, same assertions, a real `pm update` wherever one is asserted
  on.
