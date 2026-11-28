# QA Sprint 15: board themes, gallery, Mode vs Theme, Simple view Ask button

QA task: `qa-s15-themes` (parent `qa-sprint-15`). Branch `pm/qa-s15-themes`
from `main`; no product file changed.

**Main tested: `72e1335`** (Merge pm/theme-shots-qa; theme-mechanism
2f881d0, theme-picker b097f92, themes-well-known f1f700b, themes-original
2b83b22, simple-view-ask-button f9e28a5, fixes-s14 d9ba4f0, leftovers-s15
421ba0d, leftovers-s15-b e3a28f7, leftovers-s15-c 210959e). Tested on
2026-11-28 in headless Chrome over CDP.

Result: **the theme done definitions hold, except one: sprint health
colours.** All 22 themes (the default plus 21 files: 10 well-known, 10
original, the Harbor sample) pass `scripts/contrast_check.py` in both modes
(742 checks each, 0 failed), show no horizontal scroll on the board or on
Settings > Board at 390, 1024 and 1440 px in Light, Dark and System (OS
light and dark), apply every colour token, font, corner and shadow their
file sets (bundled fonts loaded), pass the page's computed text contrast in
the pinned modes at all three widths, and paint their first frame in the
picked theme and mode on a reload (66 reloads, app.js held back). The
product's own sweep (`scripts/theme_audit.py`, theme-shots-qa) was run
once: **0 failed** over 44 theme x mode combinations and 23 scenes at 1440
(146,519 measurements), 3 warnings (disabled "Mark all read" under 3:1 in
Catppuccin, Everforest, Tokyo Night light: WCAG exempts disabled controls),
the same as theme-shots-qa reported. The gallery (one card per theme in its
real colours, fits at every width), try-before-you-pick, picking (click,
Enter, Space), persistence across reloads, the choice following to another
tab, the radiogroup's keyboard and AX tree, the Mode vs Theme wording in
the UI and the READMEs, the Simple view Ask the PM button and the five
Sprint 14 board bugs all pass.

Bugs filed: **one P0**, `qa-bug-sprint-health-colours-not-told-apart`
(themes-well-known's done definition names sprint health among the colours
that must tell apart; the check has no health group, and Gruvbox's "On
track" and "At risk" badges are the very same colours), and **four P2s**:
`qa-bug-gallery-esc-ignored-for-a-hover-preview`,
`qa-bug-direction-md-calls-mode-switch-theme-swit`,
`qa-bug-cmdk-click-show-requests-does-nothing` and
`qa-bug-cmdk-no-go-to-board-off-the-board` (the last two older than Sprint
15, found on the way).

`tests/qa/test_board_themes_s15.py`: **34 tests, OK, 5 expected failures**
(one per bug), about 350 s, one Chrome.

## How it was tested

- New module `tests/qa/test_board_themes_s15.py`, helpers
  `scripts/qa/s15_board_lib.py` (on `s14_board_lib.Harness`, so on
  `board_pages_qa.Harness`, `s12_pages_lib`, `s13_board_lib`):
  - a temp `PM_DB`, `PM_HOME`, `HOME` and `PM_SECRETS=file`, with a guard
    that refuses `~/.servicepm` and `~/.claude/pm` for every path it sets;
    the in-process `BoardServer` on **a free port** (never 8765; not
    Sprint 14's fixed 8937, which the tidy worker's runs use);
  - **one** headless Chrome for the whole module, started with
    `--use-mock-keychain --password-store=basic` (with a temp HOME a plain
    macOS Chrome hangs on its first navigation waiting on a login
    keychain), closed at exit by the harness and by an `atexit` hook (its
    process group);
  - the seed is Sprint 14's (`seed_s14`: demo with milestones, fleet with
    40 sprints, dups, the hello and qa-panels plugins);
  - themes and modes are switched **in the page** (`data-theme-name`,
    `data-theme`, the OS scheme by CDP), not by a reload per theme
    (`chrome-sweep-cost`); only the first-paint check reloads, once per
    theme and mode;
  - what a theme should look like comes from its file (`expected()`: the
    file's tokens over the default's, `pmtool.themes`), never from the
    page or the API.
- Modes: **Light** on an OS in dark, **Dark** on an OS in light, **System**
  on an OS in light and in dark.
