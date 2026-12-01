# Board design, pass 2

Sprint 18, task `design-pass-plan`. The user turned on the frontend-design
plugin and asked for "a pass with it to improve the design". This is the
design lead's document: the audit, the plan, the plan reviewed against the
brief, what this task built (the shared foundations), and the follow-up
tasks, one per surface group. [direction.md](direction.md) stays the rule
book; the rules this pass changed are marked "(pass 2)" there.

Contents: [Brief](#1-brief) · [Audit](#2-audit) · [Plan](#3-plan) ·
[Review against the brief](#4-the-plan-reviewed-against-the-brief) ·
[Built here](#5-built-in-this-task-the-foundations) ·
[Follow-ups](#6-follow-up-tasks) · [For the user](#7-for-the-user-to-decide)

## 1. Brief

- **Subject.** ServicePM's board: one developer steering AI agents that
  plan and build software in sprints. Work moves through a pipeline
  (backlog, in progress, review, blocked, done), agents run it, standups
  report it, and the human steps in by exception ("needs you").
- **Audience.** That developer, with the board open all day beside a
  terminal, glancing at it between other work.
- **Job.** Show at a glance what is moving and what needs them; let them
  steer (move, ask, approve) without leaving the page.
- **What is theirs and stays.** The S logo, the sage neutrals and forest
  green of the default theme, the violet of "needs you", the 22 themes on
  shared tokens, the density. Nobody asked for a new identity.
- **The most characteristic thing.** Not the card grid (every kanban has
  one) but the **pipeline**: five stages in a fixed order, colour-coded,
  with work flowing left to right, and the one place it stops for the
  human (needs you). The board already draws the pipeline twice without
  connecting the two drawings: the sprint bar (segments in the status
  colours) and the lanes. Pass 2 makes them one object, and spends the
  boldness there.

## 2. Audit

Every surface at 1440 x 900 and 390 x 844, light and dark, default theme,
on the seeded demo board (`scripts/surface_shots.py OUT`). Shot names are
`<surface>-<1440|390>-<light|dark>.png`; the "before" set was taken on
`main` at 573d087, the "after" set on this branch (paths in the task
report; rerun the script to regenerate). Judged against the plugin's
principles: typography carries the personality; structure encodes
information; one bold element, everything else quiet; copy names things
as the user sees them; and the listed tells of generated design.

### 2.1 Across every surface

| # | Finding | Shot | Selector | Verdict |
|---|---|---|---|---|
| A1 | Tracked uppercase labels everywhere: lane names (BACKLOG ...), NEEDS YOU, ACTIVITY, the sheet's LABELS / MODEL / DETAIL / NOTES / DEPENDS ON / BLOCKS, Insights panel titles, VISION / FUTURE SPRINTS, WAITING ON YOU (12), DIAGNOSIS / ATTEMPTS, YOUR REQUESTS, command-menu GO TO / SPRINT, shortcuts ANYWHERE / ON A CARD, menu heads. 26 rules. | `board-1440-light`, `sheet-1440-light`, `insights-1440-light`, `roadmap-1440-light`, `kb-entry-1440-light`, `cmdk-1440-light`, `shortcuts-1440-dark` | `.lane h2`, `.needs-strip-title`, `.activity-head h2`, `.sheet h3`, `.ins-title`, `.rm-sec-title`, `.inbox-sec h3`, `.kb-entry h4`, `.ask-recent h3`, `.cmdk-head`, `.shortcuts h3`, `:where(.menu-head, .move-head)` and 14 more | **Replace** (done here). The commonest tell, used so often it is noise, and a real defect: Chrome exposes CSS-upper-cased text as the accessible name, so screen readers spell "NEEDS YOU"; QA has filed it twice (`qa-bug-no-milestone-group-name-uppercase`, `qa-bug-kb-headings-uppercase-names`). Sentence case, semibold, one step larger. |
| A2 | Monospace for small data: ages ("just now"), owners ("worker"), counts, "6/20 done", priority badges, stats, feed ages, chart axes. | `lanes-1440-light` (card meta), `board-1440-light` (sprint count, needs ages) | `.meta`, `.needs-row-meta`, `.sprint-count`, `.sprint-legend b`, `.feed-age`, `:where(.count)`, `:where(.pri)`, `.ins-kpi-value`, `.burnup-x` ... (25 rules) | **Replace** (done here). Mono for small labels is tell 5; here it also put a typewriter face on "just now". Figures move to `--font-figures` (the body face, tabular numbers); mono stays for what you type or paste (slugs, branches, commands, keys, model ids). |
| A3 | One radius and one soft shadow on every box: board cards, the sprint strip, the needs strip, squad cards, Insights KPI tiles and panels, Triage panes, Inbox list, Roadmap vision, Settings sections, kb attempts. | `insights-1440-light`, `squads-1440-light`, `triage-1440-light`, `inbox-1440-light` | `.sprint-strip`, `.needs-strip`, `.squad-card`, `.ins-kpi`, `.ins-panel`, `.triage-pane`, `.triage-list`, `.inbox-list`, `.rm-vision`, `.settings-section` | **Replace** (done here). The SaaS-card kit (tell 4). Elevation now means something: things you can pick up (board cards, roadmap goals) cast `--shadow-1`; panels lie flat on the page (`--shadow-panel: none`), told apart by the card surface and a `--line` edge. Radii were already two levels (6 px items, 8 px panels): kept. |
| A4 | Meta strings joined with middle dots: "2 squads · 20 open · 40 done · 12 need you · 2 escalations" (wraps with a leading dot), "demo · 2 sprints planned · 1 waiting for the PM · 2 proposed", "Sprint Board polish · 20 tasks", "running · run 1 · <1m", "#1 · just now", "Added by ... · updated ...", "choose · Enter run · Esc close". 28 JS files. | `squads-1440-light` (header), `roadmap-1440-light`, `lanes-1440-light` (run chip), `requests-1440-light`, `kb-entry-1440-light`, `cmdk-1440-light` | strings in `roadmap.js`, `roadmap-rows.js`, `runs.js`, `requests.js`, `ask-view.js`, `insights.js`, `inbox-view.js`, `milestones.js`, `archive.js`, `peek-view.js`, `settings-models.js`, `kb-entry.js` | **Replace in follow-ups** (text pinned by tests). The pattern exists now: `.meta-line` (002-chips.css), one element per fact, a `--space-3` gap. Document titles ("Inbox · ServicePM") keep the dot: that is the browser tab convention, not page chrome. |
| A5 | Arrows appended to links: "Open board →" on squad cards; "← All entries" on a kb entry. | `squads-1440-light`, `kb-entry-1440-light` | `a.open-board`, `.kb-back` | "Open board" **replaced** here (no test pinned it). "← All entries" is a back link where the arrow is the direction: keep, but see the copy sheet. Arrows inside feed lines ("backlog → blocked") are transitions, not decoration: keep. |
| A6 | Labels above content that add nothing: "VISION" above the one vision sentence, "FUTURE SPRINTS" above "Planned", "WAITING ON YOU (12)" under a page subtitle that says "12 waiting on you", "Sprint stats" as a label inside a sprint strip. | `roadmap-1440-light`, `inbox-1440-light`, `board-1440-light` | `.rm-sec-title`, `.inbox-sec h3`, `.sprint-stats h3` | **Replace in follow-ups** (structure and tests). |
| A7 | Page heads: a 48 px gap between the header and every page title, the title at 20 px with a dotted subtitle, then a full-width panel. Six pages, six slightly different heads (Settings has a sub-line, Knowledge a paragraph, Triage a two-line paragraph, Roadmap a dotted line and a button). | `inbox-1440-light`, `triage-1440-light`, `kb-1440-light`, `insights-1440-light`, `settings-board-1440-light`, `roadmap-1440-light` | `.inbox-head`, `.triage-head`, `.plugin-page-title` + `.kb-intro`, `.ins-head`, `.settings-head`, `.rm-head` | **Replace in follow-ups**: one page-head pattern (title, one plain sentence, actions right), `--space-6` above. |
| A8 | Status shown twice on a card: a "Review" badge on every card in the Review lane, "Blocked" in the Blocked lane. | `lanes-1440-light` | `.card .badge` in `.lane.review`, `.lane.blocked` | **Replace in follow-ups**: the lane already says it; keep the badge where the lane does not (list layout, swimlanes, Simple view off-lane, peek, Needs you). |
| A9 | Every card carries a "Move" text button. | `lanes-1440-light`, `simple-1440-light` | `.lane .card .move` | **Keep** for now: it is the keyboard and touch path to moving a card, and quiet at rest already. Revisit only with the user (see section 7). |

### 2.2 By surface

| Surface | Findings (shot; selector) | Verdict |
|---|---|---|
| **Board, 1440** | The lanes, the board's reason to exist, start at y = 780 of 900: the sprint strip (190 px), the burn-up (200 px, mostly empty on day one) and the needs strip (250 px) come first (`board-1440-light`; `.sprint-strip`, `.burnup`, `.needs-strip`). The sprint bar is a thin 8 px pill whose segment order (done, review, in progress, blocked, then backlog) is the reverse of the lanes', so it cannot be read as a map of them (`#sprint-bar`). Lane counts are pills on pills (`.lane h2 > b + span`). | Band in the lanes' order and lane edges: **done here**. Burn-up folded by default and the needs strip capped at 3 rows: **follow-up** `board-pipeline`. |
| **Board, 390** | The current lane tab is a solid mint block, the brightest thing on the dark page (`board-390-dark`; `.lane-tab[aria-current]`), which direction.md had already flagged. The tab says "Doing", the lane under it says "In progress" (`.lane-tab-name` vs `.lane h2 b`). | Tab: **done here** (lane surface plus its pipeline edge). Naming: **follow-up** copy. |
| **Simple view** | Clean; the best-looking surface today (`simple-1440-light`). The header gains Roadmap and Knowledge links only here. | Keep; inherits the foundations. |
| **Task sheet** | Six uppercase section heads in a 460 px column (`sheet-1440-light`; `.sheet h3`); the model block's three lines of help text outweigh its two controls; the slug line is mono (right: it is pasted). | Heads **done here**. Model help collapsed to one line: **follow-up** `sheet-and-dialogs`. |
| **Squads** | Header summary is a five-part dotted line that wraps with a leading dot (`squads-1440-light`; `.summary`, header, left to the header task). Squad cards are three identical boxes; "Open board →". Escalation label "Escalations · waiting on the supervisor PM". | Arrow **done here**; flat cards **done here**; summary is a header proposal (section 3.8); escalation copy **follow-up**. |
| **Roadmap** (merged today) | A real sequence, so its numbered nodes are right (`roadmap-1440-light`; `.rm-node`). VISION and FUTURE SPRINTS labels; a dotted subtitle; "Open sprint Board polish" links repeat the card's title; proposed goals have dashed outlines (right: not yet real). | Labels **done here**; copy and the label above the vision: **follow-up** `roadmap-and-requests`. |
| **Request wait lines** (merged today) | "#1 · just now" then "Waiting for the PM for less than a minute" under it (`requests-1440-light`, `ask-1440-dark`; `.req-meta`, `.req-wait`). Right content, dotted meta. The alert line ("No PM session is running") uses a warn left rule: good, one signal. | Meta-line adoption **follow-up** `roadmap-and-requests`. |
| **Insights** | Four KPI tiles, big number over small label: the generated-dashboard default (`insights-1440-light`; `.ins-kpi`). Panel titles uppercase; each chart has a one-sentence finding above it, which is the best writing on the board. | Flat panels and labels **done here**. Tiles become one sentence row ("34 tasks done, median cycle 14 h 30 m, ...") or merge into the panels' findings: **follow-up** `insights-pages`. |
| **Triage** | Good structure (list and pane, keys on the buttons). "A worker · just now" meta; "Detail." placeholder body. | Inherits; meta-line **follow-up**. |
| **Inbox** | Every row repeats a green dot and the word "New" (`inbox-1440-light`; `.inbox-row`), so neither marks anything; "WAITING ON YOU (12)" repeats the subtitle. | **Follow-up** `inbox-triage-kb`: one unread mark, no repeated label. |
| **Knowledge** | List rows are titles in accent green, all of them: a page of links (`kb-1440-light`; `.kb-row a`). The entry page's "Problem" chip plus a mono slug plus tag chips on one line. | Labels **done here**; list title colour **follow-up**. |
| **Settings and the theme gallery** | Settings sections inherit the panel rule. The gallery is the one place 22 themes show at once and it works; its descriptions are clamped mid-word at 1440 (`gallery-1440-light`; `.tg-desc`). | Keep; clamp **follow-up** `settings-and-gallery`. |
| **Ask the PM, command menu, shortcuts** | Consistent dialogs. The shortcuts dialog is a 700 px wall of two-column rows (`shortcuts-1440-dark`); the command menu footer is dotted ("choose · Enter run · Esc close", `cmdk-1440-light`). | Group heads **done here**; footer and shortcut grouping **follow-up** `sheet-and-dialogs`. |
| **Empty and error states** | An empty project shows five 52 px rotated lane stubs and a lone "Project created" (`empty-1440-light`; `.lane.is-empty`): no invitation. The error notice is a full-width red band, the right weight (`error-1440-light`). | Empty board **follow-up** `board-pipeline` (copy in section 3.7). |

## 3. Plan

### 3.1 Principles (what makes this board itself)

1. **The pipeline is the picture.** Status colours are spent on the
   pipeline (the sprint band, the lane edges, the phone lane tabs) and on
   status badges where the lane does not already say it. Nowhere else.
2. **The human's exception is violet, and only that is violet.** Needs you
   keeps its left rule, its strip and its count; nothing decorative
   borrows the colour.
3. **Elevation is a promise.** If it has a shadow you can pick it up
   (board cards, roadmap goals). Panels lie flat.
4. **Words in sentence case, figures in the body face.** No tracked
   capitals, no typewriter for "just now". Mono means "you could paste
   this".
5. **Facts side by side, not dotted.** A meta line is facts with a gap.
6. **Quiet everywhere else.** Same density, same neutrals, same type
   family; the pass removes more than it adds.

### 3.2 Colour (default theme: unchanged values, sharpened roles)

| Name | Light / dark | Role in pass 2 |
|---|---|---|
| Sage page | `#f3f4f1` / `#151a17` (`--bg`) | the page; panels sit on it flat |
| Sunken lane | `#e8eae4` / `#1b211d` (`--lane`) | lanes, the current phone lane tab |
| Forest | `#2f6b4f` / `#7cc39d` (`--accent`) | actions, links, the current view, **Done** in the pipeline |
| Signal blue | `#1f5fbf` / `#8ab4ff` (`--focus`) | focus ring, **In progress** |
| Violet | `#7a3fb0` / `#c9a2ef` (`--you`) | **needs you**, **Review** (it is waiting on you) |
| Brick | `#b4352a` / `#ef7b6f` (`--blocked`) | **Blocked**, errors |

No new colour tokens. Each theme already maps these roles; the pipeline
uses the role aliases (`--status-*`), so every theme's lanes and band
follow its own palette (checked: `scripts/contrast_check.py`, 22 themes,
0 failures, with the new `* on lane ui` pairs for the edges).

### 3.3 Type

System UI stack, unchanged (`--font-body`); see section 7 for the one
font question. The scale stays the seven-step ramp (11, 12, 13, 14, 16,
18, 20 px on a 4 px grid); pass 2 fixes the roles:

| Role | Token | Treatment |
|---|---|---|
| Page title | `--text-2xl` | semibold, `--tracking-tight` |
| Sheet and dialog title | `--text-xl` | semibold |
| Panel title, sprint name | `--text-lg` | semibold |
| **Section label** (lane, Needs you, Activity, sheet sections, Insights and Roadmap panels) | `--text-sm` (was 12 px uppercase) | semibold, sentence case, `--label-caps` / `--label-tracking` |
| Body, card title | `--text-md` | regular / semibold |
| Controls, secondary | `--text-sm` | regular |
| Meta, captions, **group heads** (menus, command menu) | `--text-xs` (group heads were 11 px uppercase) | regular / semibold |
| Chips, badges | `--text-2xs` | semibold |
| **Figures** | `--font-figures` | `tabular-nums`, in the body face |

### 3.4 Space, shape and elevation

- Space: the 4 px grid, unchanged. Page heads get `--space-6` above the
  title (follow-up), not today's ~48 px.
- Radius by level, unchanged values: items (cards, controls) `--radius-md`
  6 px, panels and lanes `--radius-lg` 8 px, chips `--radius-sm`, counts
  and tags pills. The band: `--radius-sm` (an instrument scale, not a pill).
- Elevation by what a thing is: `--shadow-1` for things you pick up,
  `--shadow-panel` (none) for panels, `--shadow-3` menus and toasts,
  `--shadow-4` dialogs, `--sheet-shadow` the side sheet.

### 3.5 The one bold element: the pipeline

The sprint band and the lanes become one picture. Built here: the band is
12 px (was 8), squared to `--radius-sm`, in the lanes' order: the backlog
is the track on the left, then in progress, review, blocked (hatched), and
Done filling in from the right, right under "6/20 done"; the legend
follows; each lane head has a 3 px top edge in its status colour; on a
phone the current lane tab is the lane surface with that edge under it.
Follow-up (`board-pipeline`) finishes it: counts written inside the
segments when they fit, the band sticky under the search row while the
lanes scroll, the burn-up folded by default, the empty board drawn as an
empty band with an invitation.

```
 1440, after the follow-up
 ┌──────────────────────────────────────────────────────────────────────┐
 │ Board polish  Active  started Nov 28                     6 of 20 done │
 │ ░░░░backlog 3░░░░▕██in progress 3██▕██review 4██▕▨blocked 4▨▕███done 6███│
 └──────────────────────────────────────────────────────────────────────┘
 ┃ Needs you 10   P1 Keyboard shortcuts …  Blocked  1m ago   (3 rows, Show all 10)
 ▔▔▔▔▔▔▔▔▔▔▔▔ ▔▔▔▔▔▔▔▔▔▔▔▔ ▔▔▔▔▔▔▔▔▔▔▔▔ ▔▔▔▔▔▔▔▔▔▔▔▔ ▔▔▔▔▔▔▔▔▔▔▔▔ ┌ Activity ┐
 Backlog     3 In progress 3 Review      4 Blocked     4 Done        6 │          │
 ┌─────────┐   ┌─────────┐   ┌─────────┐   ┌─────────┐   ┌─────────┐   │          │
 │P0 Worker│   │P1 Board │   │P0 Migrate   │P0 Search│   │P0 Event │   │          │
 └─────────┘   └─────────┘   └─────────┘   └─────────┘   └─────────┘   └──────────┘
   (each ▔ edge is its lane's colour, the same as its band segment)

 390
 ┌ Backlog ┬ In progress ┬ Review ┬ Blocked ┬ Done ┐   ← tabs, current one
 │   3     │      3      │   4    │    4    │  6   │     on the lane fill with
 └─────────┴═════════════┴────────┴─────────┴──────┘     its edge (═) under it
 ┌ Board polish  6/20 done  ░░██▕██▕▨▨▕████  ⌄ ┐
```

Why this and not something louder: the board is read in a glance from the
corner of the eye. A thick, ordered, colour-coded band that is literally
the lanes in miniature answers "what is moving, where is it stuck" before
a word is read, and it is the thing a generic dashboard does not have.
Everything else gets quieter to make room for it.

### 3.6 Layout per surface (follow-ups)

```
 Page head (Inbox, Triage, Insights, Knowledge, Settings, Roadmap)
 ┌─────────────────────────────────────────────────────────────────┐
 │ Inbox                                          [Mark all read]  │  title 20 px, actions right
 │ 12 waiting on you, 3 snoozed                                    │  one plain sentence
 └─────────────────────────────────────────────────────────────────┘  --space-6 above, none of the
                                                                       labels that repeat it below

 Insights: findings first, no KPI tiles
 Cycle time rose: 16 h in History 1, 20 h in History 5.   [Last 3|Last 6|All]
 34 tasks done   median cycle 14 h 30 m   67% first pass   (a .meta-line, not 4 tiles)
 ┌ Cycle time per sprint ───────────┐ ┌ Tasks done per sprint ─────────┐
 │ finding sentence, chart, table   │ │ finding sentence, chart, table │  flat panels
 └──────────────────────────────────┘ └────────────────────────────────┘

 Squads: one row per squad, the band again
 web  Board front end          ░░██▕██▕▨▕███  3/10 done  5 need you  1 escalation   Open board
 core CLI and store            ░░░██▕█▕▨▕██   3/10 done  5 need you                 Open board
 No squad (supervisor)         ░██▕█▕▨▕█████ 34/40 done  2 need you  1 escalation   Open board
   running and escalations listed under the row, as today
```

### 3.7 Copy sheet

For the follow-ups; each changes tests that pin the string.

| Where | Now | Pass 2 |
|---|---|---|
| Phone lane tab (`phone.js`) | Doing | In progress (the lane's own name; tabs fit "In progress" at 390 in two lines) |
| Squads header summary (`squads-header.js`) | 2 squads · 20 open · 40 done · 12 need you · 2 escalations | `.meta-line`: 2 squads, 20 open, 40 done, 12 need you, 2 escalations |
| Squad card (`squads.js`) | Escalations · waiting on the supervisor PM | Waiting on the supervisor PM |
| Roadmap subtitle (`roadmap.js`) | demo · 2 sprints planned · 1 waiting for the PM · 2 proposed | 2 sprints planned, 1 waiting for the PM, 2 proposed (the project is in the header) |
| Roadmap sprint row (`roadmap-rows.js`) | Sprint Board polish · 20 tasks / Open sprint Board polish | Sprint Board polish, 20 tasks / Open on the board |
| Roadmap label (`roadmap.js`) | Vision (label above the sentence) | no label: the sentence is the heading's content, "Vision" stays only as the edit button's name ("Edit the vision") |
| Run chip (`runs.js`) | running · run 1 · <1m | Running, run 1, under a minute (now "Run 1, just started": "Run chip wording") |
| Request meta (`requests.js`, `ask-view.js`) | #1 · just now | `.meta-line`: #1, just now |
| Inbox section (`inbox-view.js`) | Waiting on you (12) | (removed: the subtitle says it) |
| Inbox row | New (on every unread row) | the unread dot alone, named "Unread" |
| Insights subtitle (`insights.js`) | demo · All 6 closed sprints: History 1 to Foundations | All 6 closed sprints, History 1 to Foundations |
| KB entry meta (`kb-entry.js`) | Added by a worker in Claude Code just now · updated just now | `.meta-line`: Added by a worker in Claude Code just now, updated just now |
| Command menu footer (`cmdk.js`) | ↑ ↓ choose · Enter run · Esc close | ↑ ↓ to choose, Enter to run, Esc to close |
| Board empty state (new) | five rotated lane stubs | "No tasks yet. Ask the PM for the first ones, or write one yourself." with Ask the PM and New task buttons; the band drawn empty |
| Sprint strip | Sprint stats (label) | (removed; the facts row speaks for itself) |
| Error notice (`api.js` callers) | as today: says what failed and that it retries | keep: it explains and does not apologise |

### 3.8 Header proposals (for `header-and-shortcut-help-leftovers`, not built here)

The header row is being reworked by another task; these are proposals for
it, not changes:

1. The Squads summary moves out of the header row into the Squads page
   head as a `.meta-line` (it wraps with a leading dot at 1440 today and
   is page content, not navigation).
2. Header counts (`.toggle .count`) and the summary use `--font-figures`
   like the rest of the board (they are in `010-header.css`, left alone).
3. The mode switch (System/Light/Dark) leaves the row for the command menu
   and Settings: it is the header's most-used-once control and costs 90 px
   at every width.
4. The Roadmap link joins Board and Squads as a view at every width where
   Insights shows (it is a view of the same project, not a page action).

### 3.9 Left alone, on purpose

The S logo and wordmark; the default palette's values; the system font;
density and the 4 px grid; card anatomy and the Move button; the
needs-you violet rule; dialogs, sheet and menus (their structure is
consistent and good); the escalation's dashed outline and the blocked
hatch (non-colour cues); the Roadmap's numbered nodes (a real sequence);
transition arrows in feed lines; the 22 theme files (each keeps its fonts,
corners and shadows; none was edited).

## 4. The plan reviewed against the brief

The plugin's second step: where did the first draft read like the default
for any dashboard, and what changed?

| First draft | Why it was a default | Revised to |
|---|---|---|
| Lead the board with a row of KPI tiles (done, cycle time, pass rate, runs ok) above the lanes, as Insights does | "Big number, small label" is the stock treatment; it would push the lanes further down and duplicate Insights | No tiles anywhere; Insights' tiles become a sentence (`insights-pages`) |
| Make "needs you" the bold element: a violet hero banner across the top | A hero banner with a coloured wash is the landing-page default; it shouts at the user all day, and needs you is already the board's strongest signal | Needs you keeps its rule and gets *quieter* (3 rows); boldness goes to the pipeline, which is information, not alarm |
| Bundle a characterful display face for titles (a grotesk or a serif) | A display serif over cream is tell 1; any bundled face is fetched on every load (`no-store`) for a tool that sits beside a terminal in the OS font | System UI stays; personality moves to the figures and labels; one font question left to the user (section 7) |
| Keep the sprint bar as a progress bar, done filling from the left | A left-filling progress bar is the default for "x of y done"; here it contradicted the lanes' order | The band in the lanes' order: work enters left, Done fills from the right under "6/20 done" |
| Restyle the uppercase labels as small caps with tracking | Still the eyebrow-label tell, and small caps synthesised in the system font look thin | Sentence case, one size up, semibold; small caps allowed only as a theme's choice (`--label-caps`) |
| Number the lanes 01-05 | Lanes are stages, but numbers would add a label that says nothing the order does not | No numbers; the colour edge links lane to band |
| Give every panel a subtle gradient wash to separate it | Gradient washes as decoration (tell 4) | Flat panels: surface plus `--line` edge |

After the review, the one element that is bold is the pipeline; the
rest of the plan removes tells (A1-A8) and adds no decoration.

## 5. Built in this task: the foundations

Structural CSS and tokens only, so every theme inherits them; no theme
file changed. Screenshots of four representative surfaces (board with
lanes, task sheet, Insights, Roadmap) and the rest are in the task report.

| Foundation | Tokens | Files |
|---|---|---|
| Section labels in sentence case, one size up | `--label-caps: normal`, `--label-tracking: 0em` (theme-settable; `--label-caps` takes `normal` or `all-small-caps`, never uppercase, `pmtool/themes.py` `CHOICE_TOKENS`) | `app.css`; 26 rules in `003-overlays`, `040-board`, `050-keys`, `060-needs`, `080-detail`, `100-feed`, `120-cmdk`, `200-ask`, `220-transcript`, `230-display`, `300-board-saved-views`, `310-inbox`, `330-sprint-updates`, `540-insights`, `800-roadmap`, `kb.css`, `burnup.css` |
| Figures in the body face | `--font-figures: var(--font-body)` (theme-settable) | `002-chips` (counts, priority), `020-sprint`, `030-filter`, `040-board`, `060-needs`, `070-squads`, `080-detail`, `090-phone`, `100-feed`, `150-labels`, `200-ask`, `220-transcript`, `230-display`, `260-task-comments`, `320-triage`, `340-archive`, `360-board-bulk-edit`, `540-insights`, `550-milestones`, `800-roadmap`, `burnup.css`, `code.css` |
| Elevation by hierarchy | `--shadow-panel: none` | `020-sprint`, `060-needs`, `070-squads`, `100-feed`, `210-settings`, `310-inbox`, `320-triage`, `540-insights`, `800-roadmap` |
| The pipeline | `--lane-edge` (local, from `--status-*`) | `020-sprint` (band order and size), `040-board` (lane edges, plain counts), `090-phone` (current tab, compact band) |
| Meta line | `.meta-line` | `002-chips` |
| Links without arrows | - | `squads.js` ("Open board") |
| Docs and tools | - | `direction.md` (pass 2 rules), `themes.md` (three optional tokens), `scripts/surface_shots.py`, `README_AGENTS.md` |

Checks: `scripts/contrast_check.py` (22 themes, 0 under threshold),
`scripts/theme_check.py default` (contract, contrast, layout sweeps,
rendered-page audit), `tests/test_themes.py` (new token bounds).

## 6. Follow-up tasks

One worker each, after this branch merges. Each: before and after shots
with `scripts/surface_shots.py OUT <surfaces>`, light and dark, 1440 and
390; tests that pin changed strings updated; `scripts/check.sh` green; the
surface's Chrome module run with `PM_BROWSER_TESTS=1`.

| Slug | Surfaces | What changes | Done when | Files | Parallel with |
|---|---|---|---|---|---|
| `board-pipeline` | Board (1440, 1024, 390), empty board | Segment counts inside the band when they fit; band sticky under the search row while lanes scroll; burn-up folded by default (the user's choice, section 7); needs strip capped at 3 rows with Show all; status badge hidden where the lane says it (A8); empty board as an empty band plus the invitation in the copy sheet; "Doing" tab renamed | The lanes start above y = 500 at 1440 x 900 on the demo board; the band and lanes read in one order; empty project shows the invitation with two working buttons; no overflow at 390-1600; Simple view unchanged | `css/020-sprint.css`, `css/040-board.css`, `css/060-needs.css`, `css/090-phone.css`, `sprint.js`, `needs.js`, `phone.js`, burnup plugin, tests in `test_board_*`, `tests/qa` pins | `insights-pages`, `inbox-triage-kb`, `settings-and-gallery` |
| `page-heads-and-meta-lines` | Inbox, Triage, Insights, Knowledge, Settings, Roadmap heads; every dotted meta string (A4) | One page-head pattern (`--space-6` above, title, one sentence, actions right) as a shared rule; every " · " join in page chrome replaced by `.meta-line` markup, per the copy sheet | No " · " in page text on any surface except document titles (a test greps the rendered pages); six page heads share one rule | new `css/8xx-page-head.css`, the JS files listed in A4, their tests | after `board-pipeline` merges (both touch `requests.js` tests) |
| `insights-pages` | Insights | KPI tiles become one sentence row; panel titles stay sentence case; chart axis labels in figures (done) | No `.ins-kpi` tiles; the four numbers are in a `.meta-line` under the head; Insights tests updated | `insights*.js`, `css/540-insights.css`, `tests/test_insights*` | all but `page-heads-and-meta-lines` |
| `inbox-triage-kb` | Inbox, Triage, Knowledge list and entry | One unread mark (dot named "Unread", no "New" word); no "Waiting on you (12)" label; kb list titles in `--fg` with the accent only on hover and focus; kb entry chips on one meta line | Inbox rows show one unread signal; kb list is not a page of green links; axe-style names unchanged | `inbox-rows.js`, `inbox-view.js`, `css/310-inbox.css`, kb plugin files, tests | all but `page-heads-and-meta-lines` |
| `roadmap-and-requests` | Roadmap, Requests panel, Ask the PM list, request wait lines | Copy sheet rows for Roadmap and requests; no label above the vision; goals keep their shadow (they are draggable), sections flat | Roadmap reads without dotted lines or a label over the vision; wait lines unchanged in content | `roadmap*.js`, `css/800-roadmap.css`, `requests.js`, `ask-view.js`, `request-wait.js`, tests | after `roadmap-docs-e2e` merges |
| `sheet-and-dialogs` | Task sheet, shortcuts dialog, command menu | Model block help to one line plus a "How models are chosen" disclosure; shortcuts in three short groups with a two-column grid at 1440; command-menu footer copy | The sheet's first screen shows status, priority, owner, sprint, labels and the model choice without scrolling at 1440 x 900; shortcuts fit 900 px tall at 1440 | `detail.js`, `task-model.js`, `css/080-detail.css`, `keys.js`, `cmdk.js`, `css/050-keys.css`, tests | after `header-and-shortcut-help-leftovers` merges (it edits shortcut help) |
| `settings-and-gallery` | Settings, theme gallery | Gallery descriptions clamped at a word, not mid-word; decide with the user whether Greenbar and Foolscap opt into `--label-caps: all-small-caps` | No mid-word ellipsis at 390-1600; theme check passes for any theme changed | `theme-gallery.js`, `css/710-theme-gallery.css`, maybe two theme files | all |
| `squads-rows` | Squads | One row per squad with the band (section 3.6), running and escalations under it; summary moves to the page head if the header task agrees | Squads at 1440 shows three squads in under 400 px of height; the band matches the board's | `squads.js`, `css/070-squads.css`, tests | after `board-pipeline` (shares the band) |

## 7. For the user to decide

1. **The band's direction.** Built: lanes' order, Done filling in from the
   right. The alternative is the familiar progress bar (Done from the
   left). It is three lines in `css/020-sprint.css` to undo. Decided by
   the PM for `board-pipeline`: kept; the five `order` values in
   `020-sprint.css` are the whole of the direction.
2. **The burn-up on the board.** Fold it by default (one line, "6 of 20
   done, 13 started" with the chart a click away) so the lanes are above
   the fold at 1440 x 900? Proposed in `board-pipeline`. Decided by the
   PM: folded by default, one click opens it, and the choice is kept (the
   `board.burnup-open` pref). Built in `board-pipeline`: the lanes start
   at y = 407 at 1440 x 900 on the demo board (they were at 785).
3. **A face of its own.** The board uses the OS font. If you want a type
   identity beside the S logo, one bundled variable face for the default
   theme (for example Atkinson Hyperlegible Next, OFL, about 40 KB, built
   for legibility at small sizes) would be the place; the cost is a fetch
   on every load. Not proposed by default.
4. **Small caps for some themes.** Greenbar (a line-printer look) and
   Foolscap set `--tracking-caps` for their capitals, which no label uses
   now; they could opt into `--label-caps: all-small-caps`.
5. **The Move button on every card.** Kept. Hiding it until hover or
   focus on desktop would calm the lanes further but makes the keyboard
   and touch path less visible.

## 8. The consistency pass (`design-page-heads-meta`)

The last pass-2 task: after seven surface tasks merged in parallel, one
look across every surface at 1440 and 390, light and dark, for what does
not yet read as one product. Before and after shots: `scripts/surface_shots.py
OUT board,squads,squad-board,roadmap,insights,triage,inbox,kb,kb-entry,settings-board`
(the `squad-board` surface is new).

Built (direction.md, "Page heads" and "Meta lines"):

- **One page head** (`css/820-page-head.css`) on Inbox, Triage, Insights,
  Knowledge, Settings, Roadmap, Squads and every plugin page, and the same
  rule on a squad's board (its crumb is the head, its goal the sentence,
  without the "Squad goal:" label, as on its card). `--space-6` under the
  header (it was about 48 px), one sentence at `--text-sm` (four pages had
  12 px, Knowledge 13 px), actions on the right. Squads had no head; the
  Triage head was two sentences; the Insights sentence repeated the
  project the header already names; the Roadmap head stacked into a
  column with a full-width button on a phone.
- **The Squads summary left the header row** (proposal 3.8.1): it was a
  mono, dotted line that wrapped to two lines as the row's filler. Now it
  is the Squads page head's sentence ("2 squads, 20 open, 40 done, 12 need
  you, 2 escalations"); `nav-room.js` no longer measures a filler.
- **No " · " in page text.** Facts with a gap (`.meta-line`, or
  `.meta-gap` in text flow) where they are separate facts; ", " where they
  read as a sentence. Every meta line, old and new, reads its facts apart
  to a screen reader (`meta-line.js`): before, "#1just now" and
  "Youjust now" were what a reader heard in the request rows, the
  Ask the PM list, roadmap cards, both threads, Inbox and Triage rows and
  the Knowledge list.

Left as they are (for the PM to file or decide):

- The header link says "Knowledge", the page, the command menu ("Go to
  Knowledge base") and README say "Knowledge base".
- ~~Chip casing~~: decided below ("Run chip casing").
- Which page action is primary: Roadmap's "Plan future sprints" is a
  filled primary in the head, the Knowledge base's "New entry" a primary
  in its toolbar, Inbox's "Mark all read" a default button. A rule ("the
  page's one action that starts work is primary") would settle it.
- The command menu's task hint is mono, so the lane word is too ("api-auth,
  In progress"); splitting it needs room `cmdk.js` (398 lines) lacks.
- Section labels inside panels differ by surface: the squad card's
  "Running" is `--text-xs`, Roadmap's "Planned" a step larger.
- The Squads empty state's "No squads in this project" is an `h2` under
  the page's `h2`.
- A failed tool call's label reads "Failed: Bash: scripts/check.sh".

Run chip casing (decided, `roadmap-goal-per-sprint-and-leftovers`):
**sentence case**, as the status badges ("Review", "Assigned to you") and
the copy sheet's own row: "Running, run 1, under a minute" (since
shortened, "Run chip wording" below), "Last run failed", "Rework 1". The git chips of the gitlinks plugin ("3 commits",
"merged 1a2b3c4") stay as written: a count and a commit id, not words.
Inside a sentence (the card's description for screen readers, ", running
run 2 for 12m") the words stay lower case. On a card narrower than the
whole chip (1024 px, five lanes: about 120 px of text for about 170 px of
words) each phrase is one unbroken box (`css/812-run-chip-fit.css`), so
the time moves under "Running, run 1," whole instead of breaking as
"under / a minute"; nothing is shortened or hidden.

Run chip wording (decided, `run-chip-one-line-at-1024`): the running
chip reads **"Run 1, just started"**, then "Run 1, 12m", "Run 1, 2h 5m",
"Run 1, 1d 3h" ("Run 1, running" while its start time is not loaded).
"Running, run 1, under a minute" was 193 px and a card at 1024 px gives
its chips 143 px (164 px at 1440), so it took two lines at every desktop
width. The new words measure 125 px at most for run 1 ("Run 12, 23h
59m" 119 px), one line from 1024 px up. "Running" left the words because
the chip already says it twice: the pulsing dot and the accent colour
are only ever on a running chip, and its title says "Run 1 is running;
it started ...". The card's description for screen readers keeps the
whole sentence (", running run 1 for under a minute"). "just started"
replaces "under a minute" on the chip only; tables and the peek keep
"<1m". Each phrase stays one unbroken box, for a narrower card or a
theme with a wider font.
