# The terminal app's colours

`pm tui` draws with the web board's palette: each colour means what it
means on the board (`docs/spikes/tui-design-mockups.md` section 2), and
its hue is the board's token for that meaning, read from the
`light-dark()` pairs in `pmtool/static/app.css` `:root` at start-up
(`pmtool/tui_palette.py`), so the hues are typed in one place.

| Style word | Meaning | Board token |
|---|---|---|
| `you` | needs you, review | `--you` |
| `danger` | blocked, P0, failed | `--blocked` |
| `warn` | P1, escalation | `--p1` |
| `focus` | in progress | `--focus` |
| `done` | done, the progress bar | `--accent` |
| `live` | a run open, running | `--live` |
| `accent` | the tab and lane you are on, keys, focused borders | `--accent` |
| `selected` | the selected row's bar | `--accent` |
| `dim` | secondary text (P2, ages, meta) | `--muted` |
| `line`, `shade` | quiet borders and rules; what lies under a sheet | `--border` |

## Which board mode

The terminal's background is never painted, so the colours depend on it:

- on a **dark** terminal, the board's dark-mode values;
- on a **light** terminal, its light-mode values;
- when the app cannot tell, a mix of the two chosen to read on both (about
  3.5:1 on white and on black, where the light and dark sets keep 4.5:1
  on theirs; borders 3:1). `tests/test_tui_palette.py` checks these floors
  with the WCAG maths of `scripts/contrast_check.py`.

How it learns the background, first answer wins: `PM_TUI_BACKGROUND=light`
or `dark`; `COLORFGBG` (set by rxvt, Konsole and others); else it asks the
terminal (OSC 11, followed by a device attributes request so a terminal
that does not answer costs no wait; at most 0.2 s). It asks only when the
terminal has 256 colours or more.

## Colour depth

Decided in one place, `tui_frame.decide_depth`:

- **true colour** when `COLORTERM` is `truecolor` or `24bit` and curses can
  redefine colours: the board's exact hues. The app redefines exactly the
  xterm colours the 256-colour depth would use, so a terminal that says it
  can and does not still shows the nearest colour, and puts the terminal's
  colours back when it quits (`oc`, or OSC 104 for each one);
- **256 colours**: the nearest xterm colour (16-255, never the 16 the
  terminal themes) that keeps the contrast;
- otherwise the terminal's **8 basic colours**, as before (`TERM=xterm`).
  There, `accent`, `line`, `selected` and `shade` draw as their attributes
  (bold, plain), so the app looks as it always did.

`PM_TUI_COLOURS=true|256|8|none` asks for a depth (never above what the
terminal can do).

## Turning colour off

`NO_COLOR=1 pm tui` (any value, even empty) draws no colour: bold, dim,
reverse video and underline stay, and the marks (`○ ▶ ◆ ✖ ✓ ◉ ●`) carry
the meaning. `PM_TUI_COLOURS=none` does the same.

## Looking at it

`scripts/tui_shots.py OUT_DIR` (run with a temp `PM_HOME`) renders every
screen of the demo project at each depth over a dark and a light terminal
and screenshots it with headless Chrome, for judging colour by eye.
