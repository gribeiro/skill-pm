# Terminal app

Run `pm tui` from your project folder, or use `pm -p PROJECT tui` to
select a project by name. The app needs an interactive Unix terminal and
Python with curses. It reads and writes the same local store as the web
board, whether or not `pm serve` is running. The terminal app is yours to
open and its actions are recorded as yours. Calls from agents are refused.

## Keyboard walkthrough

- **Board (`b`).** Use Left and Right to switch lanes and Up and Down to
  select a card. Press Enter to read its task sheet and Esc to return.
  The Board shows one lane at 80 columns and several side by side when
  wide. In Needs you, use `[` and `]` to change question, choose with
  `1`–`9` or write with `e`, then press Enter to send. Press `y` if the app
  asks you to confirm a merge or drop. Use `s` for the sprint picker and
  `p` for projects. Use `/` to filter, `c` to comment, `S`, `P`, and
  `A` to edit status, priority, and owner, or `<` and `>` to move a card.
- **Ask the PM (`a`).** Press `n` from any screen to start a request.
  Type it and press Enter to send. Ctrl+O adds a line and Esc leaves the
  box and keeps the draft. Use `[` and `]` to browse requests. Use `1`–`4`
  or `o` to answer a follow-up, `R` to retry a failed request, or `z` to
  drop untouched tasks it filed.
- **Roadmap (`r`).** Use Left and Right to switch states, Up and Down to
  select a goal, and Enter to read it. For a proposed goal, press `p`
  then `y` to approve it. Press `u` to take back approval, `m` to move a
  goal or `x` to remove it. Use `v` to read the vision and `d` to read
  the product-owner dialogue. The approval lets the PM plan the goal.
- **Help and exit.** Press `?` for the keys page, Esc to return, and `q`
  from a main screen to quit. The bottom row lists keys for the current
  screen or prompt.

## Recorded keyboard round

Each file shows a real PTY session. The same keys opened the task sheet,
sent “Which lane needs my review?” and approved “Ship the terminal guide”.
A fresh temporary store was used for each run. Its assistant was disabled,
so Ask recorded a request for the PM without starting an agent. Screen
text comes from the terminal's output, with trailing spaces removed.
The captures omit styling. The terminal stream was checked for colour
in each colour run and for default foregrounds in each monochrome run.

| Terminal | 256 colours | `NO_COLOR=1` |
| --- | --- | --- |
| 80 × 24 | [Screen text](tui-proof/80x24-colour.txt) | [Screen text](tui-proof/80x24-mono.txt) |
| 160 × 45 | [Screen text](tui-proof/160x45-colour.txt) | [Screen text](tui-proof/160x45-mono.txt) |

A separate PTY check opened one terminal with the board server stopped,
then started a loopback board server and opened a second terminal.
During a real `pm merge` on a throwaway repository, the first terminal
sent a request while the merge held its lock and the second saw it.
Both terminals saw the task move to Done after the merge, and both quit
with exit status 0. The merge acquired its lock with both terminals open
and released it while they were still open. A separate regression test
holds an exclusive SQLite writer lock across a refresh and verifies that
the terminal keeps its last state and reads the next commit.

## Other tools

Use the web board to create tasks, edit their full details, manage
squads, browse Insights or the knowledge base, and configure Settings
and saved jobs. Use `pm inbox` for notifications such as snoozed items.
The terminal app covers the Board, Ask the PM and Roadmap.

## Over SSH

Give the remote process a terminal and run pm where the store lives.

```sh
ssh -t HOST 'cd /path/to/project && pm tui'
```

If the remote shell cannot find pm, use the path to the installed
executable. The remote host needs a terminfo entry for your terminal
type. If colour looks wrong, see the overrides below.

## Colours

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

### Which board mode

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

### Colour depth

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

### Turning colour off

`NO_COLOR=1 pm tui` (any value, even empty) draws no colour: bold, dim,
reverse video and underline stay, and the marks (`○ ▶ ◆ ✖ ✓ ◉ ●`) carry
the meaning. `PM_TUI_COLOURS=none` does the same.

### Looking at it

`scripts/tui_shots.py OUT_DIR` (run with a temp `PM_HOME`) renders every
screen of the demo project at each depth over a dark and a light terminal
and screenshots it with headless Chrome, for judging colour by eye.
