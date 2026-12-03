section: Changed
- `pm tui` draws in the web board's palette: true colour where the terminal says so
  and can, else the nearest of 256 colours, else the 8 basic colours as before. The
  hues come from the board's tokens for the terminal's background (it asks the
  terminal, or reads `PM_TUI_BACKGROUND` or `COLORFGBG`), the tab and lane you are on,
  the selected row, keys and focused borders take the board's accent, other borders
  and secondary text are quieter, and what lies under a sheet greys out.
  `NO_COLOR=1` still turns colour off; `PM_TUI_COLOURS` picks a depth (docs/tui.md).
