// PM local board: whether the Activity feed shows as a rail next to the lanes
// on wide screens (>= 1280 px; below that it is always a drawer, closed at
// start). Shown by default. Hidden, the html element carries
// .activity-rail-hidden and css/370-activity-rail.css turns the rail back
// into the drawer the Activity button opens (feed.js), so the lanes get the
// width. setActivityRail() is how Settings > Board changes it; the choice is
// the global pref "board.activity-rail" (prefs.js: the same in every
// browser, cached for the first paint) and follows other tabs and browsers.
import { feature, ui } from "/core.js";
import { getPref, onPref, setPref } from "/prefs.js";

var KEY = "board.activity-rail";
var CLASS = "activity-rail-hidden";

function load() { return getPref(KEY, true) !== false; }

function apply(shown) {
  document.documentElement.classList.toggle(CLASS, !shown);
}

var shownNow = load();
apply(shownNow); // before the first render: no rail flashing in and out

export function activityRailShown() { return shownNow; }

export function setActivityRail(shown) {
  shown = !!shown;
  setPref(KEY, shown);
  shownNow = shown;
  apply(shown);
}

function bindRail() {
  onPref(KEY, function (v) {
    if ((v !== false) === shownNow) return;
    shownNow = v !== false;
    apply(shownNow);
    if (ui.render) ui.render(); // Settings > Board's switch
  });
}

feature({ name: "activity-rail", order: 371, bind: bindRail });
