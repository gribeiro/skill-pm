- The board reloads itself again when it's idle and `pm serve` restarts
  with a new build: `stale.js` now counts as unsaved typing only text the
  user typed into a field (trusted input events) that differs from what
  the field held before, never text a script put there (the Sprint
  combobox's label, the search restored from the URL, a form filled from
  the server). A field stops counting once emptied or once the page fires
  `pm-draft-saved` on it (the detail sheet's notes, Settings fields);
  comboboxes and `data-draft="none"` fields (the search) never count.
