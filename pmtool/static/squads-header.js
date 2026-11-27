// PM local board: the /squads overview shows every sprint's tasks (it asks
// /api/squads without `sprint=`), so the header's Sprint picker and "Show
// closed" do nothing there. html.view-squads hides both
// (css/530-squads-header.css), as /inbox, /triage and /settings do; set at
// load from the path, so the first paint has the right header, and after
// each render, which follows every route change (route.js applyRoute).
import { feature, state } from "/core.js";

if (/^\/+squads\/?$/.test(window.location.pathname)) document.documentElement.classList.add("view-squads");

function markView() {
  document.documentElement.classList.toggle("view-squads", state.view === "squads");
}

feature({ name: "squads-header", order: 530, bind: markView, render: markView });
