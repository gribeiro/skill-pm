# Spike: what the PM Board UI needs

Task `board-ui-spike`. An audit of the local board (`pm serve`, `pmtool/server.py`
plus `pmtool/static/`) at `main` 34fcf21, measured against what the PM and the
user need now that sprints, worker runs, stats, squads and the event log exist.
The last section is a prioritized task list the PM can add as written.

`squad-boards` is in flight and adds `/squads`, `/squad/<name>`, a squad filter,
`/api/squads` and `/api/tasks?squad=`. This doc does not propose any of those
again. Every proposed task that touches `server.py` or `static/*` starts after
`squad-boards` merges.

## How this was measured

- **Real data:** a copy of `~/.claude/pm/pm.db` (1 project, 31 tasks, 6 sprints,
  208 events, 10 runs), served from this worktree with
  `PM_DB=<copy> bin/pm serve --port 8791`. The real DB and the live board on
  :8765 were never touched.
- **Scale:** a second temp DB seeded through `pmtool.db`, `pmtool.runs` and
  `pmtool.squads`: 400 tasks over 6 sprints and 3 squads, random dependencies,
  about 1,500 events, runs with some rework. It was served on :8792.
- **Screenshots:** plain `chrome --headless --screenshot` was not usable for
  this. Chrome clamps the window to about 500 px wide, so the "390 px" shots
  were really 500 px crops. `--force-dark-mode` also does not change
  `prefers-color-scheme`, and on this Mac every shot came out dark.
  The screenshots below come from a small stdlib Chrome DevTools Protocol
  client instead. It drives headless Chrome with
  `Emulation.setDeviceMetricsOverride` (390x844 mobile, 1440x900 desktop) and
  `Emulation.setEmulatedMedia prefers-color-scheme`. Task
  `board-screenshot-script` below turns that client into a repo script.
- **Measurements:** made in the page through CDP `Runtime.evaluate`: DOM size,
  render time, scroll height, and contrast computed from the CSS tokens.

Screenshots are in `docs/board-ui-spike/`:

| | Light | Dark |
|---|---|---|
| Desktop 1440x900, real data | ![desktop light](board-ui-spike/desk-light.png) | ![desktop dark](board-ui-spike/desk-dark.png) |
| Phone 390x844, real data | ![phone light](board-ui-spike/phone-light.png) | ![phone dark](board-ui-spike/phone-dark.png) |
| Detail sheet | ![detail desktop light](board-ui-spike/detail-desk-light.png) | ![detail phone dark](board-ui-spike/detail-phone-dark.png) |
| 400 tasks, "All sprints", scrolled | ![400 tasks desktop](board-ui-spike/big-all-sprints-desk.png) | |
| 400 tasks, phone, active sprint | ![400 tasks phone](board-ui-spike/big-phone.png) | |

## What works today

These are worth keeping. A dependency-free page served from loopback with
Host/Origin checks and textContent-only rendering. Optimistic edits with
per-field rollback. Event-cursor polling that pauses while the tab is hidden.
Light and dark themes through tokens. Text contrast passes WCAG AA in both
themes (body and muted text 4.6–7.2:1). A modal detail sheet with native
`<dialog>`, which returns focus to the card when it closes. `prefers-reduced-motion`
is respected. The board defaults to the active sprint.

## Findings

### 1. Information hierarchy: what needs the user, what's running, sprint progress

- **F1. "Needs you" disagrees with the CLI.** The board's `needsYou()`
  (`app.js:102`) means `owner == "you"` and not done. `pm status`
  (`cli._needs_you`) and the squad rollup also count every `blocked` and
  `review` task. On the 400-task DB the board said **16** while 28 review and
  34 blocked tasks were open. The user can't trust the one number that is
  meant to pull them in. Blocked or review cards owned by the PM get no badge
  either (see the 400-task screenshot: only the `you` cards are purple).
