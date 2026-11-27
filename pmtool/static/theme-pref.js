// PM local board: the theme's shared default. The theme itself stays per
// device (theme.js keeps this browser's pick in localStorage, applied before
// the first paint); each pick is also saved as the global pref "board.theme"
// (prefs.js), which a browser with no pick of its own follows, so a new
// browser opens in the theme you chose last. A device's first visit also
// offers its existing pick as that default when none is saved yet.
import { feature } from "/core.js";
import { getPref, onPref, prefsReady, setPref } from "/prefs.js";

export var THEME_PREF = "board.theme";

function bindThemePref() {
  var T = window.pmTheme;
  if (!T) return;
  document.addEventListener("pm-theme-choice", function (e) { setPref(THEME_PREF, e.detail); });
  onPref(THEME_PREF, function (v) { T.shared(v); });
  prefsReady().then(function () {
    var mine = T.own(), saved = getPref(THEME_PREF, null);
    if (mine && saved === null) setPref(THEME_PREF, mine);
    else T.shared(saved);
  });
}

feature({ name: "theme-pref", order: 6, bind: bindThemePref });
