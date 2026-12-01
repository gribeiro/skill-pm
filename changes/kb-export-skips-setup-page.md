section: Fixed
- `pm kb export --format import` leaves pm's own setup page out (even
  when named), so imported into another project it no longer arrives as
  an ordinary page holding the first project's repository, test command
  and home; it says so ("left out pm's own setup page (setup): ...", on
  stderr, after "wrote FILE", and `left_out` in `--json`). `pm kb import`
  skips a page holding pm's facts block with a note, so a file written
  before this can't bring one in either; the other project gets its own
  page from `pm kb setup`. The Markdown export still has it
  (`kb_setup.is_setup_page`).