- **F2. Nothing on the board says what is running.** Worker runs
  (`run_start`/`run_finish` events, `pmtool/runs.py`) are invisible on cards.
  "In progress" does not separate "a worker is on it right now (run 2, 3 min)"
  from "started yesterday, the session died". In the real DB `squad-integration`
  had an abandoned run and a restarted one. That only showed up as raw events
  at the bottom of the detail sheet (`note: null · run: 1 · seconds: 200`).
- **F3. Sprint progress is a single mono line.** The header shows
  `4 open · 11 done`. There is no progress bar, no count against the sprint
  total, no start date, and none of the `pm stats` numbers (avg cycle 5m 7s,
  success 67%, rework). A closed sprint's `retro` JSON is never shown.
  `/api/sprints` returns `retro` as a JSON string rather than an object, and
  sprints come back in `position` order. On the real DB that order is
  2, 3, 4, 5, **1**, 6, so a closed sprint sits between planned ones.
- **F4. There is no activity view.** The board polls `/api/events` every 2 s
  but only uses the events as a "something changed" signal. The PM's
  narrative (merged X, started run on Y, moved Z to review, pushed) is the most
  useful thing for someone glancing at the board. It is only reachable one task
  at a time, as raw key/value events.
- **F5. The page layout weights the wrong things.** Five equal columns give
  empty Review and Blocked lanes as much room as In progress. Done (11 cards)
  sets the page height. Done is sorted priority-first, so the most recent merge
  is not at the top.
