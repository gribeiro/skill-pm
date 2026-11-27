// PM local board: the project the board opens on, kept as the global pref
// "board.last-project" (prefs.js), so every browser opens on the project you
// picked last. poll.js (a core module, which imports no feature) asks for it
// through ui.lastProject() and ui.rememberProject(); on a browser with no
// local copy yet, the first load waits for the prefs (ui.prefsReady, at
// most 1.5 s) before it picks a project.
import { feature } from "/core.js";
import { getPref, prefsReady, setPref } from "/prefs.js";

var KEY = "board.last-project";

function lastProject() {
  var v = getPref(KEY, null);
  return typeof v === "string" ? v : null;
}

function rememberProject(name) {
  if (lastProject() !== name) setPref(KEY, name);
}

feature({ name: "last-project", order: 7,
          ui: { lastProject: lastProject, rememberProject: rememberProject, prefsReady: prefsReady } });
