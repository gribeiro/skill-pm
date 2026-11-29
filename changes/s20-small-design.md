- Board copy: the sprint strip no longer shows a "Sprint stats" label (pass-2 copy sheet); on a squad's
  board its one visible line is "Whole sprint, all squads". A running worker's chip says "running, run 1,
  under a minute" instead of "<1m". `tests/test_copy_sheet.py` reads the copy sheet's table in
  `docs/design/pass-2.md` and checks every row on the live pages.
- Knowledge base: an entry's page keeps the page head's sentence, as every other page does. The header's
  view links sit in the same place on every view: the current view is no longer semibold (its fill and
  colour mark it), which had moved the links after it by 1 or 2 px (`css/870-view-links-place.css`).
- Board: grouped by squad, an archived squad's row says "<name> (archived)", as the squad filter does.
