- Board copy: the sprint strip no longer shows a "Sprint stats" label (pass-2 copy sheet); on a squad's
  board its one visible line is "Whole sprint, all squads". A running worker's chip says "running, run 1,
  under a minute" instead of "<1m". `tests/test_copy_sheet.py` reads the copy sheet's table in
  `docs/design/pass-2.md` and checks every row on the live pages.
- Knowledge base: an entry's page keeps the page head's sentence, as every other page does. The header's
  view links sit in the same place on every view: the current view is no longer semibold (its fill and
  colour mark it), which had moved the links after it by 1 or 2 px (`css/870-view-links-place.css`).
- Board: grouped by squad, an archived squad's row says "<name> (archived)", as the squad filter does.
- `pm sprint delete` by you at a terminal counts as yours, as on the board: a roadmap goal planned into
  the sprint goes back to approved and waits on the PM again. Its refusal for a sprint with tasks names
  `pm task update SLUG --sprint` and `pm task drop`. The PM's last check of the requests waiting on it is
  also recorded from `pm request wait` and the commands that lead with `needs_pm` (a hook looked up a
  function that did not exist).
- Settings: Project is in four groups (What the PM works from, Branches and merging, Workers and the PM,
  Archive); "Connected" says when no host session is connected instead of showing nothing; Data says once
  that PM_DB or PM_HOME chose the database; "Show keyboard shortcuts" moved from Server to Board; a theme
  card's credit stays within two lines.
