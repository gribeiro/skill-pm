## json-api.routes

225 | `GET /api/theme-names` | `{key, projects: {name: id\|null}}`: every project's own theme (its `board.theme-name` pref; null: it follows the board's theme), in one answer; the board asks for it when the project picker is first used, so a switch has the project's theme at hand |
