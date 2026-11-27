- The board's remembered choices are saved in the database (`GET`/`PUT /api/prefs`) instead of
  one browser's `localStorage`, so every browser shows the board the same way: "Show closed",
  the Activity rail, the burn-up fold, the collapsed swimlane rows (per project), the command
  menu's recent rows, the project the board opens on and the Manual order hint. A change in one
  browser shows in another within a poll. A local copy is used only for the first paint and
  offline; a write the server doesn't take stays for the page and the board says so once.
  Values kept in the browser by older versions are moved into prefs on the first load.
- The theme stays per device, and your latest pick is also the theme a new browser starts with.
- Settings > Board says where each choice is kept: "Saved for every browser", or "Kept on this
  device" for the theme (fixes qa-bug-settings-board-no-density).
- `GET /api/events?project=` also returns global pref writes, so a board showing one project
  hears about choices made in another browser.
