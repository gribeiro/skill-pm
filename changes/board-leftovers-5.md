section: Fixed
- Squads page: opened by its URL (address bar, reload, bookmark), its header now shows Inbox, Triage and Requests. The first poll rendered before the board was marked ready, and /squads gets no other render from quiet polls (`static/poll.js`).
- Sprint strip: a closed sprint's "carried over" count now includes a carried task that is a reopened duplicate, as the strip's own count and the burn-up do; only duplicates that are done stay out (`static/sprint.js`).
