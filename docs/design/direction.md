# Board design direction

The visual direction for the local board (`pm serve`) and the design tokens
that carry it. The tokens live in `pmtool/static/app.css` `:root`; every
feature stylesheet in `pmtool/static/css/` uses them. The component rules
(section 4) are implemented on every surface; section 5 says how a new
feature's stylesheet uses the shared component files, and section 6 is a
gallery of the result. [Pass 2](pass-2.md) (Sprint 18) audited the board
again with the design plugin and changed the rules marked "(pass 2)"
below: sentence-case labels, figures in the body font, flat panels, and
the pipeline (the sprint band and the lane edges) as the board's one bold
element.

Screenshots: `docs/design/shots/before/` (before the tokens) and
`docs/design/shots/after/` (tokens adopted, no surface redesigned yet), made
with `python3 scripts/board_shots.py --out <dir> --path /squads`: `/` and
`/squads` at 1440x900 (`desk-*`) and 390x844 (`phone-*`), light and dark.

## 1. Audit: what looks unrefined today, and why

The board works and is accessible (contrast pairs pass, 24/44 px targets,
focus rings, reduced motion). What it lacks is a system: each feature picked
its own values, so the surfaces do not read as one product.

**Everything has an outline.** Cards, priority badges, chips, run badges,
the Move button, lane tabs, filter chips, the mode switch, inputs: each is a
box drawn with the 3:1 `--border`. A card is a box holding four or five more
boxes (`before/desk-light.png`, lanes). The eye finds no resting place, and
the hierarchy (card, then title, then meta) is flattened by equal-weight
strokes.

**Chips have six shapes.** Priority: mono, outlined, 4 px corners. Needs-you
badge: filled, 4 px. Escalation: dashed outline. Run chip: filled *and*
outlined. Label chip: pill. Project tag: 3 px, filled. Status pills (sprint,
squad): pill, outlined, uppercase. They sit side by side on one card and
disagree.

**Too many type sizes and two letter-spacings.** 11, 12, 13, 14, 15, 16, 17,
18 and 20 px were all in use, with section labels at 0.06em in one file and
0.07em in another. Small uppercase labels are everywhere: the header pickers
(PROJECT, SQUAD, SPRINT, SHOW CLOSED, LABEL), lane titles, strip titles,
sprint stats, burn-up, the sheet's sections. Uppercase is a strong signal,
used this often it is noise, and the header reads as a form.

**Off-grid spacing.** Paddings of 10, 11 and 14 px next to 8, 12 and 16
make neighbouring panels misalign by a pixel or two (sprint strip 12/14 px,
needs strip 10/12 px, lane 10 px, squad card 14 px).

**Elevation is ad hoc.** Cards and strips carry a 1 px shadow; menus and the
toast a raw black 24 px blur; centred dialogs (shortcuts, command menu, new
task) reuse the side sheet's shadow, which is offset 8 px to the left, so a
centred dialog looks lit from the right. Backdrops are pure black at 35 %,
heavy on the sage page.

**Colour is spent where it does not mean anything.** The mode switch's
pressed button and the current Board/Squads tab both use the accent, so the
header's loudest element is the theme setting. On a phone in dark, the
current lane tab is a bright mint block (`before/phone-dark.png`) brighter
than any card. Meanwhile meaningful colour is weak in places: escalation and
running-squad text on the supervisor card (`--lane` background) were under
4.5:1 in light (4.1 and 4.35) — fixed with the tokens, see section 3.

**Specific surfaces.**

- *Header*: two rows of native selects and pills with mixed heights (24, 26,
  30 px); the search box has an arbitrary 18 rem width; the command button
  is a lone outlined square.
- *Sprint strip and burn-up*: dense and correct, but the chart is capped at
  760 px and leaves an empty right half at 1440; stats use the uppercase
  label pattern again.
- *Needs-you strip*: at 1440 the title sits far left and its badge and age
  far right, a long eye travel; the dashed full-width "Show all" button is
  the heaviest element in the strip.
- *Lanes and cards*: a Move button on every card adds a box per card; the
  needs-you left rule (3 px purple) is the one strong accent, which is right,
  but it competes with the outlined chips.
- *Detail sheet and dialogs*: consistent in structure; titles at 17 px (off
  scale); section rules and uppercase h3s on every block.
- *Menus and toast*: fine in shape, but the raw black shadow is muddy in
  light and invisible in dark.
- *Activity rail*: good density; the alert row's red fill plus red left rule
  plus red flag is three signals for one fact.
- *Squads page*: the clearest surface; its supervisor card's darker fill is
  the right idea but lowered text contrast.
- *Empty states*: centred muted text with a code chip; plain but fine.
- *Phone*: lane tabs are five outlined boxes; the "New task" FAB covers the
  Move button of the last visible card.

## 2. Direction: "quiet instrument"

A calm, dense, professional tool. The board is something people glance at
all day between other work; it should look like a well-made instrument
panel: quiet surfaces, tight but even rhythm, and colour only where there is
something to act on.

Principles, in priority order:

1. **Colour means something.** Neutrals carry the layout. The accent (forest
   green) marks actions, links, the current view and done. Purple is
   *needs you*, red is *blocked/danger*, amber is *P1/escalation*, blue is
   *in progress*. Nothing decorative is coloured.
2. **Surfaces over strokes.** Hierarchy comes from three surface levels
   (page, sunken lane, raised card) and a light elevation scale, not from
   outlines. Strong 3:1 borders stay only where WCAG needs a component
   boundary (inputs, buttons, cards against their lane); inside a card,
   chips are tinted fills, not boxes.
3. **One type ramp, one rhythm.** Seven sizes on a 4 px grid. Every label
   is sentence case (pass 2): section labels are `--text-sm` semibold, menu
   group heads `--text-xs` semibold, never tracked capitals (an
   upper-cased label is also its accessible name, spelled out).
4. **Dense, not cramped.** Keep today's information density (it is the
   point of the tool); fix it with alignment and consistent insets instead
   of more whitespace.
5. **Quiet motion.** Short, decelerating transitions on colour and small
   transforms; sheets slide 24 px. Nothing moves under reduced motion.
6. **Light and dark are equals.** Every colour is a `light-dark()` pair
   tuned per theme (dark shadows deeper, dark accents lighter), checked by
   `scripts/contrast_check.py`.

Why this and not a bolder look: the board's job is triage. A louder palette
or bigger type would cost density and make the real signals (needs you,
blocked, escalation) compete with decoration. Sage neutrals were already the
board's identity; the direction keeps them and removes the noise around
them, so it needs no relearning.

## 3. Tokens

