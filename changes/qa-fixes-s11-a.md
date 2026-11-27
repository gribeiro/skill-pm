- The Inbox words a sprint change as the Activity feed does: "Sprint 1 →
  Sprint 2", not "sprint Sprint 1 → Sprint 2", in item summaries and their
  event lists (`inbox_feed.change_list()` now has feed.js's sprint case).
- The header's Inbox word now goes below 1440 px with a mouse, where the
  Triage and Requests words go, so the three agree at 1280-1439 px (all
  icons) as they do from 1440 px (all words) and on touch screens
  (`css/310-inbox.css`; docs/design/direction.md, Header).
