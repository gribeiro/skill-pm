## settings.list

55 - **Codex in Settings > Models:** "Codex (the codex program)" adds a model run by the codex program: no API key, an optional model id, the full-access sentence above Save. "Find Codex's models" lists what `pm model discover codex` lists and registers the new ones after a confirm.

## json-api.routes

1032 | `POST /api/model-discover/codex` | `{all?}`: `pm model discover codex --json` plus `summary` and each model's `text`; runs `codex debug models` through the agent guard with its timeout (never `codex exec`), one at a time (409); no codex or no list: `error`; this computer only |

1034 | `POST /api/model-discover/codex/register` | `{names}`: registers those still new in Codex's catalog (runner codex, sandbox none, unverified), never changing a model; the same answer with `registered`; 400 with `field`; this computer only |

## models-and-api-keys.notes

95 - **From a device on the network** (`pm serve --lan`): a model that runs the codex program or a command (an OpenAI model with no runner runs codex) can't be added, changed or made, nor `options.sandbox` or `options.command` changed, nor a Codex model tested: 403, `lan_rules.LOOPBACK_ONLY_WHEN`. `GET /api/models` says `this_computer`.
