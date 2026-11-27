// PM local board: whether the Activity feed shows as a rail next to the lanes
// on wide screens (>= 1280 px; below that it is always a drawer, closed at
// start). Shown by default. Hidden, the html element carries
// .activity-rail-hidden and css/370-activity-rail.css turns the rail back
// into the drawer the Activity button opens (feed.js), so the lanes get the
// width. setActivityRail() is how Settings > Board changes it; the choice is
// kept in localStorage (in memory when storage is blocked) and follows
// other tabs.
import { feature } from "/core.js";

var KEY = "pm-local-board:activity-rail";
var CLASS = "activity-rail-hidden";
var memory = true; // used when localStorage throws

function load() {
  try { return window.localStorage.getItem(KEY) !== "hidden"; } catch (e) { return memory; }
}

function apply(shown) {
  document.documentElement.classList.toggle(CLASS, !shown);
}

var shownNow = load();
apply(shownNow); // before the first render: no rail flashing in and out

export function activityRailShown() { return shownNow; }

export function setActivityRail(shown) {
  shown = !!shown;
  memory = shown;
  try {
    if (shown) window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, "hidden");
  } catch (e) { /* blocked storage: keep it in memory */ }
  shownNow = shown;
  apply(shown);
}

function bindRail() {
  window.addEventListener("storage", function (e) {
    if ((e.key === KEY || e.key === null) && load() !== shownNow) {
      shownNow = load();
      apply(shownNow);
    }
  });
}

feature({ name: "activity-rail", order: 371, bind: bindRail });
