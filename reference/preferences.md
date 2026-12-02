## preferences.commands

10 | `pm prefs get [KEY] [--global] [--all]` | the project's prefs merged over the global ones, with where each comes from (`--global`: global only); pm's internal keys (`launch.*`) only with `--all` or by name |

20 | `pm prefs list [--global] [--all]` | the same list as `pm prefs get` with no key; `--all` adds pm's internal keys (`launch.*`, the launch claims) |

30 | `pm prefs set KEY VALUE [--global]` | set a project pref (`--global`: a global one); VALUE is JSON (`true`, `3`, `"x"`, `[1]`), other text is a string; `board.theme-name` takes only a listed theme's id or `default` |

40 | `pm prefs unset KEY [--global] [--force]` | delete a pref; a `launch.*` claim is kept while its holder is a confirmed live pm process (same host, pid and start time), for everyone; when `ps` gave no answer about it, only `--force` removes it |

## preferences.notes

10 - Agents can't write two families of keys: `hosts.*` (who is the PM: the user's choice, `pm pm set`) and `launch.*` (pm's own launch claims, written while a squad lead or worker starts; a launch's refusal and `pm recover` name the process holding a stuck one and how to stop it). `plugins.*` is refused for everyone ([Plugins](#plugins)).

20 - Prefs are board preferences, stored in the `prefs` table (see [Storage](#storage)). A key is 1–64 characters of `a-z`, `0-9`, `.`, `_` and `-` (namespace it, e.g. `board.density`); a value is at most 16 KiB of JSON. The board reads and writes them through `GET`/`PUT /api/prefs`.