- **F6. Card text is noisy.** Cards show
  - `notes` as a subtitle. The PM uses notes as a sprint label ("Sprint 5:
    squads") that is now stale: the task moved to Sprint 2.
  - the branch, which is almost always `pm/<slug>`.
  - `after a, b` even when those dependencies are already done:
    `after auto-push, squads-model` on a card whose dependencies were merged.
  - an `updated` time that is "just now" for everything after a bulk edit.

### 2. Data the API doesn't expose, or the UI doesn't use

| Data | Where it lives | API today | UI today |
|---|---|---|---|
| Runs per task (open run, run #, model, outcome, verdict, seconds) | `runs.list_runs`, `runs.summary` | only as raw events in `GET /api/tasks/<p>/<s>` (last 20) | raw event rows in the detail sheet |
| Stats (cycle time, rework, success, slowest) | `stats.stats(conn, project, sprint)` | none | none |
| Project-wide events feed | `events` table | `GET /api/events` | polling cursor only |
| Sprint retro, started/closed dates | `sprints.retro`, `started`, `closed` | yes, but `retro` is a string | dates and retro unused |
| Reverse dependencies ("blocks …") | `task_deps` | none (only `depends_on`) | none |
| Dependency status | other tasks | in `/api/tasks` | unused (stale "after …") |
| `squad` per task | `tasks.squad` | yes | unused (squad-boards adds the filter) |
| Project settings (auto_merge, auto_push, max_workers, worker_model) | `projects` | yes | unused. The free worker slots (max_workers minus open runs) are worth showing |
| Push paused | `db.push_paused` | none | none |

`stats.stats()` already returns the per-task `runs`, `rework` and `open_run`,
plus sprint totals. It takes 9 ms for the active sprint and 25 ms for all 400
tasks. One `GET /api/stats` endpoint is therefore enough to drive run badges,
sprint progress and a stats strip, with no new SQL.

### 3. Interactions

- **F7. Moving cards is drag-only on the board.** There is no keyboard or
  touch path apart from opening the sheet and changing the Status select. That
  fails WCAG 2.2 SC 2.5.7 (Dragging Movements) and is slow on a phone, where
  HTML5 drag-and-drop does not work at all.
- **F8. No search and no filters** beyond project, sprint and "Needs you". At
  400 tasks, finding a card means scrolling an 18,000 px page.
- **F9. No keyboard model.** Tab walks every card in DOM order: 64 stops in
  the active sprint and 400 with "All sprints", with no skip link. There are no
  shortcuts (`/` to search, `j`/`k`, `?` for help).
- **F10. Limited editing.** Status, priority, owner and notes can be edited.
  Sprint can't, though moving a task between sprints is a common steering
  action (the PM did it twice in the real DB's history). The board can't edit
  title or detail either. That's acceptable, since the PM owns those.
- **F11. Dependencies in the detail sheet are plain text.** You can't open a
  dependency, see its status, or see what this task blocks. The `Fields` list
  repeats Status and Owner from the selects right above it. Task events stop
  at 20 with no "older" link.

### 4. Visual design and readability

- The design is calm and legible at desktop width, but every card has the same
  weight. Priority is a small outlined chip, and the only strong accent is the
  purple "Needs you" stripe.
- Cards barely stand out from lanes. The card/lane edge is **1.21:1** in light
  and **1.12:1** in dark, and the card border is 1.45:1 and 1.37:1. Dark mode
  reads as one flat surface (see the desktop dark screenshot). Non-text
  contrast for these boundaries should be at least 3:1, or cards need a
  stronger shadow or fill difference.
- The meta line is 11 px monospace and carries owner, branch, dependencies,
  sprint and age. That is the densest and smallest text on the page.
- Lane headers scroll away. In the 400-task screenshot you can't tell which
  column is which.
- The header wraps into three rows on a phone and takes about 160 px of the
  844 px viewport. A phone shows one lane at a time at 82 vw. Backlog comes
  first, which is the lane the user cares about least. Nothing shows the other
  lanes' names or counts until you swipe.
- There is no theme switch. The page always follows the OS setting.

### 5. Performance with hundreds of tasks

Measured on the 400-task DB in headless Chrome on an M-series Mac:

| Metric | Active sprint (64 tasks) | All sprints (400) |
|---|---|---|
| Full `render()` (DOM build) | under 1 ms | 2 ms |
| Render plus forced layout | — | 8–11 ms |
| DOM elements | — | 3,899 |
| Page height | 2,777 px | **17,854 px** |
| `GET /api/tasks` payload / time | — | 222 KB / 19 ms server, 10 ms client |
| `stats.stats()` | 9 ms | 25 ms |

Rendering is not the bottleneck. The problems are:

- **P1.** Page height and scanning: the Done lane alone has 146 cards.
- **P2.** Each poll that sees any event refetches all tasks (222 KB) and the
  sprints, then rebuilds every card. While the PM is working, events arrive
  every few seconds. That costs about 100 KB/s of local traffic and wipes text
  selection and hover state on every rebuild. Focus and scroll position are
  restored correctly.
- **P3.** An open detail sheet refetches its task's events on every refresh,
  even when the event batch was about other tasks.
- **P4.** Every card is re-rendered every 60 s to update the "5m ago" labels.

At 1,000+ tasks the full refetch and rebuild would start to matter. At 400 it
is fine, so incremental refresh is P2.

### 6. Accessibility

- **A1.** Each card is `role="button"` wrapping an `<h3>`. A button's children
  are presentational, so screen-reader heading navigation loses every card
  title. The `aria-label` also hides the notes and the meta. Better: a plain
  `<article>` with the title as a real `<button>` inside the heading.
- **A2.** Drag-only moves (F7), and no skip link or landmark shortcuts (F9).
- **A3.** `#summary` is `aria-live="polite"` and rewritten on every render,
  including the 60 s tick. The text only changes when counts change, so
  screen readers stay quiet, but the region announces every count change
  during busy PM activity. Throttle it, or announce only the needs-you count.
- **A4.** Non-text contrast for card boundaries (see section 4). The live dot
  is 3.89:1, which is fine for a non-text indicator, and it has a text label.
- **A5.** Touch targets: the `Dismiss` link button and the 20 px close glyph
  are under 44 px. The 11 px meta text is below a comfortable reading size.
- **A6.** These are fine: native `<dialog>` with focus return, `aria-pressed`
  on the toggle, lane `aria-label` with counts, visible `:focus-visible`
  outline (6.1:1 and 6.9:1), and reduced-motion support.

### 7. Data hygiene the PM should fix on its side (not board tasks)

The PM writes `notes` like "Sprint 5: squads" when it plans, and never updates
them when it moves tasks. The board shows notes on every card, so the board
looks wrong. The skill should keep notes for review outcomes and blockers, and
let the board show the sprint as data. That belongs in the `/pm` skill text,
not the board. It is listed here so the PM can decide whether to file it.

## Proposed tasks

Conventions:

- "after `squad-boards`" means start once that branch has merged, because it
  edits `server.py` and every static file.
- `static/` means `pmtool/static/`.
- After `board-split-app-js`, the board code is split into
  `core.js`, `board.js`, `detail.js` and the squad-boards view code. The file
  lists below use those names.
- Each task is sized for one worker in one sitting.
- Every done definition also includes "`scripts/check.sh` passes".

### Order and parallelism

```
squad-boards (in flight)
 ├─ board-split-app-js ─┬─ board-needs-you ─ board-run-badges ─┬─ board-lanes-scale ─ board-filter-search ─┬─ board-move-without-drag ─ board-a11y-pass ─ board-theme-toggle
 │                      │                                      │                                          └─ board-phone-layout ──────┘
 │                      │                                      ├─ board-sprint-header
 │                      │                                      └─ board-activity-feed ─ board-detail-upgrades ─ board-edit-sprint
 │                      └─ (board-incremental-refresh after board-filter-search)
 └─ board-api-stats (parallel with board-split-app-js; feeds board-run-badges)
board-screenshot-script (no dependencies; can start now, touches only scripts/)
```

Pairs that touch the same file run in sequence because of the dependencies
above. The one deliberate parallel pair is `board-api-stats` (`server.py`) and
`board-split-app-js` (`static/*`). Both add test methods to
`tests/test_server.py`, which is an easy merge.

---

#### 1. `board-split-app-js` (P0, enabler)
**Title:** Split the board script into modules so board tasks can run in parallel.
**Build:** Split `static/app.js` with no behavior change:
- `core.js`: state, `api()`, polling, helpers, and the needs-you predicate.
- `board.js`: lanes, cards, drag and drop.
- `detail.js`: the detail sheet.
- squad-boards' view code in its own file.
- `app.js`: a short bootstrap that wires the modules.

Use classic `<script>` tags in dependency order, or `type="module"`. Both pass
the current CSP (`default-src 'self'`). Do not add a build step. Update the
static-file tests.
**Files:** `pmtool/static/app.js`, new `pmtool/static/{core,board,detail}.js`
(plus the squad view file), `pmtool/static/index.html`, `tests/test_server.py`.
**Depends on:** `squad-boards`.
**Done when:**
- Every module is served with 200 and a JavaScript content type, with a test
  for each.
- `index.html` references all modules.
- No file is over 400 lines.
- A manual pass on a temp DB shows all of this still working: board, sprint
  switch, needs-you toggle, drag move, detail edit with rollback on error,
  `/squads`, `/squad/<name>`.

#### 2. `board-api-stats` (P0)
**Title:** Expose stats and runs in the board API.
**Build:**
- `GET /api/stats?project=&sprint=` returns `stats.stats(conn, project, sel)`.
  An empty `sprint` means the active sprint. `all` maps to `"*"`, like
  `cli._sprint_selector`. A missing or unknown project returns 404.
- `GET /api/tasks/<p>/<s>` adds `runs` (`runs.list_runs`) and
  `run_summary` (`runs.summary`).
- `GET /api/sprints` returns `retro` parsed into an object (falling back to
  `{}`) and orders sprints active, then planned by position, then closed by
  `closed` descending.
- Document the new routes in the module docstring.
**Files:** `pmtool/server.py`, `tests/test_server.py`.
**Depends on:** `squad-boards` (same file).
**Done when:**
- There are tests for: stats with the default, named and `all` sprint; an
  unknown project returning 404; task detail including runs with an open run
  and a finished run; `retro` being an object; sprint ordering.
- `/api/stats?project=X&sprint=all` on a 400-task seeded DB answers in under
  100 ms (state the number in the PR).

#### 3. `board-needs-you` (P0)
**Title:** Make "Needs you" match `pm status`, and put those tasks on top.
**Build:**
- Change `needsYou()` to the `cli._needs_you` rule: not done, and blocked, or
  in review, or owner `you`.
- Badges carry the reason: "Blocked", "Review" or "Assigned to you".
- Add a "Needs you" strip above the lanes (hidden when empty). It lists those
  tasks ranked like the CLI (blocked, then review, then the rest, then by
  priority). Each row shows priority, title, reason and age, and is a button
  that opens the detail sheet.
- The header toggle keeps filtering the lanes.
- The strip respects the sprint filter and squad-boards' squad filter.
**Files:** `static/core.js`, `static/board.js`, `static/index.html`,
`static/app.css`.
**Depends on:** `board-split-app-js`.
**Done when:**
- On a temp DB, the header count equals `pm status --json`'s `needs_you`
  length for the project with the "All sprints" filter.
- A blocked task owned by `pm` shows the "Blocked" badge and appears first in
  the strip.
- With no needs-you tasks, the strip is not rendered.
- Light and dark screenshots are attached to the PR.

#### 4. `board-run-badges` (P0)
**Title:** Show worker runs on cards and in the detail sheet.
**Build:**
- `core.js` fetches `/api/stats` for the current project and sprint scope
  after a refresh whose events include `run_start`, `run_finish`, `status` or
  `sprint_*`, and at least every 30 s while visible. It keeps a map from slug
  to run stats.
- A card with an open run shows a "running · run N · 12m" chip (time since
  that run's start, from the task detail's runs or the `run_start` event).
- Cards with rework show "rework N".
- A card whose last finished run was `failed` gets a red "last run failed"
  chip.
- The detail sheet gets a "Runs" section: a table of #, model, started,
  duration, outcome and verdict (with the note). Raw `run_start`/`run_finish`
  rows are removed from "Recent events".
**Files:** `static/core.js`, `static/board.js`, `static/detail.js`,
`static/app.css`.
**Depends on:** `board-api-stats`, `board-needs-you` (same `board.js` and
`core.js`).
**Done when:**
- On a copy of the real DB, `squad-integration` shows a running chip for
  run 2, and its sheet lists run 1 as abandoned after 3m 20s.
- On a temp DB, `pm run finish -p P --outcome failed <slug>` turns the chip
  into "last run failed" within 2 poll cycles, with no reload.

#### 5. `board-sprint-header` (P1)
**Title:** Sprint progress and stats strip.
**Build:**
- Replace the mono summary with a sprint strip:
  - name and status, with the started date (or "closed <date>");
  - a stacked progress bar, done/total, with segments for in progress, review
    and blocked, and text labels ("11/15 done");
  - avg cycle, success rate and rework rate from `/api/stats` totals;
  - for a closed sprint, the retro (carried-to sprint, blocked count, cycle).
- With "All sprints" selected, show project totals.
- Keep one `aria-live` region holding only the done/total text.
**Files:** `static/board.js` (or a new `static/sprint.js`),
`static/index.html`, `static/app.css`.
**Depends on:** `board-run-badges` (reuses its stats fetch in `core.js`).
**Done when:**
- On a copy of the real DB, Sprint 2 shows `11/15 done`, avg cycle `5m 7s` and
  success `67%`, matching `pm stats`.
- Sprint 1 shows its retro.
- The bar segments carry text labels, not color alone.
- Screenshots are attached at 1440 px and 390 px.

#### 6. `board-lanes-scale` (P1)
**Title:** Make the lanes usable at hundreds of tasks.
**Build:**
- Sticky lane headers.
- The Done lane sorts by `updated` descending and shows the latest 10, with a
  "Show N more" button. The expansion state is per session.
- On desktop (≥1100 px), empty lanes shrink to a narrow column with their
  count.
- Card meta:
  - "waits on X" lists only unfinished dependencies, and is red when one of
    them is blocked;
  - hide the branch when it equals `pm/<slug>`;
  - show the squad as a chip (only if squad-boards didn't already add one).
- Notes clamp to 2 lines.
- Meta text is at least 12 px.
**Files:** `static/board.js`, `static/app.css`.
**Depends on:** `board-run-badges` (same files).
**Done when:**
- On the 400-task seeded DB with "All sprints", page height is under 7,000 px
  (today it is 17,854 px).
- The lane names stay visible while scrolled.
- A card whose dependencies are all done shows no "waits on".
- Before and after screenshots are attached.

#### 7. `board-filter-search` (P1)
**Title:** Search and quick filters.
**Build:**
- A search box that matches title, slug, notes and detail, case-insensitive,
  with a 150 ms debounce.
- Toggle chips for priority (P0/P1/P2) and owner (pm/worker/you).
- `/` focuses search and `Esc` clears it.
- Filters live in the URL query (`?q=&pri=&owner=`) next to squad-boards'
  path routes, so a filtered view can be bookmarked and survives a reload.
- The summary shows "showing X of Y" while a filter is active.
- Filters apply to the lanes and the needs-you strip.
**Files:** `static/core.js`, `static/board.js`, `static/index.html`,
`static/app.css`.
**Depends on:** `board-lanes-scale`.
**Done when:**
- On the 400-task DB, typing a slug fragment narrows the lanes within 200 ms.
- Reloading `/?q=parser&pri=P0` restores the same view.
- Filters compose with the sprint and squad filters.
- `/` does not steal focus from a textarea.

#### 8. `board-move-without-drag` (P1, accessibility)
**Title:** Move cards with the keyboard and on touch.
**Build:**
- Each card gets a small "Move" button opening a menu of the other lanes.
- Keyboard:
  - arrow keys move focus between cards in a lane, and between lanes at the
    same index;
  - `Shift+←/→` moves the focused card to the adjacent lane;
  - `Enter` opens it;
  - `?` opens a shortcuts dialog.
- An `aria-live` message confirms each move ("Moved X to Review").
- Drag and drop stays.
**Files:** `static/board.js`, new `static/keys.js`, `static/index.html`,
`static/app.css`.
**Depends on:** `board-filter-search` (shares `board.js` and the global key
handler).
**Done when:**
- Every status change possible by drag can be made with only the keyboard, and
  with a tap on a 390 px touch viewport (with CDP touch emulation).
- Moves go through the existing optimistic `edit()` and roll back on error.
- The `?` dialog lists every shortcut.

#### 9. `board-phone-layout` (P1)
**Title:** A phone layout with a lane switcher.
**Build:** At ≤640 px:
- a sticky segmented lane bar showing every lane name and count; tapping one
  scrolls or snaps to that lane;
- the initial lane is In progress (or the first non-empty one from In progress
  through Done);
- project, sprint and search fold into a "Filters" disclosure, so the header
  is one row plus the lane bar;
- the needs-you strip stays above it.
**Files:** `static/board.js`, `static/index.html`, `static/app.css`.
**Depends on:** `board-filter-search` (header markup). It can run in parallel
with `board-move-without-drag` only if that task doesn't touch the header;
otherwise run them in sequence.
**Done when:**
- At 390x844, the header plus the lane bar is at most 110 px tall.
- All five lane names and counts are visible without horizontal scrolling.
- The page has no horizontal overflow (`scrollWidth == innerWidth`).
- Light and dark screenshots are attached.

#### 10. `board-activity-feed` (P1)
**Title:** Activity feed of PM and worker events.
**Build:**
- An "Activity" panel: a right rail at ≥1280 px, and a drawer from a header
  button below that.
- It shows the last 50 project events as sentences with the task title:
  - "Worker started run 2 on *Merge squads…* (opus)";
  - "Merged *Push base…* into main (fe0a4bb)";
  - "Moved *X* backlog → in progress";
  - "Pushed main".
- Unknown event kinds fall back to "kind: key: value".
- Rows link to the task's sheet.
- New events come from the existing `/api/events?since=` poll, with no extra
  request.
- Move `describeEvent` into `core.js`, extended with these sentences, so the
  sheet reuses it.
**Files:** new `static/feed.js`, `static/core.js`, `static/detail.js`,
`static/index.html`, `static/app.css`.
**Depends on:** `board-run-badges` (same `core.js` and `detail.js`).
**Done when:**
- On a copy of the real DB, every event kind present (update, status,
  task_add, merge, run_start, run_finish, board_import, sprint_add, review,
  project, sprint_start, sprint_close, push) renders as a sentence with no
  `null` and no raw JSON.
- An edit made with the CLI on a temp DB appears in the feed within one poll.

#### 11. `board-detail-upgrades` (P1)
**Title:** A detail sheet with dependency links and full history.
**Build:**
- "Depends on" and a new "Blocks" (reverse dependencies, computed client-side
  from the loaded tasks) render as buttons with a status chip. Each opens that
  task's sheet.
- Drop the duplicate Status and Owner rows from Fields, and add Squad.
- Events use the shared sentence describer.
- A "Show older" link fetches more task events. The server accepts
  `?events=<n>` (default 20, maximum 200) on `GET /api/tasks/<p>/<s>`.
**Files:** `static/detail.js`, `static/app.css`, `pmtool/server.py`,
`tests/test_server.py`.
**Depends on:** `board-activity-feed` (describer), `board-api-stats`
(`server.py`).
**Done when:**
- Clicking a dependency opens its sheet, and Esc returns focus to the
  original card.
- "Blocks" lists the correct reverse dependencies on the 400-task DB (spot
  check 3).
- There are tests for the `events` parameter: default, 200, over the maximum
  is clamped, and a non-integer returns 400.

#### 12. `board-edit-sprint` (P2)
**Title:** Move a task between sprints from the board.
**Build:**
- Add `sprint` to the server's `EDITABLE_FIELDS`. An empty string means no
  sprint. Validate through `db.update_task`, so unknown sprints return 400.
- The sheet gets a Sprint select (each sprint plus "No sprint").
- The edit logs `board_edit` like the other fields.
**Files:** `pmtool/server.py`, `tests/test_server.py`, `static/detail.js`.
**Depends on:** `board-detail-upgrades` (same files).
**Done when:**
- There are tests for setting, clearing and an unknown sprint (400).
- Changing the sprint in the sheet moves the card out of the current sprint
  view, optimistically, with rollback on error.

#### 13. `board-a11y-pass` (P1)
**Title:** Accessibility fixes for cards, contrast and landmarks.
**Build:**
- Cards become `<article>` elements with the title as a `<button>` inside the
  `<h3>`. Drop `role="button"` and the overriding `aria-label`.
- Add a skip link to the In progress lane.
- Lanes become `role="region"` with their labels.
- Card/lane boundary and card border reach at least 3:1 against their
  backgrounds in both themes (adjust tokens or add a stronger border).
- The Dismiss and close controls are at least 44x44 px.
- Throttle the summary live region to count changes, at most one
  announcement every 10 s.
**Files:** `static/board.js`, `static/detail.js`, `static/index.html`,
`static/app.css`.
**Depends on:** `board-move-without-drag`, `board-phone-layout` (same files).
**Done when:**
- The PR lists the computed contrast ratios for the changed tokens in light
  and dark, each at least 3:1 for boundaries.
- The VoiceOver rotor (or the Chrome accessibility tree via CDP
  `Accessibility.getFullAXTree`) lists each card title as a heading.
- Pressing Tab once from page load reaches the skip link, and activating it
  focuses the first In progress card.

#### 14. `board-incremental-refresh` (P2, performance)
**Title:** Refresh only what changed.
**Build:**
- When a poll's events all carry a `task_id` and there are at most 20 of
  them, fetch only those tasks (`GET /api/tasks/<p>/<s>`) instead of
  `/api/tasks`. Treat a 404 as a deletion.
- Refetch everything on project, sprint, project or sprint events, on cursor
  reset, and every 60 s as a safety net.
- Reconcile cards by id: reuse a DOM node when the task's `updated` and pending
  state are unchanged.
- Refetch the open sheet's events only when an event targets that task.
- Replace the 60 s full re-render with an update of `time` labels only.
**Files:** `static/core.js`, `static/board.js`, `static/detail.js`.
**Depends on:** `board-filter-search` (`board.js` and `core.js`). Schedule it
after `board-a11y-pass` if both are queued, because the card markup changes
there.
**Done when:**
- On the 400-task DB, one `pm task update` from the CLI produces exactly one
  `/api/tasks/<p>/<s>` request and no `/api/tasks?project=` request, checked
  in the server log.
- Untouched card nodes are the same objects after the refresh (DOM identity
  check in the PR).
- Text selected in an untouched card survives a refresh.

#### 15. `board-theme-toggle` (P2)
**Title:** Light/dark/system theme switch.
**Build:**
- A three-way control in the header.
- It sets `data-theme` on `<html>`, and the stored choice lives in
  `localStorage` (in try/catch).
- In CSS, the dark tokens apply under
  `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) … }`
  and under `:root[data-theme="dark"]`.
- `color-scheme` follows the theme.
**Files:** `static/app.css`, `static/index.html`, `static/core.js`.
**Depends on:** `board-a11y-pass` (token changes in `app.css`).
**Done when:**
- Each of the three settings renders correctly whatever the OS scheme.
  Check with CDP `setEmulatedMedia` in both schemes, 6 screenshots.
- The choice survives a reload.
- With storage blocked, the board still works.

#### 16. `board-screenshot-script` (P1, tooling)
**Title:** A script to screenshot the board at phone and desktop widths in
both themes.
**Build:** `scripts/board_shots.py`, stdlib only:
- It seeds a temp DB through `pmtool.db`, `pmtool.runs` and `pmtool.squads`
  (`--tasks N`, default 40), or copies a DB given with `--db`. It never opens
  `~/.claude/pm/pm.db` directly.
- It starts `BoardServer` on port 0 in a thread.
- It launches headless Chrome with `--remote-debugging-port`, and drives it
  through a minimal CDP websocket client. Use `Emulation.setDeviceMetricsOverride`
  and `setEmulatedMedia`, because `--window-size` can't go below about 500 px
  and `--force-dark-mode` doesn't set `prefers-color-scheme`.
- It writes `desk-light.png`, `desk-dark.png`, `phone-light.png` and
  `phone-dark.png` (plus `--path /squads` and similar) to `--out`.
- When Chrome is missing it exits with code 2 and a clear message.
- It is not part of `check.sh`.
**Files:** `scripts/board_shots.py` (new), and the `README.md` development
section (one paragraph).
**Depends on:** none. It can start now: no overlap with running tasks.
**Done when:**
- `python3 scripts/board_shots.py --out <tmp>` writes 4 PNGs of the right
  sizes (390 px and 1440 px wide).
- The dark PNGs show dark tokens and the light ones show light tokens, both on
  a macOS host in dark mode.
- The script leaves no Chrome or server process behind (check with `pgrep`).
- `--db ~/.claude/pm/pm.db` works on a copy.

### Top of the queue

1. `board-split-app-js`: unblocks parallel board work after `squad-boards`.
2. `board-api-stats`: runs and stats in the API (parallel with 1).
3. `board-needs-you`: the board's needs-you matches the CLI, shown as a strip
   on top.
4. `board-run-badges`: you can see what's running, failed or reworked.
5. `board-lanes-scale`: sticky headers, a capped Done lane, and clean card
   meta at hundreds of tasks.

`board-screenshot-script` can start at any time, and it makes every later task's
"screenshots attached" check cheap.
