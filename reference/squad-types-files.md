## squad-commands.commands

215 | `pm squad type list` | the squad types: name, where from (`built-in`, `user`, `project`), built in or not, what it delivers, how it is reviewed, its description; a name whose file pm won't use is listed as broken, with the sentence saying why ([docs/squad-types.md](docs/squad-types.md)) |

216 | `pm squad type show NAME` | a squad type's whole file as pm read it, with its path and `sha256:` digest (fenced as reference data for agents); refused with the file's line when the file is broken |

217 | `pm squad type new NAME [--from TYPE] [--in-repo]` | copy a type's file byte for byte (default: NAME when built in, else `build`) to `<pm home>/templates/squads/` (or the repository's `.pm/templates/squads/`) to edit; never overwrites; may override a built-in by name |

## docs.list

96 - `docs/squad-types.md`: squad types for users: what a type is, the five built-in types, how to make your own with `pm squad type new`, the file format and its refusals, and what is not built yet.