Themes override a subset of these tokens (colours, fonts, radii, type
scale, shadows), one file per theme: see [themes.md](themes.md), which
lists what a theme may set. Feature stylesheets never write a colour, font
family, font size, radius or shadow by hand (`tests/test_themes.py`), so
every theme reaches every surface.

All in `pmtool/static/app.css` `:root`. **Never rename or remove a token**:
feature stylesheets (including ones being written in parallel) use them; if
one is replaced, keep the old name as an alias. Colour tokens are hex
`light-dark()` pairs so the contrast script can read them; roles are
`var()` aliases of them.

### Colour: the palette (base tokens)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#f3f4f1` | `#151a17` | page |
| `--lane` | `#e8eae4` | `#1b211d` | sunken: lanes, kbd, hover rows, supervisor card |
| `--lane-drop` | `#d6e6dc` | `#24382d` | lane under a dragged card |
| `--card` | `#ffffff` | `#222924` | raised: cards, strips, sheet, menus, dialogs |
| `--fg` | `#1d2420` | `#e4e9e4` | text |
| `--muted` | `#5f6a63` | `#9aa59d` | secondary text (4.5:1 on every surface) |
| `--line` | `#d9ddd4` | `#333c36` | decorative dividers and tracks |
| `--border` | `#7c857e` | `#6f7a72` | component boundaries (3:1) |
| `--accent` / `--accent-fg` / `--accent-soft` | `#2f6b4f` / `#fff` / `#dcebe2` | `#7cc39d` / `#10251a` / `#24382d` | actions, links, current view, done |
| `--focus` | `#1f5fbf` | `#8ab4ff` | focus ring, in progress |
| `--p0` `--p1` `--p2` | `#b4352a` `#8f5d12` `#5f6a63` | `#ef7b6f` `#e2b05a` `#9aa59d` | priorities |
| `--blocked` | `#b4352a` | `#ef7b6f` | blocked |
| `--you` / `--you-soft` | `#7a3fb0` / `#efe4f8` | `#c9a2ef` / `#352a40` | needs you |
| `--error` / `--error-soft` | `#b4352a` / `#fbe7e4` | `#ef7b6f` / `#3b2522` | errors, failed |
| `--live` | `#257349` | `#6fd39a` | live, running |
| `--warn` | `#93600f` | `#e2b05a` | reconnecting, stopped |

Changed from before: dark `--lane` and `--card` a step apart for clearer
layering, light `--line` a touch lighter (decorative only), light `--p1`
(`#9a6414` to `#8f5d12`) and `--live` (`#287a4d` to `#257349`) a shade
darker so they pass 4.5:1 on `--lane`.

### Colour: semantic roles (use these in new CSS)

| Role | Alias of | Role | Alias of |
|---|---|---|---|
| `--surface-page` | `--bg` | `--status-backlog` | `--line` |
| `--surface-sunken` | `--lane` | `--status-progress` | `--focus` |
| `--surface` | `--card` | `--status-review` | `--you` |
| `--surface-hover` | lane/card mix | `--status-blocked` | `--blocked` |
| `--text` | `--fg` | `--status-done` | `--accent` |
| `--text-muted` | `--muted` | `--needs-you` / `--needs-you-soft` | `--you` / `--you-soft` |
| `--border-subtle` | `--line` | `--escalation` | `--p1` |
| `--border-strong` | `--border` | `--danger` / `--danger-soft` | `--error` / `--error-soft` |
| `--border-hover` | `--muted` | `--success` | `--live` |
| `--selection` | accent at 22 % | `--backdrop` | dialog scrim |

A new pairing gets a `/* contrast: <fg> on <bg> text|ui: where */` comment
next to its rule, naming the **palette** tokens (the script reads hex
tokens, not aliases). `app.css` holds no pairs (the base pairs are in
`scripts/contrast_check.py`, and a test holds `app.css` to exactly those);
the role pairs sit in the feature stylesheets that use the roles
(`020-sprint.css`, `040-board.css`, `050-keys.css`, `070-squads.css`).

### Type

System fonts only, no network: `--font-body` (system UI stack) and
`--font-mono` (ui-monospace stack).

| Token | Size | Use |
|---|---|---|
| `--text-2xs` | 11 px | badges, chips, mono meta |
| `--text-xs` | 12 px | meta, captions, section labels |
| `--text-sm` | 13 px | controls, secondary text |
| `--text-md` | 14 px | body, card titles |
| `--text-lg` | 16 px | panel titles; inputs on phones (no iOS zoom) |
| `--text-xl` | 18 px | sheet and dialog titles, empty-state headings |
| `--text-2xl` | 20 px | page title |

Line height `--leading` 1.45 (body), `--leading-tight` 1.25 (titles of two
or more lines). Weights `--weight-regular` 400, `--weight-medium` 500,
`--weight-semibold` 600, `--weight-bold` 700. Tracking `--tracking-tight`
-0.01em (page title). Section labels (pass 2): `font-variant-caps:
var(--label-caps)` (`normal`; a theme may choose `all-small-caps`, never
uppercase) and `letter-spacing: var(--label-tracking)` (0); `--tracking-caps`
is kept only for themes that set it. Numbers that change (counts, ages,
stats, percentages) use `--font-figures` (the body font) with
`tabular-nums`; `--font-mono` is for what you would type or paste: slugs,
branches, commands, keys, model and plugin ids, transcripts.

### Space

A 4 px grid: `--space-0` 2, `--space-1` 4, `--space-1-5` 6, `--space-2` 8,
`--space-3` 12, `--space-4` 16, `--space-5` 20, `--space-6` 24, `--space-8`
32, `--space-10` 40, `--space-12` 48 px. Panel insets are `--space-3` by
`--space-4`; gaps between panels `--space-3`; inline gaps in a row
`--space-1` to `--space-2`. Touch-target minimums (24, 40, 44 px) are not
spacing and stay literal. The board's 12 px lane gap and the rail's offsets
are written as `12px` because tests and the lane-width arithmetic depend on
them; they equal `--space-3`. Likewise the burn-up's started and completed
lines keep `var(--focus)` and `var(--accent)` (the same colours as
`--status-progress` and `--status-done`) because
`tests/test_server_burnup.py` pins those exact declarations.

### Shape and borders

`--radius-sm` 4 px (badges, menu rows, kbd), `--radius-md` / `--radius` 6 px
(controls, cards), `--radius-lg` 8 px (lanes, strips, squad cards, dialogs),
`--radius-xl` 12 px (reserved), `--radius-pill` (filter chips, counts,
status pills, label chips, FAB). `--border-width` 1 px. Focus: `--focus-ring`
(2 px solid `--focus`) at `--focus-offset` 2 px; inset (-2 px) inside
scrolling lists.

