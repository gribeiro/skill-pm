section: Added
- Settings > Models offers "Codex (the codex program)": a model run by the codex program, with no API key, an optional model id, and the full-access sentence shown above Save (`static/settings-model-codex.js`).
- "Find Codex's models" in the model form lists what `pm model discover codex` lists (new, registered, name taken, can't register, yours but not in the catalog) and registers the new ones after a confirm (`POST /api/model-discover/codex`, `.../register`).
- Test on a Codex model checks the codex program, its version, the login and Codex's catalog, as `pm model test` does, instead of an HTTP call.
- A device logged in over the network can't start the codex program or make a model run one: finding and registering Codex's models, and adding, changing or testing a model that runs the codex program or a command, stay on this computer (403), and the page doesn't offer them there.
