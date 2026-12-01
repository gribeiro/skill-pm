## preferences.commands

35 | `pm -p NAME prefs set board.theme-name ID` | give project NAME its own theme (an id from `GET /api/themes`, or `default`); the board shows it whenever NAME is open; an unknown id is refused with the list of themes |

45 | `pm -p NAME prefs unset board.theme-name` | project NAME follows the board's theme again |

## settings.list

35 - **Theme per project:** Settings > Board's gallery has "A pick applies to": This project (NAME) or All projects, each with its theme, and "Use the board's theme". Order: the project's pick, this device's, the shared default ([docs/design/themes.md](docs/design/themes.md)).
