- Theme per project: a project can have its own theme, so the board shows
  at a glance which project is open. Settings > Board's theme gallery has
  "A pick applies to: This project (NAME) / All projects" and "Use the
  board's theme"; the command menu has "Theme for this project: ..." rows;
  `pm -p NAME prefs set board.theme-name nord` sets it and `pm -p NAME
  prefs unset board.theme-name` clears it. It is the project pref
  `board.theme-name`, shared by every browser, applied before the first
  paint and at once on a project switch (announced). The mode (System,
  Light, Dark) stays one choice; a project without its own theme looks
  exactly as before.
