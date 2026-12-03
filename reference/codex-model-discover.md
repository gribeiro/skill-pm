## models-and-api-keys.commands

75 | `pm model discover codex [--register] [--all] [--json]` | the models the installed Codex CLI lists (`codex debug models`, runs no model; else `--bundled`) against the registry: new, registered, taken, yours not in it; `--register` (PM or user) adds the new ones on runner `codex`, never changing a model |

## models-and-api-keys.notes

18 - A model `pm model discover codex --register` added has `options.discovered` (`from`, `codex`, `at`, `display_name`, `verified`); `pm model list`, `show` and Settings > Models say "unverified: from Codex's catalog, no run yet" until a `pm worker launch` run on it exits 0.

19 - `pm model test NAME` for a `codex` model with a model id adds `catalog: model id ID in Codex's catalog` or `not in Codex's catalog` (`Codex did not give a model list` when neither `codex debug models` nor `--bundled` answers).
