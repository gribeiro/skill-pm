section: Fixed
- Settings > Data (`GET /api/home`) on a board started with `pm serve
  --ensure` no longer says "Set by PM_DB or PM_HOME in the server's
  environment." when the user set neither: the launcher gives its server
  `PM_DB` and now also records what the user's environment held
  (`PM_SERVE_LAUNCH_ENV`), and the page describes that, so data still in
  `~/.servicepm` is offered the move and data in `~/.skillpm` says "In the
  SkillPM home." A `PM_DB` or `PM_HOME` the user did set is still reported,
  by the board and by `pm home status`.
