# Board themes

A theme restyles the whole board: its colours (in a light and a dark
version), and optionally its fonts, corner radii, type scale and shadows.
It is **one file**, `pmtool/static/themes/<id>.css`, that sets design tokens.
Nothing lists the themes: the page links every file, `GET /api/themes` lists
them, the gallery in Settings > Board gets a card and the command menu a
"Theme: <name>" entry for each, and the tests and the contrast check find them on their own. Adding a theme never
edits a shared file.

The theme is separate from the **mode** (the header's System / Light / Dark
switch): every theme has both versions, and the switch picks one on top of
the chosen theme. The current look is the **default theme** (id `default`,
named "SkillPM"); it lives in `app.css` and the feature stylesheets, and
has no theme file.

Contents: [Add a theme](#add-a-theme) · [Tokens](#tokens) ·
[Fonts](#fonts) · [Check a theme](#check-a-theme) ·
[How it works](#how-it-works) (for the theme picker) ·
[Plugins](#plugins) · [Notes for theme authors](#notes-for-theme-authors)

## Add a theme

1. Pick an id: 2-32 characters of `a-z`, `0-9` and `-`, starting with a
   letter, not `default`, not already a file in `pmtool/static/themes/`.
2. Copy `pmtool/static/themes/harbor.css` (the sample theme) to
   `pmtool/static/themes/<id>.css`, change the manifest and the selector's
   id, and set your tokens.
3. Run `scripts/theme_check.py <id>` (below) until it says `theme check: ok`.
4. Look at it: `PM_SHOTS_DIR=<dir> scripts/theme_check.py <id>` keeps the
   layout sweep's screenshots; switch to it on a board in Settings > Board
   (the theme gallery), from the command menu ("Theme: <name>") or with
   `pm prefs set --global board.theme-name <id>`.

That is all: `tests/test_themes.py` and `scripts/contrast_check.py` check
every theme file without being told about it.

### The file

```css
/* theme
   id: harbor
   name: Harbor
   author: SkillPM
   licence: SkillPM (original)
   credit: https://example.org/where-the-palette-comes-from
   description: Slate neutrals, a deep teal accent, serif headings and
     rounder corners.
*/
:root[data-theme-name="harbor"] {
  --bg: light-dark(#f1f4f7, #10161e);
  /* ... every required token, then any optional ones ... */
}
```

A theme file holds exactly: the manifest comment (first thing in the file),
**one** `:root[data-theme-name="<id>"] { ... }` block of token declarations,
and optionally `@font-face` rules for bundled fonts. No other selectors, no
`!important`, no `@import`, no `url()` except a bundled font's `src`.
Themes are data, not CSS: they cannot restyle a component, only the tokens
every component already uses. That is what keeps them safe to add in
parallel and keeps the layout tests meaningful.

### The manifest

`key: value` lines in the `/* theme ... */` comment; a line indented
further than the fields continues the previous value, even when it starts
with a word and a colon (a URL, "note: ..."), so write URLs bare.

| Field | Required | What |
|---|---|---|
| `id` | yes | the file name without `.css` |
| `name` | yes | shown in the gallery and the command menu ("Theme: Harbor"); unique, Title Case, one or two words |
| `author` | yes | who made this theme file (for original themes in this repo: `SkillPM`) |
| `licence` | yes | the licence of the palette (and of bundled fonts, if any), e.g. `MIT`, `OFL-1.1`; original themes: `SkillPM (original)` |
| `description` | yes | one sentence, plain words: the look, not adjectives about quality |
| `credit` | no | for a well-known palette: its name, author and URL ("Nord by Arctic Ice Studio, https://www.nordtheme.com"); for bundled fonts: the font's name and source |

There are no hand-written preview colours: `GET /api/themes` derives them
from the tokens (`preview` below), so they cannot drift.

## Tokens

All values in the theme block replace the default theme's. Anything not in
this section is fixed: a theme that sets it fails the check.

### Required: the 24 colour tokens

Each is a `light-dark(#rrggbb, #rrggbb)` pair (six-digit hex, light first):
every theme has a light and a dark version, and the contrast check reads
the hex values. The semantic roles (`--surface`, `--text-muted`,
`--status-progress`, `--needs-you`, ...) are aliases of these and follow
them; a theme does not set roles.

| Token | Role | Must pass |
|---|---|---|
| `--bg` | page | - |
| `--lane` | sunken: lanes, kbd, hover rows, supervisor card | - |
| `--lane-drop` | a lane under a dragged card | focus ring 3:1 |
| `--card` | raised: cards, strips, sheet, menus, dialogs | - |
| `--fg` | text | 4.5:1 on bg, card, lane, accent-soft and every soft fill |
| `--muted` | secondary text | 4.5:1 on bg, card, lane, accent-soft |
| `--line` | decorative dividers, tracks, the backlog segment | - |
| `--border` | component boundaries: cards, inputs, chips, badges | 3:1 on bg, card, lane |
| `--accent` | actions, links, current view, done, the logo tile | 4.5:1 on bg, card, lane, accent-soft |
| `--accent-fg` | text and the logo's S on an accent fill | 4.5:1 on accent |
| `--accent-soft` | selected rows, project chip, label tone 0 | - |
| `--focus` | the focus ring; in progress | 3:1 on every surface |
| `--p0` `--p1` `--p2` | priority badges and chart marks | 4.5:1 on card; tell apart |
| `--blocked` | blocked lane, badge, sprint-bar stripes | 4.5:1 on card, lane, bg, error-soft |
| `--you` / `--you-soft` | needs you; review | you 4.5:1 on card and you-soft; card text 4.5:1 on you |
| `--error` / `--error-soft` | errors, failed runs, notices | 4.5:1 on error-soft and card |
| `--live` | live dot, running | 4.5:1 on card and lane |
| `--warn` | reconnecting, stopped | 4.5:1 on bg and card |
| `--progress-soft` | in-progress badge fill | focus text 4.5:1 on it |
| `--amber-soft` | rework and amber badge fill | p1 text 4.5:1 on it |

The full list of pairs is what `scripts/contrast_check.py` prints (its
`PAIRS`, the `/* contrast: ... */` comments in the feature stylesheets, and
`CONTRACT_PAIRS`); every one of them is checked for every theme. `--p0`,
`--blocked` and `--error` may be the same colour (they are in the default),
and so may `--p2` and `--muted`, and `--p1` and `--warn`.

### Optional

| Tokens | Default | Allowed values |
|---|---|---|
| `--font-body` | system UI stack | a font stack ending in a generic family (`sans-serif`, `serif`, `monospace`, `system-ui`, `ui-sans-serif`, `ui-serif`, `ui-monospace`, `ui-rounded`, ...) |
| `--font-mono` | ui-monospace stack | same; counts, ages and stats use it with `tabular-nums`, so keep it monospaced |
| `--font-heading` | unset: headings inherit `--font-body` | same; applies to `h1`-`h3`: the brand name, lane, strip and sheet titles, section labels and card titles |
| `--font-figures` | `--font-body` | same; counts, ages, stats and percentages, with `tabular-nums` (mono is kept for slugs, branches, commands and keys) |
| `--radius-xs` | 2 px (legend swatches) | 0-4 px |
| `--radius-sm` | 4 px (badges, menu rows, kbd) | 0-8 px |
| `--radius-md` | 6 px (controls, cards; `--radius` aliases it) | 0-12 px |
| `--radius-lg` | 8 px (lanes, strips, dialogs) | 0-16 px |
| `--radius-xl` | 12 px (reserved) | 0-24 px |
| `--radius-pill` | 999 px (filter chips, counts, status pills, FAB) | 0-999 px |
| `--text-3xs` | 10 px (chart axis counts) | 10-11 px |
| `--text-2xs` | 11 px | 11-12 px |
| `--text-xs` | 12 px (meta text: never under 12) | 12-13 px |
| `--text-sm` | 13 px | 12-14 px |
| `--text-md` | 14 px | 13-15 px |
| `--text-lg` | 16 px (inputs on phones: never under 16, or iOS zooms) | 16-17 px |
| `--text-xl` | 18 px | 17-19 px |
| `--text-2xl` | 20 px | 19-22 px |
| `--leading` | 1.45 | 1.3-1.6 |
| `--leading-tight` | 1.25 | 1.15-1.35 |
| `--tracking-tight` | -0.01em | -0.02em-0em |
| `--tracking-caps` | 0.06em (kept for themes; no label is upper-cased since [pass 2](pass-2.md)) | 0em-0.1em |
| `--label-caps` | `normal`: section labels in sentence case | `normal` or `all-small-caps`; never uppercase (Chrome spells an upper-cased label out as its accessible name) |
| `--label-tracking` | 0em (section labels) | 0em-0.1em; give small caps 0.04-0.08em |
| `--weight-regular` `--weight-medium` `--weight-semibold` `--weight-bold` | 400 500 600 700 | 300-500, 400-600, 500-700, 600-800 |
| `--shadow-1` `--shadow-2` `--shadow-3` `--shadow-4` | elevation 1-4 (direction.md, Elevation) | box-shadow lists whose colours use `light-dark()` (dark surfaces need deeper shadows), or `none` for a flat theme |
| `--sheet-shadow` | the side sheet's shadow | same |
| `--selection` | accent at 22 % | any colour; keep it translucent (it sits under text) |
| `--backdrop` | dialog scrim | any colour; keep it translucent |
| `--surface-hover` | lane/card mix | any colour; between `--lane` and `--card` |

The bounds are the "safe to change" range: inside them the layout sweeps
pass with the default fonts and with a wide monospace body font (measured).
`--font-*` has no numeric bound, which is why the layout sweep (below) is
part of the check: a wide display font can push the header to two rows.

### Fixed (a theme may not set these)

Spacing (`--space-*`), control heights (`--control-h*`, the 24/40/44 px
targets), `--border-width`, `--focus-ring` and `--focus-offset`, z-index
(`--z-*`), motion (`--dur-*`, `--ease-*`, `--t`), the role aliases, the
icons, and the state rings of `css/670-theme-tokens.css` (`--ring-added`,
`--ring-added-from`, `--ring-soft`, `--ring-knockout`, `--bar-current-w`).
Tests pin them: the 44 px touch targets, the header on one row, the search
row's lines, the lane-width arithmetic, the focus ring's 3:1.

## Fonts

A theme may use system font stacks (no file, no cost) or fonts bundled in
the repo under a free licence (SIL OFL 1.1, Apache 2.0, MIT, or similar).
The page's CSP is `default-src 'self'`: **no network requests**, so no
Google Fonts or other CDN; a remote URL would simply not load.

To bundle a font:

1. Subset it to Latin (plus the punctuation the board uses: arrows `→`,
   ellipsis `…`, middle dot `·`, en dash) and convert it to WOFF2, e.g. with
   `pyftsubset Font.ttf --unicodes="U+0000-00FF,U+2013-2014,U+2018-201D,U+2026,U+2190-2193,U+00B7" --flavor=woff2`.
2. Save it as `pmtool/static/themes/fonts/<id>-<name>.woff2` (the theme id
   first, so two themes never collide) and the font's licence as
   `pmtool/static/themes/fonts/<id>-LICENSE.txt` (or `<id>-OFL.txt`); put
   the font's name and source in the manifest's `credit`.
3. Declare it in the theme file, and name it in a token, ending the stack in
   a system fallback with similar metrics:

```css
@font-face {
  font-family: "Harbor Serif";
  src: url("/themes/fonts/harbor-serif.woff2") format("woff2");
  font-weight: 400 700;   /* a variable font: one file for every weight */
  font-display: swap;
}
:root[data-theme-name="harbor"] {
  --font-heading: "Harbor Serif", ui-serif, Georgia, serif;
  ...
}
```

Size limits (the check enforces them): **100 KB per file, 250 KB per
theme**. Prefer one variable file, or at most two static weights (regular
and semibold); the board's weights are 400, 500, 600 and 700. Why the
limit: a font is fetched on the first page load while its theme is in
use (a font declared by a theme that is not in use is never fetched), and
again after it changes (the server answers later loads with 304 Not
Modified; `pmtool/static_cache.py`). `font-display:
swap` shows the fallback for the few milliseconds a local fetch takes;
pick a fallback with similar width so nothing reflows visibly.

## Check a theme

One command runs everything for one theme:

```sh
scripts/theme_check.py <id>
```

It runs, in order:

1. the contract (`pmtool/themes.py` `problems()`): manifest, required and
   allowed tokens, the bounds above, bundled fonts and their licence;
2. `scripts/contrast_check.py --theme <id>`: every contrast pair, the focus
   ring on every surface, and the status colours' difference, in both modes;
3. the Chrome layout sweeps, with
   `PM_THEME=<id> PM_BROWSER_TESTS=1 python3 scripts/run_tests.py test_theme_layout ...`:
   `tests/test_theme_layout.py` (no horizontal overflow on Board, Squads,
   Inbox, Insights, Triage and Settings at 390 to 1600 px, the header on one
   row from 641 px, 44 px header and card targets on touch screens, the
   search row's line count), plus the existing header, search-row, tag,
   phone, Simple view, Ask button, plugin-link and Knowledge page sweeps
   listed in `LAYOUT_SWEEPS` in `scripts/theme_check.py`;

4. `scripts/theme_audit.py --theme <id>`: the theme's real pages in both
   modes (board, hover, task sheet, peek, bulk bar, command menu,
   shortcuts, toast, Ask the PM, Simple view, each Settings section, Inbox,
   Triage, Insights, Squads, the Knowledge page and an entry, a plugin
   page), measured from computed styles: every visible text against the
   background really behind it (4.5:1, large text 3:1, placeholders
   4.5:1; disabled controls under 3:1 are warnings, as WCAG exempts them), the focus ring of each kind of
   focusable drawn and 3:1 against its surroundings, chart marks and the
   logo 3:1, pressed / selected / current states different from their
   siblings. The contrast check reads token pairs; this reads what is on
   screen, where tokens mix (a soft fill under translucent text, a hover
   row, a state that two equal tokens would hide).

`--no-browser` skips steps 3 and 4, `--no-pages` step 4; `--all` checks
every theme, each in its own processes, `--jobs N` at a time (a theme's
Chrome checks take about 15 minutes); `PM_SHOTS_DIR=<dir>` keeps the
screenshots. To see every theme side by side: `scripts/board_shots.py
--out <dir> --themes all` (each theme in both modes at 390 and 1440 px on
the board, task sheet, Settings, Inbox and Insights, plus one contact
sheet per page kind and size). The board at 1440 px in every theme and mode, on the demo story:
[shots/themes/board-desk.jpg](shots/themes/board-desk.jpg) (`--story --themes all
--pages board --sheet-format jpeg`, reduced to 1100 px wide; the script writes
full-size images). `PM_THEME=<id>` works with any
Chrome test that uses the page driver in `tests/test_board_leftovers_3.py`
(`tests/theme_env.py` sets the pick before each page's first paint), so
`PM_THEME=<id> PM_BROWSER_TESTS=1 python3 scripts/run_tests.py <module>`
runs any other Chrome check in your theme.

### What the contrast check requires, and how a failure reads

- **Text** 4.5:1 and **boundaries and indicators** 3:1 (WCAG 2.x), for
  every pair the page uses, in both modes.
- **The focus ring** 3:1 on every surface it lands on: bg, card, lane,
  accent-soft, lane-drop, you-soft, error-soft, progress-soft.
- **Text on the accent and status fills**: accent-fg on accent, card on
  you, fg on every soft fill, the status colour on its own soft fill.
- **Status colours tell apart**: within each group, every two colours differ
  by at least `MIN_DELTA_E` = 15 (CIEDE2000): in progress / review / blocked
  / done / backlog (`--focus`, `--you`, `--blocked`, `--accent`,
  `--border`), the priorities (`--p0`, `--p1`, `--p2`), the squad states
  (`--live`, `--warn`, `--error`) and the sprint health badge's On track /
  At risk / Off track (`--accent`, `--p1`, `--blocked`). About 2 is a just-noticeable difference
  side by side; these are small marks (8 px swatches, 11 px badges, chart
  bars) read apart from each other, so the floor is well above that. The
  default theme's closest pair (in progress and review) is 19.6. Colour is
  never the only signal on the board (lanes, badges and charts all have
  words or patterns), so this is about speed of reading, not access.

A failure names the theme, the mode, the tokens and the value:

```
FAIL harbor     dark  --muted         on --lane          4.12:1 (min 4.5)   lane names and counts
FAIL harbor     light --focus         vs --you           ΔE 14.0 (min 15)   statuses: in progress, review, ...
FAIL themes/harbor.css: --text-md: must be 13-15px (got '16px')
```

## How it works

For the theme picker and anyone touching the mechanism.

**Attributes on `<html>`.** `data-theme` is the mode (`light`, `dark`, or
absent for System) and is unchanged. `data-theme-name="<id>"` is the theme;
absent means the default theme. A theme's block is scoped to
`:root[data-theme-name="<id>"]` (specificity 0,2,0), so it wins over every
`:root` token block whatever the file order, and only the chosen one
applies.

**Loading, before the first paint.** `board_assets.theme_stylesheets()`
adds a `<link rel="stylesheet">` for every theme file after the feature
stylesheets, so all of them are render-blocking CSS, and `theme.js` (a
classic script in `<head>`, before any stylesheet) sets
`data-theme-name` before the first paint. Switching is instant (no fetch),
and a reload never flashes the default theme (tests/test_themes.py,
`TestThemeInChrome`, checks the first paint with the modules held back, in
light, dark and System). Cost, measured: a theme file is 2-3 KB, so 20
themes add about 45-60 KB to about 300 KB of CSS in 66 files; the first
contentful paint on the demo board stayed at 116-126 ms (median of 10
loads, 1 vs 20 themes, within noise). Linking only the chosen theme would
save those bytes but needs the theme known before `<head>` is parsed (the
server cannot know a per-device pick) or a script-inserted stylesheet,
which risks a flash and makes every switch a fetch; not worth 50 KB on
localhost. Fonts are declared by every theme but fetched only for the one
in use, and in the gallery only for the cards that have been on screen
(`theme-gallery.js` leaves a bundled family out of a card's stack until
the card scrolls into view). Measured opening Settings > Board with the
cache off (median of 5): before, all 4 font files (108 KB) at every width,
settled in 560-670 ms; after, none at 390 px (414 ms), one (39 KB) at 768
and 1024 px (490-520 ms), two (73 KB) at 1440 px (590 ms).

**Saving the pick** (like the mode): this device's pick in localStorage
(`pm-theme-name`, written only by `theme.js`), and each pick also saved as
the global pref `board.theme-name` (`theme-name.js`, through `prefs.js`),
which a browser with no pick of its own follows, before the first paint
from prefs.js's local copy, later when the pref changes in another browser.
The value is a theme id, or `default`. `pm prefs set --global
board.theme-name <id>` sets the shared default from the CLI, and refuses
an id that is not a listed theme (`themes.check_choice()`); the board's
own writes are not checked, so an old pick can still be offered as the
default.

**An unknown id** (a pick whose file was removed, or that breaks the
contract and so is not listed): the board shows the default theme once the
list arrives, without saving over the pick.

**`window.pmTheme`** (theme.js): `ownName()` this device's pick or null,
`currentName()` the id in effect, `chooseName(id)` apply and save (fires
`pm-theme-name-choice` on `document`), `sharedName(v)` the shared default,
`applyName(id)` apply without saving, `boardName()` the board's theme,
`project(p, id)` the project shown and its own pick (theme-name.js calls
it on a switch), `projectName()` that pick while it exists, `known(ids)`
the listed themes. Mode: `own()`, `current()`, `shared()` as before.

**`theme-name.js`** (feature order 670), for the picker to import:

| Export | What |
|---|---|
| `listThemes()` | Promise of the `GET /api/themes` rows (fetched once per page, when the gallery or the command menu first needs it, or at start when the theme in use has no stylesheet in `<head>`) |
| `knownThemes()` | those rows once they arrived, else `null` |
| `currentTheme()` | the id in effect (`"default"` for the default) |
| `chooseTheme(id, project)` | apply and save a pick: the project's own with a project (`null` clears it), else the board's |
| `boardTheme()`, `projectTheme(p)`, `shownProject()` | the board's theme; project `p`'s own (default: the one shown) or null; the project shown |
| `onThemeChange(fn)` | `fn(id)` after any change (here, another tab, another browser, a project switch); returns an unsubscribe function |
| `themeName(id)` | a theme's display name |
| `THEME_NAME_PREF`, `DEFAULT_THEME` | `"board.theme-name"`, `"default"` |

**The gallery** (`theme-gallery.js`, `theme-preview.js`,
`theme-commands.js`, `css/710-theme-gallery.css`; feature orders 710-712)
builds on these. Settings > Board shows one card per theme, drawn from
`preview` (below) as `light-dark()` custom properties on the card, so the
cards follow the mode; picking calls `chooseTheme()`. Resting on a card
tries the theme on the whole page with `pmTheme.applyName()` (never
saved); moving off the gallery, Esc, a navigation, Back, a hidden tab and
`pagehide` put the theme in use back, and a real change from elsewhere
(another tab or browser) ends the try. The command menu has "Theme: next",
"Theme: previous" and "Theme: show all themes", plus "Theme: <name>" per
theme once something is typed (group Theme); the mode rows are "Mode:
System / Light / Dark" (group Mode, in `cmdk.js`). Wording: **theme** is
always the named theme, **mode** light or dark.

**`GET /api/themes`** (`pmtool/routes/themes.py`, `pmtool/themes.py`
`listing()`): `{default: "default", attribute: "data-theme-name", themes:
[{id, name, author, licence, credit, description, fonts: [families],
preview: {light: {token: hex}, dark: {...}, style: {...}}}]}`, the default first, then by
name. `preview` has `bg lane card fg muted line border accent accent-fg
accent-soft focus you blocked live warn p0 p1 p2` with the default's values
filled in for any the theme does not set, and `preview.style`: the
`font-body` and `font-heading` stacks and `radius-md` and `radius-lg`
(`PREVIEW_STYLE`; the default's where the theme sets none, headings in the
body font without `--font-heading`). A picker draws its swatches or
mini-boards from these. A live preview of another theme on a card is not
possible with the token block scoped to `:root` (the roles are resolved on
`<html>`); preview by drawing with the `preview` colours, or by applying
the theme to the page (`pmTheme.applyName(id)`, then back) while the user
browses the gallery.

**Charts and the logo** take their colours from tokens: the Insights
charts and the sprint bar from CSS classes (`css/540-insights.css`,
`css/020-sprint.css`), the burn-up from the burnup plugin's stylesheet, the
header mark from `--accent` and `--accent-fg`. The favicon and the README
logo files (`scripts/logo.py`) stay in the default theme's colours.

**Tokens only.** `tests/test_themes.py` (`TestStylesheetsUseTokens`) holds
every stylesheet (app.css, `css/*.css`, the built-in plugins') to tokens: no
colour, font family, font size in px, corner radius or shadow written by
hand outside a custom property. A new feature that needs a new value adds a
token (CONTRIBUTING.md); if it is one a theme should reach, add it to
`pmtool/themes.py` (`OPTIONAL`, with bounds) and to this document.

## Theme per project

So you can tell at a glance which project is open, a project can have its
own theme. The **mode** (System, Light, Dark) stays one choice for the
whole board; only the **theme** can differ per project.

**Where it is kept.** A project's pick is the project pref
`board.theme-name` (the same key as the board's, in that project's layer
of `prefs.js`; no new store), so it is shared by every browser and tab,
and a change made elsewhere arrives with the poll's `pref_set` event. No
project pick means the project follows the board's theme, exactly as
before. A network device logged in with the passcode reads and writes it
like any other pref (`PUT /api/prefs` is not loopback-only).

**The order** (`theme.js`'s `loadName()`): the project's own pick, then
this device's pick, then the shared default, then the default theme. Under
All projects, and on a page with no project, there is no project pick.

**Before the first paint.** `theme.js` reads the project the board opens
on (`?project=`, else `board.last-project`) and that project's pick from
prefs.js's local copy (`pm-prefs`, keyed by project name), so a reload on
a project with its own theme paints that theme from the first frame. A
browser that has never shown the project has no copy yet: it paints the
board's theme and switches once, when the project's prefs arrive.
Applying the same id again writes nothing, so a poll that brings the same
value neither flickers nor ends a preview.

**A project switch** in the header applies the new project's theme at
once, in the same document, from the select's `change` event
(`theme-name.js`), before the new project's tasks arrive; every render
after that checks again. When the project picker is first pointed at,
touched, focused or typed in, the board asks once for every project's
pick (`GET /api/theme-names`, one answer; `prefs.js`'s `seedPref()` keeps
them in its local copy for the switch and the next first paint), so a
project not shown yet has its pick at hand (it asked for each project's
prefs at start before, up to 50 requests); the switch also asks the server for the new project's prefs again (a pick
changed elsewhere while another project was shown, whose `pref_set` the
poll for the shown project did not bring) and corrects a stale one. The
change is announced once, after that answer: "Theme: Nord, for project
NAME" (or "for all projects").

**A gone theme** (an id with no file, or a pick from a newer board) gives
way to the board's theme without an error: `theme.js` knows the listed
themes from the theme links in `<head>` at `DOMContentLoaded`, and from
`GET /api/themes` later. `pm prefs get board.theme-name` says so on a
second line.

**Renamed or removed projects.** The cache is keyed by the project's name.
`pm project rename` moves the project's prefs rows with it, and the board
follows the new name; when a page asks for the prefs of a project that no
longer exists (a 404), `prefs.js` drops that project's cached layer, so a
later project with the old name never inherits its theme.

**Entry points.**

- Settings > Board, above the theme gallery while a project is shown: "A
  pick applies to" with two radios, "This project (NAME)" and "All
  projects", each with the theme it has now on a second line ("No theme
  of its own" for a project without one), and "Use the board's theme",
  shown while the project has its own, which clears it. The choice starts
  on This project when the project has its own theme, else on All
  projects, and a poll never resets it. Try-before-you-pick works for
  both. Tab reaches the checked radio; the arrow keys move and choose,
  Space and Enter choose.
- The command menu (group Theme): "Theme for this project: show all
  themes" (the gallery, on This project), "Theme for this project: use the
  board's theme" while it has its own, and once something is typed
  "Theme for this project: NAME" per theme; the hint names the project.
  "Theme: next", "Theme: previous" and "Theme: NAME" change the theme you
  see: the project's own while it has one, else the board's.
- The command line: `pm -p NAME prefs set board.theme-name nord` sets it
  (an id that is not a listed theme is refused with the list of themes),
  `pm -p NAME prefs unset board.theme-name` clears it, and `pm prefs set
  --global board.theme-name nord` is the board's shared default.

## Plugins

A plugin cannot ship a theme. Plugin stylesheets (`provides.css`) are added
by the plugin's module after the page has loaded, so a plugin theme would
paint the default theme first and then switch (the flash this mechanism
exists to avoid), and the page would have to link a plugin's CSS before the
plugin's trust is checked. A theme is a single data file with no code:
contribute it to `pmtool/static/themes/` instead.

## Notes for theme authors

- **Well-known palettes**: use the palette's published colours for the
  roles they fit, then adjust what fails a check (usually `--muted`,
  `--border` and the status colours in the light version, which many editor
  palettes never had); say in `description` what was adjusted if it is
  visible. Credit the source in `credit` and give its licence (most are MIT).
  A palette with only a dark version needs a light one designed to match.
- **Status colours**: in progress (`--focus`), review (`--you`), blocked
  (`--blocked`), done (`--accent`) and backlog (`--border`) must stay
  distinguishable from each other, and blocked should read as the alarming
  one. `--focus` is also the focus ring: keep it a clear blue-ish or
  otherwise high-contrast colour that differs from the accent.
- **Soft fills** (`--accent-soft`, `--you-soft`, `--error-soft`,
  `--progress-soft`, `--amber-soft`, `--lane-drop`) are pale tints of their
  colour in light and low-chroma dark shades of it in dark, close to
  `--card` in lightness so text on them keeps its contrast.
- **Shadows**: in dark, shadows barely show; follow the default (black,
  deeper alphas) or use `none` and rely on `--border` and the surface steps.
- **Fonts change layout more than colours do**: run the full check, and look
  at the 390 px and 641-1023 px screenshots, where the header is tightest.
- **Ids and names are unique**: two workers adding themes in parallel only
  collide if they pick the same id or name; check `pmtool/static/themes/`
  on `main` first.
- No test, list or README edit is needed to add a theme; the changelog
  fragment (`changes/<task-slug>.md`) is the only other file.