### Elevation

| Level | Token | Used by |
|---|---|---|
| 0 | none | lanes, rows, the header |
| 1 | `--shadow-1` (`--shadow`) | things you can pick up: board cards, roadmap goals (pass 2) |
| panel | `--shadow-panel` (none) | strips, the needs-you strip, squad cards, the rail, Insights panels, Inbox and Triage lists, Roadmap vision and dialogue, Settings sections: flat, `--card` and a 1 px `--line` edge (pass 2) |
| 2 | `--shadow-2` | hovered or lifted cards (follow-ups) |
| 3 | `--shadow-3` | menus, the toast, the phone FAB |
| 4 | `--shadow-4` | centred dialogs |
| side | `--sheet-shadow` | the detail sheet and the Activity drawer |

Light shadows are tinted with the neutral hue (`rgb(22 30 25 / a)`), dark
ones are black and deeper. `--backdrop` is the dialog scrim.

### Control heights, extra fills and icons

Defined next to the rules that use them, listed here so the token set is
complete:

| Token | Value | Where |
|---|---|---|
| `--control-h` | 28 px (40 on phones, 44 on touch screens) | `001-controls.css`: header, toolbars, the filter row |
| `--control-h-dialog` | 32 px (40 / 44) | `001-controls.css`: fields and buttons in dialogs and forms |
| `--control-h-phone` / `--control-h-touch` | 40 / 44 px | `001-controls.css` |
| `--progress-soft` | `#e3ecf9` / `#1e2a3d` | `002-chips.css`: in-progress badge fill |
| `--amber-soft` | `#f6ecd9` / `#3a3020` | `002-chips.css`: rework and amber badge fill |
| `--radius-xs` / `--text-3xs` | 2 px / 10 px | `670-theme-tokens.css`: legend swatches / chart axis counts |
| `--ring-added`, `--ring-added-from`, `--ring-soft`, `--ring-knockout`, `--bar-current-w` | rings and the current-row bar | `670-theme-tokens.css`: state indicators, fixed across themes |
| `--font-heading` | unset (headings inherit `--font-body`) | `670-theme-tokens.css`: `h1`-`h3`, for themes |
| `--icon-person` | `url("/css/icons/person.svg")` | `app.css`: a CSS mask (`background: currentColor`) for a control whose words give way to an icon; the page's CSP allows only `'self'`, so icons are files under `css/icons/`, never `data:` URIs |

Layers: `--z-fab` 4, `--z-sticky` 5 (header), `--z-drawer` 6, `--z-menu` 20,
`--z-toast` 21, `--z-skip` 30.

### Motion

`--dur-fast` 120 ms (colour, border, opacity), `--dur-base` 180 ms (chevrons,
menus), `--dur-slow` 240 ms (sheet and dialog entry); `--ease-out`
`cubic-bezier(0.2, 0, 0, 1)` for entering and state changes, `--ease-in-out`
for things that move and return. `--t` is kept as an alias of `--dur-fast`.
Under `prefers-reduced-motion: reduce` every duration is 0 and animations
are off.
The one longer motion is the header mark's (`895-logo-draw.css`,
`--dur-draw` 600 ms): on hover (only where there is a real hover) or
keyboard focus the S draws itself and the dot drops in, once, from
keyframes alone, so at rest and on leaving the mark is the still one.

### Base rules that new features inherit

`app.css` gives zero-specificity (`:where()`) defaults so a new stylesheet
gets the look without restating it: text inputs, textareas and selects
(13 px, `--card` fill, `--border`, `--radius`, hover `--border-hover`,
placeholder `--muted`), checkboxes and radios (`accent-color`), `dialog`
(card surface, `--radius-lg`, `--shadow-4`, `--backdrop`), `kbd` and `code`
(mono), `hr` (`--line`), `::selection`. Feature rules override them at any
specificity.

## 4. Component rules

What every surface follows (the gallery in section 6 shows them).

**Buttons.** Three kinds. *Default*: `--card` fill, 1 px `--border`,
`--radius`, 13 px, 5 px 8 px padding, hover `--border-hover`. *Primary*
(`button.primary`, one per dialog or form): `--accent` fill, `--accent-fg`
text, semibold. *Quiet* (icon buttons, Move, lane "+", toggles in a group):
no border at rest, `--surface-hover` fill on hover, a border only when
pressed or expanded. Pressed toggles use `--accent-soft` with `--accent`
text, not a solid accent fill (the solid fill is for the primary button
only; pass 2 gave the current phone lane tab its pipeline edge instead). All keep 24 px targets, 44 px on phones
and touch screens.

**Inputs and selects.** Same box as the default button; 32 px tall in
dialogs, 40 px on phones with 16 px text. Errors: `--danger` border and a
`.field-error` line under the field (text starts with "!", so it is not
colour alone). Labels sit above the field in sentence case, `--text-xs`
semibold `--muted`; the header pickers lose their uppercase labels in
favour of a sentence-case label or a self-describing first option.

**Chips and badges** (one family, three tones):

- *Count* (needs-you count, filter count): pill, figures `--text-2xs`, soft
  fill of its role (`--needs-you-soft`, `--accent-soft`).
- *Status/meaning* (needs you, blocked, running, failed, escalation): 4 px
  corners, `--text-2xs` semibold, soft fill and strong text of the role, no
  border. Escalation keeps its dashed outline, its non-colour cue; running
  keeps its pulsing dot.
- *Tag* (labels, project, squad): pill, `--text-2xs`, one of the four label
  tones; the project tag becomes a label-style pill.
- *Priority*: figures `--text-2xs` semibold, 4 px corners, outlined in its colour (the
  one outlined badge, so P0/P1/P2 scan down a lane). A Needs you row with
  no priority (a squad's question, a request) keeps the column: a box the
  size of a priority badge, outlined in `--line`, holding the person icon
  in `--muted` (hidden from screen readers; `needs.js` `askMark()`,
  `css/895-board-nits.css`), so every title starts at the same place.

**Cards.** `--card` on `--lane`, 1 px `--border` (it is the card's boundary
against its lane), `--radius`, `--shadow-1`, `--space-2` to `--space-3`
inset, `--space-1-5` gap between rows. Anatomy, top to bottom: (1) head:
priority, title (`--text-md` semibold, two lines then wrap), status badges;
(2) run badges; (3) note (`--text-xs`, 2-line clamp, `--line` left rule);
(4) meta row: owner, tags, age (`--font-figures` `--text-xs` `--muted`), with the drag
grip and Move at the end. Needs-you cards keep the 3 px `--needs-you` left
rule. Hover: `--border-hover`; the Move button is quiet (no box) until hover
or focus.

**Panels** (sprint strip, needs-you strip, squad cards, Activity rail):
`--card`, 1 px `--line`, `--radius-lg`, `--shadow-panel` (flat, pass 2),
`--space-3` `--space-4` inset, `--space-3` apart. One title per panel:
`--text-sm` semibold sentence case in the panel's role colour (or
`--muted`). Sub-sections are separated by a `--line` rule, not by another
uppercase heading where avoidable.

