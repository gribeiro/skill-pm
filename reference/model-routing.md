## model-routing.commands

10 | `pm route SLUG [--host claude-code\|codex\|antigravity]` | which model the task runs on and why: the task model, each rule checked (match, no match and why, or skipped), the default; what `pm worker launch` would run and each host's sub-agent choice (this host's only when pm runs in one); the size, or a suggested one when it isn't set |

20 | `pm route rule list` | the project's rules in order, then the default |

30 | `pm route rule add --model M [--label L ...] [--priority P ...] [--size S ...] [--squad NAME ...] [--at N]` | add a rule (last, or at number N) |

40 | `pm route rule update N [--label ...] [--no-labels] [--priority ...] [--no-priorities] [--size ...] [--no-sizes] [--squad ...] [--no-squads] [--model M]` | change rule N; a condition flag replaces that condition, `--no-...` drops it |

50 | `pm route rule remove N` / `pm route rule move N --up\|--down\|--to K` | remove rule N (the later ones move up) / move it |

## model-routing.notes

10 - **Rules.** A rule has one or more conditions, all of which must hold: label (the task has any of the labels), priority, size, squad (its value is any of the given ones; each flag repeats, or `a,b`), and a model. A task with no size never matches a size condition. Rules are checked when written: values must be valid, squads must exist, the model must be registered and on, and a rule needs a condition (for every task, set the project's worker model instead); at most 50 per project. A rule whose model was removed or turned off later is skipped with a warning (`pm route`, `pm run start`, the board), never an error at launch. Editing rules is for you or the PM: workers, squad leads and the request assistant are refused (a PM-only command, see [Hosts and the PM role](#hosts-and-the-pm-role)). Events: `route_rule` `{action: add|update|remove|move, rule, model, conditions}`.

20 - **Size** is an explicit `S`, `M` or `L` you or the PM set (`pm task add|update --size`, `""` or `-` clears; the task sheet; bulk edit). When it isn't set, `pm route` suggests one from the detail's length, its sub-task count and the files it names, labelled as a suggestion: it never changes which model runs.

30 - **Where it takes effect.** `pm next --json` and every task of `pm task show --json` carry `routed_model`, `routed_by` (`task`, `rule`, `squad` or `project`) and `routed_rule` (the rule's number or null); `pm task show` also `routed_why` and `route_warnings`, and its text a `model:` line. `pm run start` defaults `--model` to the routed model and records `routed_model` and `routed_by` (`task`, `rule N`, `squad`, `project`) on the run next to the model used, so a run that used another model (the routed one wasn't available in the host) says so; `pm run list --json` shows both. `pm worker launch` uses the routed model and its runner unless `--model` names another. Squad leads' rules list each open task's routed model.

40 - **Hosts.** A registered model maps to a host's own sub-agent model through `options.host_alias` (`pm model update gpt --host-alias codex=gpt-5-codex`); a model with the `agent` runner is the Claude Code Agent tool's model of its id (`opus`, `sonnet`, `haiku`). A model with no mapping is "not available in this host": `pm route` says to use `pm worker launch` (when its runner can run it) or the fallback (the default's mapping, else the host's own model). Set the mapping in Settings > Models' form, "Name in each host" (Claude Code, Codex, Antigravity; every provider; each optional), or with `pm model add|update NAME --host-alias HOST=NAME` (repeatable; `HOST=` removes one; `--unset-option host_alias` drops them all). A name is 1-64 letters, digits, `.`, `_`, `:`, `-`, and one that looks like a secret is refused. The model list's "Sub-agent in" row and `pm model show`'s `sub-agent in:` line say which hosts run each model. Task templates take `size:` and `model:` too.
