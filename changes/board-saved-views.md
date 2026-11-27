- Saved views and favourites on the board (the idea of Linear's custom views). A Views menu at
  the start of the filter row (`V`) switches between built-in views (All tasks, Needs me,
  Running now, Recently done) and saved ones; "Save current view…" stores the filters, display
  options, sprint, "Show closed" and the needs-you toggle under a name, and a changed view shows
  "modified" with "Update view" and "Save as new". "Manage views" renames, reorders and deletes
  them. The URL carries the view (`?view=<name>`, plus `d=` for unsaved changes) so it can be
  bookmarked, without changing your stored display options. A star on the detail sheet, in the
  card menu (`F` on a focused card) and on views in the menu pins them to a Favourites row under
  the filter row (reorder with `Alt+←/→` or by dragging). Stored in the database
  (`/api/views/<project>`, `/api/favourites/<project>`); `pm view list|show|add|delete` reads and
  edits them from the CLI.