**Lanes.** `--lane`, `--radius-lg`, no shadow. Title sticky, sentence
case `--text-sm` semibold `--fg`, the count a plain `--muted` figure after
it (no chip). **The pipeline (pass 2):** the head's top edge is 3 px of
the lane's status colour (`--border` backlog, `--status-progress`,
`--status-review`, `--status-blocked`, `--status-done`), and the sprint
band above runs in the lanes' order (backlog track on the left, Done
filling in from the right, `css/020-sprint.css`), so the band is a map of
the lanes. From 641 px the band is the sprint strip's floor (24 px, full
width) with each segment's count and name inside it where they fit (the
name gives way first, then the figure, by the segment's width; the backlog
and blocked words sit on a small `--card` tab), and the strip sticks under
the header with only the band in sight while the lanes scroll
(`--band-pin`; lanes and the Activity rail make room for it). A drop
target shows `--lane-drop` and a dashed `--accent` outline. A card's
"Review" or "Blocked" badge is hidden in the lane of that name (pass 2,
A8); it stays in the list layout, swimlane rows, the Needs you strip and
the sheet.

**Menus** (Move, quick pickers, card menu, command menu list):
`--card`, 1 px `--border-hover`, `--radius`, `--shadow-3`, `--space-1`
inset; rows 32 px (44 px touch), `--radius-sm`, hover and active
`--accent-soft`; the active command row adds the 3 px `--focus` inset bar.
Group headings sentence case, `--text-xs` semibold `--muted`.

**Dialogs** (shortcuts, command menu, new task): centred, `--card`,
1 px `--line`, `--radius-lg`, `--shadow-4`, `--backdrop`, `--space-4`
inset; title `--text-xl` semibold with a quiet close button at the right;
actions at the bottom right, primary last. The **detail sheet** is a side
dialog: full height, no radius, `--sheet-shadow`, slides 24 px in over
`--dur-slow`; section headings as the panel title style. Its top block
(pass 2) is one unit with no rule inside: the field grid (Status with its
lane's pipeline edge, Priority, Owner, Sprint, Model, Size), the routed
model line with its "How models are chosen" disclosure, and Labels; then
Detail, Notes, dependencies and the record under rules. The shortcuts
dialog (pass 2) is three groups (Anywhere and on the board, Cards, Pages
and dialogs) with jump buttons under the title; from 1024 px it is up to
1200 px wide and each group's sections sit in two columns; the head stays
put while the groups scroll (`keys-help.js`, `css/050-keys.css`).

**Toast.** `--card`, 1 px `--border-hover`, `--radius`, `--shadow-3`,
bottom centre (full width less 32 px on phones), one action button in
`--accent`.

**Strips and banners.** The error notice and the stale banner: full width,
`--danger-soft` fill, `--danger` text, no extra rule. Alerts in lists use
one signal plus text: a 3 px `--danger` left rule and the "alert" flag, not
also a fill.

**Header.** One row at 1024 px and up: mark, views, pickers, Needs you, the quiet page buttons (Inbox, Triage,
Requests, Activity, Settings, command), live, mode. Views and the mode
switch are segmented quiet buttons; the current view takes
`--accent-soft` and `--accent` at the others' weight (a heavier one made it
wider and moved the links after it, `css/870-view-links-place.css`). Controls share one height (`--control-h`). Room is made
with CSS only and every accessible name stays: below 1440 px the wordmark
and the Requests, Triage and Inbox words go (all three words or none);
below 1280 px the Project label, "Show ", the live word, the command button and the mode switch go, and the
insets tighten (toggles 6 px, icon buttons and counts 4 px, sprint picker
136 px) and Needs you is `--icon-person` plus its count; from 1280 to
1599 px "Show closed" is "closed". From 1280 px the Sprint picker has no
fixed cap: it is as wide as its longest choice and narrows only as a
give-way step (below), so "Reminders and waitlist (active)" shows whole
at 1440 px (`css/895-board-nits.css`). (The /squads summary was a header
item until the page heads pass; it is the Squads page head's sentence
now.) A new header item must fit 1024 px on `/` with the needs, inbox and triage
counts showing; measure, do not guess. Inbox (a tray with an arrow in),
Triage (a check and a cross beside two lines) and Requests (a speech
bubble with three dots) draw their icons from `header-icons.js`: one
family with the command, gear and theme icons (16 px grid, 1.5 px round
strokes, no fills), each with its own outline so they stay apart at 16 px
in one colour; their titles name the page and its keys.

On touch screens wider than a phone (`(pointer: coarse) and (min-width:
641px)`) every header control is 44 px and the command button shows, so
the header gives way one width step earlier than with a mouse: from 1440
to 1599 px the wordmark and the Requests and Triage words go too; from 1280 to 1599 px
the Project label, "Show " and the live and Inbox words go (the mode
switch stays), and below 1280 px, on top of the mouse mid-width rules, the
gaps go to 6 px, the Project and Squad pickers cap at 8rem and Sprint at
120 px, and Inbox, Triage and Requests are square 44 px icon buttons with
their count as a corner badge (as on the crowded phone row). The views and
Triage get 44 px targets (the views group is 48 px tall, like the mode
switch). One row at 1024, 1280, 1440 and 1600 px with three-digit counts,
Triage's new count and a Requests count (`css/490-touch-header.css`,
checked by `tests/test_board_leftovers_4.py`); shots in `shots/touch/`.

From 641 to 1023 px (tablets, narrow windows; either pointer) the
header is still one row and never wider than the window, and the phone's
Filters disclosure is its overflow: one rule, not a breakpoint per
control. The Project, Squad and Sprint pickers, Show closed and the mode
switch always fold into it in this range; the row keeps the mark, the
views, Needs you (`--icon-person` and its count), Filters (funnel, word,
and the count of non-default picks: squad, sprint), the page buttons as
icons with their counts (on touch, square 44 px buttons with corner
badges, as at 641-1279 px) and the live dot. Below 768 px the page links
fold too, as on a phone: Inbox, Settings and the command button, and
Triage while it has no new items; each stays in the row on its own page,
and Requests stays (a live count; its panel hangs from the header).
Opened, the disclosure is a band under the row: the folded page links
with their words, then the pickers side by side with their labels, Show
closed, and the mode switch at the end; the search row stays where it
is. A long name in a picker ends in an ellipsis (`text-overflow` on the
native select; Safari clips it instead). One row with no overflow from
641 to 1023 px on `/`, a squad's board, `/squads`, `/inbox`, `/triage`
and `/settings`, with three-digit counts, long project, squad and sprint
names and room for a third view link (`css/560-header-tablet.css`,
`phone.js` `FOLD_QUERY`; checked by `tests/test_header_tablet_widths.py`).

