- Sprint names said once: the Ask the PM result's filed task, the bulk-edit
  command and undo sentences, the command menu's sprint filter, the triage
  snooze choice and `pm qa`'s lines no longer say "Sprint Sprint 3" for a
  sprint already named "Sprint 3" (`static/sprint-label.js`,
  `pmtool/sprint_label.py`).
- A long label on a card ends in "…" inside its pill instead of being cut
  mid-letter; the full name is still the chip's text and its tooltip
  (`css/150-labels.css`).
- Phones: the ServicePM mark and name head the Filters disclosure, a row
  that links home, so the product is named one tap away; the header row
  itself is unchanged (`css/290-servicepm-logo.css`).
- Touch screens: the header's home (logo) link is a 44 px target like the
  other header controls, without widening the one-row header
  (`css/290-servicepm-logo.css`).
- Phones and touch screens: a card's Move button and drag grip, and the
  bulk-edit check box, are 44 px targets (Move was 40 px, the grip 24 x 40,
  the check box 24 px on a phone-width window without touch).
- The sprint strip of a closed sprint counts the tasks it carried over
  ("4 done, 14 carried over" of 18, not "4/4 done"), as the burn-up does
  (`static/sprint-carried.js`).
- The Activity feed's change list says "Sprint 3 → Sprint 4" instead of
  "sprint Sprint 3 → Sprint 4" (`static/feed.js`).
