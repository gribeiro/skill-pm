- Board copy: the sprint strip no longer shows a "Sprint stats" label (pass-2 copy sheet); on a squad's
  board its one visible line is "Whole sprint, all squads". A running worker's chip says "running, run 1,
  under a minute" instead of "<1m". `tests/test_copy_sheet.py` reads the copy sheet's table in
  `docs/design/pass-2.md` and checks every row on the live pages.