What the header row shows, by width (words hidden are still the
controls' names; "folded" means in the Filters disclosure). The view
links (Roadmap, the plugins' links and Insights) follow "View links
first" below; the table gives the Board with the widest counts:

| Width | Row | Folded or gone |
|---|---|---|
| 1600 px and up | everything with its words | |
| 1440-1599 | everything; "Show closed" reads "closed"; touch: no wordmark, no Requests, Triage, Inbox or live words, no Project label | (touch) words |
| 1280-1439 | the mark without the wordmark, no Requests, Triage or Inbox words, "closed"; touch also drops the live word and the Project label | only words |
| 1024-1279 | mark, views, pickers (capped), Needs you icon and count, page buttons as icons and counts, Activity, Settings, live dot; touch: command button, corner badges | Project label, "Show ", live word, mode switch (mouse: command button); at 1024 px the Board's Insights link (every step taken) |
| 768-1023 | mark, views (Roadmap only on /roadmap; Knowledge and Insights where they fit), Needs you, Filters, Inbox, Triage, Requests, Activity and Settings icons (touch: command button), live dot | pickers, Show closed, mode switch |
| 641-767 | mark, views (as above), Needs you, Filters, Requests, Activity, live dot; Triage with new items; the current page's button | as above plus Inbox, Settings, command button, Triage without new items |
| 640 and less (phone) | Board/Squads, Needs you, Filters, Activity (board views only), live dot; Triage with new items | the mark, page links, pickers, search row; the mode switch is in Settings > Board; Requests is on the Ask the PM button |
| Simple view on, 1024 px and up | mark, views, pickers, "Ask the PM" (with the Requests count), Settings, live dot (Needs you and Show closed only while they are on; the current page's button); "Simple view" (pressed) only on a page without the search row | Needs you, Show closed, Inbox, Triage, Requests, Activity, command button, mode switch, plugin buttons |
| Simple view on, 641-1023 | mark, views, Filters, "Ask the PM" (with the Requests count; 641-767 its icon and count), "Simple view" (pressed), Settings (768 px and up), live dot | as off, plus Needs you and the page buttons but Settings |
| Simple view on, 640 and less | Board/Squads, Filters, "Simple view" (pressed), live dot | as off, plus Needs you, Activity and Triage; the floating Ask the PM button stays |

View links first. A plugin's header link (`board.navLink`,
`static/plugin-pages.js`), or any view link with `data-nav-fit`, shows on
every view in the same place from 1024 px, the Board included, and never
pushes the row onto a second line (`static/nav-room.js`,
`css/800-nav-room.css`). The views come right after the mark, so they do not
move. Where the row is full (the Board's, with its pickers and counts) the
items after the spacer give way first, one step at a time and only as far
as the links need. Each step is a look the header already has at a narrower
width: the Project label, "Show ", the live word and (with a mouse) the
command button, then Needs you as its icon and count, then the mode switch
(last in the row), then Show closed while it is off (Settings > Board has
it), then the Project, Squad and Sprint pickers narrowing to 8rem each (or
their own width, if less; a long name ends in an ellipsis, the whole of it
in the box's tooltip and its list), then the Inbox, Triage and Requests
words (all three), then Activity as its icon, and last the pickers
narrowing to their 4.5rem floor. The words come after Show closed and the
pickers' names by the PM's decision (Sprint 20): 1440 px is the most common
desktop width, and there the words show with ordinary content (a project
name of about 14 characters such as "clinic-booking", a sprint name of
about 22 such as "Reminders and waitlist", counts up to two digits, the
default view links, no plugin links); measured on the Board at 1440 px
with a mouse, the row with the words needs 1,445 px with the demo's counts
and 1,508 px with two-digit Needs you, Inbox, Triage and Requests counts,
against 1,424 px (1,440 less the 16 to spare); the command button gives
38 px and Show closed 78 px, so the row fits with 33 and 48 px to spare;
with the 14- and 22-character names and two-digit counts the pickers'
names step is taken too and the words still show.
With unusual content (a long project name, plugin links, three-digit
counts) the words may give way: that is the rule working. With
the steps taken, nothing overflows, the row keeps its height and 16 px stay
free. This is measured after
every render, resize and header change. Only when every step is taken is a
link hidden, and then the command menu's "Go to TITLE" leads to its page.
From 641 to 1023 px no step is taken, because the fold is the overflow.
The Roadmap link (after Board) carries `data-nav-fit` too, and so does
Insights (`data-nav-fit="end"`: it stays last in the views, plugins' links
go before it) and any built-in view link added later. Which link gives
way: never the current page's; then the last in the views first, so its
going moves no other link. Once a link gives way, no link after it shows,
even a narrower one that would fit: the shown links are always the first
in the views, plus the current page's. That is Insights, then the plugins' links from
the last, then Roadmap. Insights goes first because it is read at a
sprint's end (the analyst's conclusions and the findings), while Knowledge
is read during the work; and the Board, the one view where it gives way,
has its own way there ("See what stands out in Insights" under the sprint
strip's stats).
A link that gives way is still in the command menu ("Go to TITLE") and
behind its G-then key (Insights: G then N). Measured with the widest
counts (insights-link-same-rule): on the Board at 1024 px Roadmap and
Knowledge take every step, the pickers narrowing included, and Insights
does not fit (mouse and touch), so it shows there only on /insights; from
1280 px it shows on the Board too (1280: labels, Needs you, mode switch
with a mouse, also Show closed, the words and Activity on touch; 1440
with a mouse: Show closed with two-digit or three-digit counts, the
words only with longer content still, such as a long project name or a
plugin's link; 1920: no step). Every other view takes the Board's steps
and shows the Board's links (plus its own), though its row has room
(board-nits-from-demo-shots: the Roadmap showed the mode switch, the live
word and the command button at 1440 px where the Board did not):
`nav-room.js` measures the row as the Board's (the page's `html.view-*`
class and the hiding of the pickers, Show closed, Needs you and Activity
lifted for the measure, within one task, so nothing is painted), then
fits the view's own row from those steps with the Board's links and its
own (on /insights, Insights), taking more steps only if that row needs
them. Simple view keeps its own short row (the table's "Simple view on"
rows) and is fitted as it is.
So the same items show in the same places on every view, for the same
content and width (`tests/test_header_and_shortcut_help_leftovers.py`).
Squads is the one view whose content differs: with several projects its
Project picker has no "All projects" (a squad is one project's), so it
can take fewer steps than the Board, never more. A "More" control for the links that
give way was weighed and left out: at 1024 px on the Board, with every
step taken, the pickers can still give 68 px with a mouse but 43 px on
touch, less than a 44 px button and the 16 px to spare, so on touch it
would not fit where it is needed; it would hold one link, and the Board
already leads to Insights from its sprint strip. Measure the Board
at 1024 px with the widest counts before adding another view link. A plugin
page hides the board's strip, lanes and filter row with one shared rule
(`css/600-plugin-pages.css`).

A control shows where it acts (`static/view-controls.js`,
`css/870-view-controls.css`; Sprint 20). A header control shows only on
views where it does something there. The Activity button opens the
Activity rail, which is part of the board's layout, so it shows on the
Board and a squad's board only: after every render it is hidden while the
board's layout is not laid out (Squads, Roadmap, Insights, plugin pages,
Inbox, Triage, Settings, and any page added later that hides the layout),
and an open drawer closes on the way out. The floating Ask the PM button
(a phone's; it also carries the Requests count there) shows on the views
of one project's work, where asking is about what is in view: the Board,
a squad's board, Squads, Roadmap, Insights and plugin pages; Inbox, Triage
and Settings hide it (their rows carry their own actions, and Settings is
not a project's work). Checked on every view at 390, 1024 and 1440 px by
`tests/test_view_controls.py`, which also fails until a new page is listed.

The search row under it (the board only) is one line from 840 px (900 px
on touch screens). From 641 to 839 px (641-899 on touch) it is two lines
by design, not a wrap: the Views button and the search box, which takes
the rest; then the chips, Label, the count and Clear, and Display at the
end (`css/580-board-leftovers-5.css`; confirmed by the PM in Sprint 12).
With every filter on (a modified saved view, a label picked, every chip
pressed) the row still holds: below 1440 px "Update view" and "Save as
new" move into the Views menu (the button still says "modified"); below
1280 px the count reads "X of Y" and Clear filters "Clear" (whole for
screen readers), the gaps are 8 px and the Views button is capped; below
1024 px the Label select is capped at 7rem; and in the one-line range the
search box shrinks first, to 6rem (`css/620-leftovers-s13.css`).
Its Label filter stays a native select but is dressed as the header's
comboboxes: their height, border, radius, padding and text, and the
combobox's chevron in place of the browser's arrow, no wider than the
native box, so the row fits as before (`css/886-label-picker-wide.css`;
checked against the Sprint combobox by `tests/test_label_picker_wide.py`).
On a phone it lives in the Filters disclosure.

**Simple view** (`static/simple-view.js`, `css/660-simple-view.css`) is one
switch, `data-simple` on `<html>` (set by `theme.js` before the first
paint), that strips the whole board: cards keep the title, priority, sprint
and labels (plus the grip, Move and the bulk-select box); the header row
keeps what the table's "Simple view on" rows say; the search row keeps the
search box, the count and Clear (an active filter stays in sight) and the
button; main's column keeps the crumb, the sprint strip's head line and the
lanes, not the needs-you strip, burn-up, sprint updates or the Activity
rail. Two choices the PM made: a needs-you card keeps its `--you` left
edge (3 px; the one signal Simple view keeps besides the priority). It is not an
owner stripe: `.card.you` marks every card that needs you (`needsYou()` in
`state.js`: owner you, in Review, or blocked on you), so a card owned by
you keeps it while its owner chip is hidden, and so does a card in Review
owned by a worker. The settings switch's help and the `M` shortcut say so.
Under All
projects the card's project tag stays hidden (the Project picker says which
projects are shown). The shortcuts of the controls it hides
still work: pages (`G` then a letter) open as usual; Display (`Shift+V`), Views
(`V`) and the Requests panel open under the visible Simple view button and give
focus back to it (`simple-view.js`'s `anchorFor()`); "Show Activity" is not
offered while the rail is hidden. Every rule hides by default (`display: none`) and lists what stays, so
a chip, panel or header button added later is hidden with no change. Its
button, "Simple view" (`aria-pressed`, key M), is at the end of the search
row from 1024 px and on a phone (in the Filters disclosure, as a row like
Display); from 641 to 1023 px the search row is left as it is and the
header's twin stands in: in the open Filters band while off, in the row
while on. With filters on (the count and Clear show) the search row's
button is its icon, square, and on touch screens from 1024 to 1279 px the
Label select is capped at 10rem for it. While on, the twin is in the header row at every width below
1024 px, and from 1024 px on a page without the search row, so it is always
in sight. Simple view hides Requests, whose panel holds the only other on-screen
Ask the PM button above phone width, so from 641 px the row shows an "Ask the PM"
button in its place (`static/simple-ask.js`, `css/690-simple-ask.css`): a quiet
button with the Requests icon, its words (from 768 px) and the Requests count (its name
"Ask the PM, N requests need you"), that opens the Ask the PM box as `C`
does; on a phone the floating Ask the PM button is the one. It holds one row
at every width with the widest counts and longest names (`tests/test_simple_ask.py`).
Off, the header row and the search row are exactly as above.

On a phone the row holds Board/Squads, Needs you, Filters, Activity and
the live dot; page links live in the Filters disclosure, except Triage
while it has new items (its signal).

Phone: the Filters disclosure (`css/880-phone-filters.css`,
`static/filters-foot.js`; Sprint 20). It holds navigation and filters, so
each is as compact as a pattern the header already has: the mark and the
page links (Inbox, Triage, Roadmap, the plugins' pages, Insights,
Settings, Command menu, in their page order, which is the keyboard's) are
one wrapping row of 44 px quiet links as wide as their words; a `--line`
rule; the pickers with each label over its control, Project and Squad
sharing a row, then Sprint on a row of its own (so an ordinary sprint name
shows whole at 360 px; `css/882-phone-sprint-picker.css`) and Show closed
on its own 44 px line under it; the search row with Views,
Display and Simple view sharing its first line, and its Label filter (a
native select) dressed as the pickers: its name over it, the whole row
wide, the combobox's chevron (`css/885-phone-label-picker.css`); and a Close filters
button (a default button) at the foot, which closes the disclosure and
puts focus on Filters. The mode switch is not in it on a phone: Settings >
Board ("Mode") and the command menu have it. Measured at 390 x 844 on the
Board with the Hello plugin and the Knowledge base: 1,064 px open before,
674 px after (under one screen). `Esc` closes one thing at a time: an
open Activity drawer first (it lies over the page; `feed.js` marks the key
used), then Filters. Then the row is "crowded": Triage and
the Filters count become corner badges on square icon buttons (the icon
and its count side by side, centred as a pair, the count raised to the
icon's top right corner so it hides none of it, up to three digits;
`css/895-board-nits.css`), gaps go to
4 px, and Needs you shows `--icon-person` plus its count (the words are
sized to 0, so its name is still "Needs you N"); as a last resort the row
wraps, it never overflows 390 px.

**The header sticks while it fits** (`static/header-pin.js`,
`css/850-header-pin.css`). The header sticks to the top of the window
only while it is at most 40 % of the visible screen (the visual
viewport, which the on-screen keyboard shortens); taller, it scrolls with
the page like any other block. That is the case on a phone with Filters
open (the page links, the plugins' pages, the pickers, Show closed and
the search row make it about 670 px tall; it was about 1,100 px before the
disclosure was shortened), on a
landscape phone (844 x 390: the row and the search row are 181 px), and
with the keyboard up. Every row of the open disclosure and the board
under it are then reached by scrolling, and nothing under the header
keeps room for it while it does not stick (`--top-h` is 0 for the lanes,
the pinned sprint band and the Activity rail). Closed again, it sticks
again. Escape, with focus in the header, closes the open disclosure and
puts focus on Filters (its `aria-expanded` says it is collapsed); a
search box with text takes the first Escape to clear it. Why not a
bounded panel scrolling inside the header, or a sheet: the disclosure is
the header's overflow at every width below 1024 px, a band in the row's
flow, and the phone's other disclosure (the sprint strip) also pushes the
page down; a scroller inside a sticky header is a second scroller under
a finger, and a sheet would take the search row away from the lanes it
filters. A new header item needs no rule of its own: the measure follows
the header's height. Checked by `tests/test_header_pin.py` at 360 x 640,
390 x 844, 844 x 390 and 768 x 1024, with Filters closed, open, open with
more rows, and the search box focused with the keyboard's shorter screen,
light and dark: a sticky header is at most 40 % of the visible screen,
the first lane shows at least 120 px when scrolled to, every header
control is the element under its own centre once scrolled to, and nothing
overflows sideways.

**Phone.** Lane tabs are a segmented control (quiet buttons in one
`--line`-bordered group), each as wide as its name (the lanes' own names:
"In progress", not "Doing"); the current tab is the `--lane` surface with its
lane's 3 px pipeline edge under it (pass 2; it was a solid accent block). The
FAB is a pill with `--shadow-3` and leaves room above the last card
(`main .wrap` bottom padding). It never covers a banner: the rows between
the lane tabs and the lanes (the sprint strip, the PM's advice card "2 of 3
worker slots free...", the Needs you strip, a squad's head and goal, and
any row a feature adds there: `main .wrap`'s visible children before
`.board-layout`). While any of them reaches into its band (the bottom
72 px of the screen: scrolled there, or pushed down by an open Filters) it
steps aside, as it does for the selection bar (hidden, out of the tab
order, never while it has keyboard focus; focus a tap left there, as
closing the Ask the PM box hands it back, doesn't hold it:
`tests/test_phone_fab_covers_needs_form.py`), and comes back once they
have passed.
This holds at every scroll position, not only at rest, which is why it is
a step-aside and not reserved room: bottom padding cannot keep a banner
clear mid-scroll, and wrapping every banner's text short of the button
would cost each line a third of its width. Lane cards are the one thing it
may lie over while scrolling; at rest the last one has room above it. A
folded 48 px circle was tried and still hid a title's end
(`static/fab-room.js`, `css/895-board-nits.css`; checked at 360 and
390 px, light and dark, by `tests/test_fab_room_banners.py`). No
horizontal page overflow at 390 px.

**Empty states.** Centred, max 560 px, heading `--text-xl` `--fg`, body
`--muted`, commands in a `--lane` code chip. The empty board is the
exception (pass 2): a project with no tasks shows, where the lanes start,
a `--lane` panel with the backlog's pipeline edge, "No tasks yet", one
sentence and the Ask the PM (primary) and New task buttons
(`board-invite.js`).

**Page heads (pass 2, A7).** Every page that is not the board (Inbox,
Triage, Insights, Knowledge, Settings, Roadmap, Squads, a plugin's page)
opens with one head, `css/820-page-head.css`: `--space-6` between the
header and the title (`main .wrap > .page`), the title (`--text-2xl`
semibold, `--tracking-tight`), one plain sentence under it
(`.page-head-sub`, `--text-sm` `--muted`; counts read as a sentence: "2
squads, 20 open, 40 done"), the page's actions on the right
(`.page-head-acts`, wrapping under the title on a phone), and `--space-4`
to what follows. Markup: `.page-head > .page-head-titles > h2 +
p.page-head-sub`, then `.page-head-acts`; the page's section carries
`.page`. A plugin's page gets the head from `board.page()` and may put its
sentence in `.page-head-titles` (the Knowledge base does). A squad's board
uses the same rule on its crumb: the squad's name is the title, the way
back and its status beside it, Messages on the right, the squad's goal
as the sentence. A page never restates the head's look.

**Meta lines (pass 2, A4).** Facts about a thing sit side by side with a
`--space-3` gap, never joined with " · " (document titles keep the dot:
the browser tab's convention). In a flex row the line is a `.meta-line`
(`002-chips.css`); in text flow the gap is a `.meta-gap`. Either way a
", " sits between two facts, visually hidden (`.sr-only`) or sized to 0,
so screen readers, a control's accessible name and `textContent` read
"12 waiting on you, 3 unread", not "12 waiting on you3 unread":
`meta-line.js` (`metaLine`, `fillMeta`, `metaSep`, `metaGap`; `fillMeta`
leaves the line alone while its facts are unchanged, so polls do not
rebuild it). Where the facts read as a sentence (a status, a hint, a
count list) they are joined with ", " in plain sight instead.

**Floating toolbar** (the bulk-edit selection bar). The toast's look
(`--card`, 1 px `--border-hover`, `--radius`, `--shadow-3`), bottom
centre, full width less 16 px on phones; its actions are
quiet buttons at `--control-h` (`--accent-soft` while their menu is open),
the confirming action is the primary button, its menus are menus. On a
phone it is one row (`css/881-phone-selection-bar.css`): the count, then
the actions in a row that scrolls sideways with Clear held at its end, and
the floating Ask the PM button hides while cards are selected, so the bar
takes its place. At 360 x 640 with three cards selected the fixed chrome
(header and lane tabs, the bar, the button's room) went from 50 % of the
screen (115 + 131 + 76 px) to 28 % (115 + 62 px).

## 5. Shared component files: how a new feature uses them

Four files load before every feature stylesheet. Every rule in them is
`:where()` or a bare element plus `:where()`, so it has (almost) no
specificity: a feature's own rule always wins, and a feature that uses the
right element or class gets the look without writing anything.

| File | Gives you |
|---|---|
| `001-controls.css` | `button.primary`; `.quiet` and `button.icon` (no box until hover); pressed toggles (`aria-pressed`) in `--accent-soft`; `.segmented` groups; `.toolbar` rows at `--control-h`; `.field-label`, `.field-error`, `aria-invalid` borders; 44 px targets for quiet and segmented items on touch. The `--control-h*` tokens. |
| `002-chips.css` | The chip family: `.count[data-tone]`, `.badge[data-tone]`, `.tag[data-tone]`, `.pri.P0/P1/P2`, plus the board's own chip classes. One height (18 px), one size. |
| `003-overlays.css` | `<dialog>` (centred, elevation 4, scrim, `.sheet-head` title and close), `role="menu"` / `.move-menu` / `[popover]` boxes and `menuitem` rows, `.toast`, `.field` label-over-control with 32 px controls (40 / 44 on phones and touch). |
| `004-motion.css` | Enter and exit motion for all of the above and for cards arriving in a lane, only under `prefers-reduced-motion: no-preference`. |

A new feature's stylesheet should:

1. **Use the markup the shared files know** before writing CSS: a
   `<dialog>` with a `.sheet-head`, `role="menu"` with `menuitem` rows,
   `.field` wrappers, `button.primary` once per form, `.quiet` for icon and
   toggle buttons, `.count` / `.badge` / `.tag` for chips. Then style only
   layout (grid, gaps, widths, placement).
2. **Use tokens only**: `--text-*` for type, `--space-*` for padding and
   gaps, `--radius-*`, `--shadow-1..4`, `--dur-*` / `--ease-*`, the colour
   roles. Literal px are for sizes and touch minimums (24, 40, 44 px),
   hairlines and layout arithmetic, nothing else. No hex, no `rgba()`
   (tests check several feature files).
3. **Name every colour pair it introduces** in a
   `/* contrast: <fg> on <bg> text|ui: where */` comment, with palette
   token names, and run `python3 scripts/contrast_check.py`.
4. **Keep targets**: 24 px everywhere, 44 px under `(pointer: coarse)` and
   on phones (write the query as `(pointer: coarse), (max-width: 640px)`).
   Focus rings come from app.css; inside scrolling lists use an inset ring
   (`outline-offset: -2px`).
5. **Not move anything under reduced motion**: put transitions and
   animations in `@media (prefers-reduced-motion: no-preference)` or rely
   on the token durations (they are 0 under reduce).
6. **Fit the header**: if it adds a header item, check `/`, `/squads` and
   its own page at 1024 and 1440 px and at 641 and 768 px (one row) and at
   390 px (no horizontal overflow); give way with CSS (icon only, words sized to 0 or
   visually hidden, a row in the phone Filters disclosure), never by
   dropping the accessible name.
7. **Not restate the shared look**: if a rule repeats 001-003 (a menu's
   border and shadow, a primary button's fill), delete it. Override only
   what differs.

See also CONTRIBUTING.md, *Adding a feature without touching shared
files*.

## 6. Gallery

Made with a throwaway CDP helper on the `scripts/board_shots.py` demo data
(plus three triage items); light and dark. Desktop shots are 1x, `chips`,
`menu-move`, `toast` and the phone shots 2x. All under
`docs/design/shots/gallery/`.

| Surface | Light | Dark |
|---|---|---|
| Board, 1440 | [board-1440-light](shots/gallery/board-1440-light.png) | [board-1440-dark](shots/gallery/board-1440-dark.png) |
| Header, 1024 | [header-1024-light](shots/gallery/header-1024-light.png) | [header-1024-dark](shots/gallery/header-1024-dark.png) |
| Header, 1440 | [header-1440-light](shots/gallery/header-1440-light.png) | [header-1440-dark](shots/gallery/header-1440-dark.png) |
| Header on /squads, 1440 | [header-squads-1440-light](shots/gallery/header-squads-1440-light.png) | [header-squads-1440-dark](shots/gallery/header-squads-1440-dark.png) |
| Cards and lanes (states: needs you, blocked, escalation, running, failed) | [cards-1440-light](shots/gallery/cards-1440-light.png) | [cards-1440-dark](shots/gallery/cards-1440-dark.png) |
| Chips (priority, status, tags, count) | [chips-light](shots/gallery/chips-light.png) | [chips-dark](shots/gallery/chips-dark.png) |
| Detail sheet | [sheet-1440-light](shots/gallery/sheet-1440-light.png) | [sheet-1440-dark](shots/gallery/sheet-1440-dark.png) |
| Dialog: New task with the template prompt | [dialog-create-1440-light](shots/gallery/dialog-create-1440-light.png) | [dialog-create-1440-dark](shots/gallery/dialog-create-1440-dark.png) |
| Menu: Move | [menu-move-light](shots/gallery/menu-move-light.png) | [menu-move-dark](shots/gallery/menu-move-dark.png) |
| Toast | [toast-light](shots/gallery/toast-light.png) | [toast-dark](shots/gallery/toast-dark.png) |
| Floating toolbar: bulk edit | [bulk-bar-1440-light](shots/gallery/bulk-bar-1440-light.png) | [bulk-bar-1440-dark](shots/gallery/bulk-bar-1440-dark.png) |
| Phone board (crowded row: Triage has new items) | [phone-board-light](shots/gallery/phone-board-light.png) | [phone-board-dark](shots/gallery/phone-board-dark.png) |
| Phone Filters disclosure | [phone-filters-light](shots/gallery/phone-filters-light.png) | [phone-filters-dark](shots/gallery/phone-filters-dark.png) |
| Phone: Shortcuts dialog | [phone-shortcuts-light](shots/gallery/phone-shortcuts-light.png) | [phone-shortcuts-dark](shots/gallery/phone-shortcuts-dark.png) |
| Phone: Ask the PM dialog | [phone-ask-light](shots/gallery/phone-ask-light.png) | [phone-ask-dark](shots/gallery/phone-ask-dark.png) |
