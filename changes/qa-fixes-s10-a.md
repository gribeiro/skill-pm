- The board reloads itself again when it's idle and `pm serve` restarts
  with a new build: `stale.js` now counts as unsaved typing only text the
  user typed into a field (trusted input events) that differs from what
  the field held before, never text a script put there (the Sprint
  combobox's label, the search restored from the URL, a form filled from
  the server). A field stops counting once emptied or once the page fires
  `pm-draft-saved` on it (the detail sheet's notes, Settings fields);
  comboboxes and `data-draft="none"` fields (the search) never count.
- The "A new version of the board is ready" note's Reload button works
  with the detail sheet or any other modal dialog open: the note is a
  manual popover moved into the top-most open modal dialog (and back when
  it closes), so it's clickable and reachable with Tab, never takes the
  focus, and a click reloads without closing the sheet first. When a field
  holds typed text a reload would lose, it says "Reloading now loses the
  text you typed." (comment and Ask drafts, kept in sessionStorage, are
  marked `data-draft="kept"` and don't count).
- `pm inbox --limit` must be at least 1 (0 or a negative number exits 2
  with "pm: error: --limit must be at least 1", like `GET /api/inbox`'s
  clamp; `-1` used to drop the last item). The text output agrees with its
  header line: "Nothing is waiting on you." only when nothing waits; with
  `--unread` when what waits is read it says "N items wait on you, already
  read: run pm inbox without --unread to see them."; with `--unread` a
  section's count is its unread count ("Waiting on you (1 unread):"); and
  a cut page ends with "More items than shown: raise --limit (now N)."
