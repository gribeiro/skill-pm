section: Fixed
- Board: the running chip on a card fits one line at 1024 px and wider.
  It reads "Run 1, just started", then "Run 1, 12m" (it read "Running,
  run 1, under a minute" on two lines); the pulsing dot and the chip's
  title ("Run 1 is running; it started ...") say it is running, and the
  card's description for screen readers keeps the whole sentence
  (`static/runs.js`, docs/design/pass-2.md "Run chip wording").
