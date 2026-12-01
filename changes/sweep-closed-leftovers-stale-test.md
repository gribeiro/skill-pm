section: Fixed
- The closed-sprints browser test no longer expects Show closed in the
  Board's header at 1440 px, where the header hides it (while off) to make
  room for the view links and the Inbox, Triage and Requests words. It
  reads the header's own answer (`data-room`): Show closed shows where the
  header kept it and not where it took its "closed" step, at 1440 and
  2400 px, and the Squads page shows neither the Sprint picker nor Show
  closed. A new check ticks "Show closed sprints" in Settings > Board and
  sees Show closed shown, ticked, in the header at 1440 px.
