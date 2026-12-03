## models-and-api-keys.commands

10 | `pm model list [--enabled\|--disabled]` / `pm model show NAME` | the registry: provider, model id, base URL, whether a key is stored (and its last 4 characters), who uses it |

20 | `pm model add NAME --provider anthropic\|openai\|openai-compatible\|command --model-id ID [--base-url URL] [--api-key-env VAR] [--runner CMD] [--option K=V ...] [--host-alias HOST=NAME ...] [--preset openai\|ollama\|lmstudio\|codex] [--disabled]` | register a model; a preset fills the provider and base URL (`--preset codex` needs no model id); `--host-alias codex=gpt-5-codex` names it in a host's sub-agent tool (`claude-code`, `codex`, `antigravity`) |

30 | `pm model update NAME [same flags] [--unset-option K ...]` | change a model; `--option` merges into its options, `--host-alias HOST=NAME` into its host names (`HOST=` removes one) |

40 | `pm model enable NAME` / `pm model disable NAME` | turn a model on or off (disabling one in use is refused) |

50 | `pm model remove NAME` | delete a model and its stored key (refused while a project or squad uses it) |

60 | `pm model set-key NAME` / `pm model clear-key NAME` | store an API key, read from stdin when piped (`pbpaste \| pm model set-key gpt`) or a hidden prompt; delete it |

70 | `pm model test NAME` | check it works: `GET {base_url}/models` with the key (5 s timeout), says whether the model id is listed; exits 1 on failure |

## models-and-api-keys.notes

10 - Presets: `openai` = provider `openai`, `https://api.openai.com/v1`, `--api-key-env OPENAI_API_KEY`; `ollama` = `openai-compatible`, `http://localhost:11434/v1`; `lmstudio` = `openai-compatible`, `http://localhost:1234/v1`. A local (loopback) server is tested without a key. `opus`, `sonnet` and `haiku` run through Claude Code's Agent tool (runner `agent`) and need no key.

15 - Preset `codex`: provider `openai`, runner `codex`, `options.sandbox` `none` (the worker runs with no Codex sandbox, with your full file and network access, so it can commit) and, with `--model-id`, `--host-alias codex=<model id>`. No key: `codex exec` uses its own login.

20 - **Where keys live.** On macOS, in your login Keychain: a generic password with service `claude-pm` and account = the model name (see it in Keychain Access, or `security find-generic-password -s claude-pm -a NAME`). Elsewhere, or with `PM_SECRETS=file`, or when `PM_DB` points at a non-default database, in `secrets.json` next to the database (`~/.skillpm/secrets.json` by default; `pm home migrate` copies it with its mode), mode 0600, in plain text protected by file permissions; `pm` warns if its permissions are too open. `PM_SECRETS=keychain` forces the Keychain. The database holds only whether a key is stored and its last 4 characters.

30 - **Removing a key:** `pm model clear-key NAME`, or `pm model remove NAME` (removes the model too). By hand: `security delete-generic-password -s claude-pm -a NAME`, or delete the entry from `secrets.json`.

40 - An env var named with `--api-key-env` wins over the stored key when it is set. Keys are write-only: no command, API response, event or log shows one, only `has_key` and the last 4 characters. On macOS the key reaches `security` on its stdin (`security -i`), never on a command line.
