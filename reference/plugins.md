## plugins.commands

10 | `pm hooks add PATH` / `pm hooks list` / `pm hooks remove PATH` | with the built-in `hooks-bridge` plugin enabled: pin, list or drop a Claude-Code-style `hooks.json` whose commands run on events, merges and run starts; `add` and `remove` are yours (refused under an agent marker) |

20 | `pm plugin add PATH [--link] [--enable] [--replace]` | install a plugin directory as a user plugin (copied, or symlinked with `--link`) |

30 | `pm plugin disable NAME [--this-project]` | stop a plugin (and the plugins that require it) from mounting |

40 | `pm plugin doctor [--log]` | mount the enabled plugins and report load errors, missing dependencies and conflicts; exit 1 if any |

50 | `pm plugin enable NAME [--origin builtin\|user\|project]` | trust and enable a plugin (and what it requires), pinned to its files' digest |

60 | `pm plugin info NAME [--origin O]` | one plugin: manifest, enable record, settings, last error |

70 | `pm plugin list [--all]` | installed plugins: version, origin, enabled, status, what they provide |

80 | `pm plugin remove NAME` | disable and delete a user plugin |

## plugins.notes

10 - Plugins live in `<pm home>/plugins/<name>/` (user), `pmtool/plugins/builtin/` (shipped with pm, e.g. `hooks-bridge`) or a repo's `.pm/plugins/` (never enabled just by being there). Which ones run is kept in the reserved prefs `plugins.enabled` / `plugins.disabled`, which `pm prefs` and `PUT /api/prefs` refuse to write (403). A plugin whose files change after it was enabled stops mounting until it is enabled again.

20 - **Vetoes.** A plugin's `before_merge` hook can refuse `pm merge` (`pm: error: merge refused by plugin NAME: reason`, exit 2, nothing merged and no tests run) and `pm squad integrate`; in a batch the refused task is dropped with `reason: "plugin_veto"` and the rest go on. A `before_run_start` hook can refuse `pm run start` and `pm worker launch`. `--force` does not skip a veto; `pm --no-plugins` does. Each refusal is logged as a `plugin_veto` event (on the task) and shows in the Activity feed.

30 - **Failures never break pm.** A plugin that fails to import or mount is skipped (`pm plugin list` shows `failed` and why); a hook that raises or times out is logged in `<pm home>/plugins/plugins.log` and as a `plugin_error` event, and the command carries on. With no plugin enabled pm builds no plugin kernel, imports no plugin code and pays one pref read per command.

40 - Event hooks see committed events after the command's output is written (`pm`) or after the board's API response is sent (`pm serve`, which also picks up enable/disable changes within 2 seconds).