- The product's own sweep, `scripts/theme_audit.py` (theme-shots-qa: every
  theme in both modes, 23 scenes at 1440 px, computed colours), was run
  once and compared: `python3 scripts/qa/s15_board_lib.py audit OUT.json
  --keep-home` (temp PM_HOME/PM_DB/PM_SECRETS; the real HOME only because
  the product's Chrome has no mock-keychain flag). This QA adds what it
  does not check: 390 and 1024 px, the pinned modes, the first paint per
  theme, fonts/corners/shadows as the file says, sprint health and danger
  colours, the gallery's behaviour, wording and the AX tree.
- `python3 scripts/qa/s15_board_lib.py contrast`: `scripts/contrast_check.py`
  over every theme.
- Screenshots: a temp dir on a normal run; `s15_board_lib.py tests --shots
  DIR` then `s15_board_lib.py copy DIR` for the committed set in
  `docs/qa/shots/sprint-15/themes/`.
- The only writes to the real store are this task's `pm task add` bugs,
  comments and kb outcomes, through `pm`.

Shots below are in `docs/qa/shots/sprint-15/themes/` (21 files, 1.5 MB).

## Delivered tasks (board parts)

| Task | Result | How (test) |
| --- | --- | --- |
| theme-mechanism | **pass** | a theme separate from the mode: every theme in Light, Dark and System, the mode switch on top of it (`EveryThemeInChrome` sweeps: each colour token computed as the file's light or dark value for the mode in force); saved per device and as the shared default `board.theme-name` (`Gallery.test_click_picks_and_survives_a_reload`); no flash on reload for **every** theme in the three modes (`test_no_flash_on_reload_every_theme_and_mode`: first paint has the theme, `color-scheme` and the file's `--bg`, with app.js held back; it stays after the modules run); fonts, corners and shadows are tokens (body, header, lane and card titles, card meta, card and strip corners and shadows as the file says); one file per theme, discovered (22 listed by `GET /api/themes`, none left out as broken); contrast check over every theme in both modes; plugins cannot ship a theme (docs/plugins/authoring.md says so) |
| theme-picker | **pass**; P2 `qa-bug-gallery-esc-ignored-for-a-hover-preview` | gallery in Settings > Board: 22 cards, each mini-board in its theme's own colours (page, card, lane, logo, P0/P1/P2, in progress, review, button) for the mode in force, its corners, name, credit, description; fits with no horizontal scroll at 390, 1024, 1440 in the four modes; the current one marked (In use, `aria-checked`); arrow keys, Home, End, ArrowDown by a row, Enter and Space pick; mode buttons next to it; command menu "Theme: next / previous / show all themes" and "Theme: NAME" once typed; a pick survives a reload with no flash; the choice follows to another tab (and a preview does not). Shots: `s15-gallery-1440-light.png`, `s15-gallery-1440-dark.png`, `s15-gallery-390-light.png`, `s15-gallery-trying-nord-1440-light.png`, `s15-cmdk-theme-rows-1440-dark.png` |
| themes-well-known | **fail** (done definition): P0 `qa-bug-sprint-health-colours-not-told-apart` | the ten (Nord, Dracula, Solarized, Gruvbox, Catppuccin, Tokyo Night, One Dark, Monokai, Rosé Pine, Everforest) each one file, light and dark, credited in the manifest and README_AGENTS.md's Theme credits; contrast check 0 failed; lanes, P0/P1/P2 and danger apart (Delta E >= 15) in the files and as rendered. **Sprint health is not**: the check has no health group; Gruvbox On track = At risk (Delta E 0, both modes). Shot: `s15-theme-gruvbox-1024-dark.png`, `s15-theme-dracula-390-dark.png` |
| themes-original | **pass** (Gloaming's health pair under 15 is in the P0 above) | ten original themes (Cyanotype, Fizz, Floe, Foolscap, Gloaming, Greenbar, Kiln, Meringue, Pinstripe, Sightline), author ServicePM, a description each, their own fonts / corners / shadows applied; Sightline meets AAA for text (lowest fg/muted pair 10.4:1); bundled fonts (Fizz, Greenbar, Sightline) load; no network fonts (the contract). Shots: `s15-theme-greenbar-1440-dark.png`, `s15-theme-foolscap-1440-light.png`, `s15-theme-sightline-390-light.png`, `s15-theme-fizz-1024-light.png` |
| theme-shots-qa | **pass** (its sweep re-run once) | `scripts/theme_audit.py` over all 22 themes x light/dark x 23 scenes at 1440: 0 failed, 3 warnings (disabled controls), matching its report; the contact sheet `docs/design/shots/themes/board-desk.jpg` exists; README.md documents choosing a theme and README_AGENTS.md adding one. Its unverified part (the audit at 390 for half the themes) is covered here for the board: the same in-page audit at 390, 1024 and 1440 in the pinned modes, 0 findings |
| simple-view-ask-button | **pass** | Simple view on, default and Greenbar, light and dark: at 1024 and 1440 "Ask the PM" in the header row (inside the row, 24 px or more, no horizontal scroll), a click opens the Ask the PM box and Escape puts focus back on it; at 390 no header button, the floating button shows and opens the box (focus back on it); Simple view off: `#ask-head` is `display: none`. Keyboard: Tab reaches it, Enter opens, role button, name "Ask the PM...", `aria-keyshortcuts` c, focus ring. Shots: `s15-simple-ask-*-{1440,1024,390}-*.png` |
| leftovers-s15 / leftovers-s15-2 | **pass** | (1) Shift+V and V in Simple view open next to a visible control, Escape leaves focus on a shown control; (2) PM decision: the purple edge on needs-you cards stays in Simple view (3 px, `--you`), the owner chip is hidden; (3) README_AGENTS.md has one "Anywhere" bullet, none saying C opens New task; (4) the QA test README path is the tidy worker's |
| leftovers-s15-b-4 | **pass** (items 2 and 4 by reading the code; 1, focus back on the Ask button after the Requests panel, not checked; 3 is test speed, not re-timed) | "1 request needs you" singular in requests.js; 660-simple-view.css's top comment lists the Ask the PM button |
| leftovers-s15-c-4 | **pass** (1); (3) is the tidy worker's; (4) not re-measured (fonts load per card on screen, by design) | squads.js has the singular |
| fixes-s14: qa-bug-simple-view-commands-open-hidden-panels | **pass** (with Enter); P2 `qa-bug-cmdk-click-show-requests-does-nothing` (a click on the row, Simple view on or off) | in Simple view "Show requests to the PM" + Enter opens the Requests panel under the header's right end; "Show Activity" is not offered (PM decision). Shots: `s15-s14fix-requests-command-simple-1440-light.png`, `s15-bug-cmdk-click-requests-1440-light.png` |
| fixes-s14: qa-bug-simple-view-popovers-lose-focus | **pass** | Display (Shift+V) and Views (V) not at the corner; Escape leaves focus on a shown control |
| fixes-s14: qa-bug-simple-view-keeps-owner-stripe | **pass by PM decision** | the edge stays (it marks needs-you, not the owner); nothing else of the owner shows |
| fixes-s14: qa-bug-combobox-reclick-same-point-no-select | **pass** | demo and fleet, 30 % and 50 %: Escape then a click on the same point reopens with the text selected |
| fixes-s14: qa-bug-cmdk-enter-runs-recent-not-top-match | **pass** | after "Use compact cards", typing "Order by title" highlights it first and Enter orders by title (cards stay compact) |

## The points of the brief

| Point | Result | Test |
| --- | --- | --- |
| 22 themes x Light (OS dark) / Dark (OS light) / System (OS light, OS dark) x 390 / 1024 / 1440, board: no horizontal scroll (page, body, no shown element past the edge) | pass (88 theme x mode looks per width) | `EveryThemeInChrome.test_board_every_theme_and_mode_at_{390,1024,1440}` |
| the same on Settings > Board (the gallery) | pass | `test_settings_board_every_theme_and_mode_at_each_width`, `Gallery.test_cards_show_each_themes_real_colours_and_fit_every_width` |
| contrast: `scripts/contrast_check.py` | pass: 22 x 742 checks, 0 failed | `ThemeFiles.test_contrast_check_passes_every_theme_in_both_modes` |
| contrast computed in the page | pass: theme_audit.py 0 failed at 1440 (System, 23 scenes); this QA's in-page audit of the board at 390, 1024, 1440 in Light (OS dark) and Dark (OS light): 0 findings | `test_page_text_contrast_in_the_pinned_modes` |
| status colours apart: five lanes, P0/P1/P2, danger | pass (Delta E >= 15 in the files, and as computed in the page, every theme and mode) | `test_lane_priority_and_danger_colours_tell_apart`, the sweeps' `status` |
| status colours apart: sprint health | **fail**, P0 | `test_sprint_health_colours_tell_apart` (expected failure) |
| no flash on reload | pass: 22 themes x System (OS dark), Light (OS dark), Dark (OS light) | `test_no_flash_on_reload_every_theme_and_mode` |
| fonts, radius, shadows as each file says | pass (every theme and mode: body, header h1, lane and card titles, card meta font; card and sprint strip corners and shadows; bundled fonts loaded) | the sweeps' `look` |
| gallery: preview (hover, arrow keys) | pass | `test_hover_tries_a_theme_and_moving_off_puts_it_back`, `test_keyboard_only_arrows_try_enter_and_space_pick` |
| gallery: cancel restores: moving off, Esc with focus on a card, a link away, Back, reload, a command | pass | the two above, `test_navigating_away_or_reloading_puts_the_saved_theme_back` |
| gallery: Esc during a hover preview (focus not in the gallery) | **fail**, P2 | `test_escape_ends_a_hover_preview` (expected failure); shot `s15-bug-gallery-esc-hover-1440-light.png` |
| apply persists across reload | pass (attribute, `pm-theme-name`, pref `board.theme-name`, "In use") | `test_click_picks_and_survives_a_reload` |
| the choice follows to another tab (theme and mode; a preview does not) | pass | `test_the_choice_follows_to_another_tab` |
| Settings group names: Mode is a group, Theme a radiogroup | pass: AX `group "Mode"` (System / Light / Dark with pressed state), `radiogroup "Theme"` with 22 radios named after the themes, one checked; the header's `group "Mode"` | `test_radiogroup_ax_tree` |
| command menu wording | pass: "Mode: Light / Dark" (group Mode, the mode in use left out), "Theme: next / previous / show all themes", "Theme: Nord" once typed, no "Theme: Dark"; Theme: next applies and saves; Mode: Dark keeps the theme; show all themes focuses the theme in use | `CommandMenuWording.test_mode_and_theme_rows` |
| README.md / README_AGENTS.md / docs/design/themes.md wording | pass | `test_readmes_and_themes_doc_say_mode_and_theme` |
| docs/design/direction.md wording | **fail**, P2 ("theme switch" 8 times) | `test_direction_md_says_mode_switch` (expected failure) |
| keyboard only: Tab into the group lands on the checked card, arrows move (no pick), Enter / Space pick, Tab leaves in one step | pass | `test_keyboard_only_arrows_try_enter_and_space_pick` |
| Simple view: Ask the PM in the header at 1024 / 1440, floating at 390 | pass | `SimpleViewAsk` |
| Sprint 14 board bugs fixed in Sprint 15 | pass (5 of 5; one by PM decision) | `Sprint14Fixes` |

## Bugs

| Slug | Priority | Task | What | Test |
| --- | --- | --- | --- | --- |
| qa-bug-sprint-health-colours-not-told-apart | P0 | themes-well-known (done definition), themes-original | the colour-difference check has no sprint health group; Gruvbox "On track" and "At risk" badges are identical (Delta E 0, both modes); Gloaming 12.6 / 14.8 | `ThemeFiles.test_sprint_health_colours_tell_apart` |
| qa-bug-gallery-esc-ignored-for-a-hover-preview | P2 | theme-picker | the line says "Esc goes back to ..." during a hover preview, but Esc only works with focus in the gallery | `Gallery.test_escape_ends_a_hover_preview` |
| qa-bug-direction-md-calls-mode-switch-theme-swit | P2 | theme-mechanism / theme-picker (wording) | docs/design/direction.md says "theme switch" for the mode switch (8 places) | `ThemeFiles.test_direction_md_says_mode_switch` |
| qa-bug-cmdk-click-show-requests-does-nothing | P2 | fixes-s14 (command menu; older) | a click on "Show requests to the PM" opens and closes the panel at once; Enter works | `Sprint14Fixes.test_requests_command_by_click` |
| qa-bug-cmdk-no-go-to-board-off-the-board | P2 | command menu (older) | no "Go to Board" on Settings, Inbox, ...; typing it runs "Go to Inbox" | `CommandMenuWording.test_go_to_board_from_the_gallery` |

## Rows for tests/qa/README.md and docs/qa/checklist.md (for the report worker)

- tests/qa/README.md: `test_board_themes_s15.py` | Sprint 15 board: 22
  themes x Light/Dark/System x 390/1024/1440 (overflow, tokens, fonts,
  corners, shadows, status colours, page contrast, first paint), the theme
  gallery and try-before-you-pick, Mode vs Theme wording and AX tree,
  Simple view Ask the PM, Sprint 14 board re-tests | `python3
  scripts/qa/s15_board_lib.py tests` (one Chrome, about 6 minutes; temp
  HOME/PM_HOME/PM_DB, free port) | helpers `scripts/qa/s15_board_lib.py`.
- docs/qa/checklist.md (board, themes): every theme in the **pinned**
  modes, not only System (the product's audit emulates the OS only);
  measure after the colour transitions end (`document.getAnimations()`),
  or a switch reads a mix of two themes; check the gallery's Esc with
  focus outside the gallery; check sprint health colours with the status
  groups; with a temp HOME start Chrome with `--use-mock-keychain`.
