## squad-commands.commands

85 | `pm squad grant SQUAD web [--revoke]` | only you, at a terminal (agents refused as for `pm plugin enable`): allow a squad the tool its type asks for (`needs: web`); its launch and resume then add WebFetch and WebSearch; without it they refuse. A tool the type doesn't ask for adds nothing |

216.5 | `pm squad type accept NAME [--digest D] [--withdraw]` | only you, at a terminal: print a type that isn't built in, whole, with its origin, path and digest, and accept that exact file for the project; a changed file needs it again. `--digest`: refuse unless it is that one. `build` can't be accepted |

## preferences.notes

15 - Keys under `squads.` (the squad types you accepted, `squads.accepted.<type>`, and the tools granted to a squad, `squads.grants.<squad>`) are refused to `pm prefs set|unset` and `PUT /api/prefs` for everyone: only `pm squad type accept` and `pm squad grant` write them.

## json-api.routes

254.5 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `type.acceptance`, `type.grants` | `acceptance`: `{state, digest, accepted_digest}`, state `built in`, `accepted`, `not accepted` or `changed`; `grants`: `{needed, granted, missing, adds}` (the tools the type asks for, those you granted the squad, those missing, what the launch adds) |
