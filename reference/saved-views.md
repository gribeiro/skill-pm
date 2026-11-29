## saved-views.commands

10 | `pm view list` | the project's saved views in the board's order, each with its filters (`*`: a favourite) |

20 | `pm view show NAME` | one saved view (by name or `#id`) and its definition |

30 | `pm view add NAME --definition JSON` | save a view from a script, e.g. `'{"owner": ["you"], "pri": ["P0"]}'` (keys: `views.VIEW_KEYS` in `pmtool/views.py`) |

40 | `pm view delete NAME` | delete a saved view (and its favourite) |

## saved-views.notes

10 - Views are saved on the board (see [What it shows](#what-it-shows)) and stored in the `views` table; the built-in views (All tasks, Needs me, Running now, Recently done) are part of the board, not stored, and their names can't be used.
