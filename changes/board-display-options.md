- Board display options (`Shift+V` or the "Display" button in the filter row): group the board into
  collapsible swimlane rows by priority, owner, sprint, squad or label (with counts, "Show empty
  groups"; dropping a card in another row also sets that row's priority, owner, sprint or label),
  order lanes by priority, last updated, created or title in either direction, show or hide card
  fields (slug, priority, owner, sprint, labels, run badges, git chip, "waits on", updated time),
  and a compact density. `Ctrl+B` / `⌘B` switches to a dense list layout of the same cards.
  Kept per project in the `board.display` pref (`GET`/`PUT /api/prefs`), cached in the browser
  for the first paint, with "Reset to default" and command-menu entries
  (`static/display.js`, `display-ui.js`, `display-move.js`).
