// PM local board: routing between /, /squads, /squad/<name>,
// /settings[/<section>] (settings.js; state.section is the section),
// /triage (triage.js) and the pages features add with pageRoute() (e.g.
// /inbox, inbox.js).

import { showNotice } from "/api.js";
import { refresh, switchProject } from "/poll.js";
import { ALL, enc, needsProject, state, ui } from "/state.js";

// ------------------------------------------------------------ routing

// location.pathname with leading slashes collapsed: a page opened at
// //?project=x has the path "//", and history.replaceState() rejects a
// "//..." URL (it reads as another host), so URLs are rebuilt from this.
export function pagePath() {
  return window.location.pathname.replace(/^\/{2,}/, "/");
}

// A feature's own page: pageRoute("inbox", "/inbox") makes that path the
// view "inbox" (state.view). Called at module load, before initRoute(). The
// server serves index.html there because it finds the same call in the
// module (board_assets.page_routes()).
// Plugin pages (plugin-pages.js) come and go at run time: dropPageRoute()
// forgets one, pageView() names the view a path is taken by (or null).
var PAGES = {};
export function pageRoute(view, path) { PAGES[view] = path; }
export function dropPageRoute(view) { delete PAGES[view]; }
export function pageView(path) {
  for (var v in PAGES) if (PAGES[v] === path) return v;
  return null;
}

export function parseRoute() {
  var path = pagePath();
  for (var v in PAGES) if (path.replace(/\/$/, "") === PAGES[v]) return { view: v, squad: ALL };
  if (/^\/squads\/?$/.test(path)) return { view: "squads", squad: ALL };
  if (/^\/triage\/?$/.test(path)) return { view: "triage", squad: ALL };
  var s = /^\/settings(?:\/([a-z]+))?\/?$/.exec(path);
  if (s) return { view: "settings", squad: ALL, section: s[1] || "" };
  var m = /^\/squad\/([^\/]+)\/?$/.exec(path);
  if (m) {
    var name;
    try { name = decodeURIComponent(m[1]); } catch (e) { name = m[1]; }
    return { view: "board", squad: name };
  }
  return { view: "board", squad: ALL };
}

// The URL of a view, as in-page navigation leaves it: board views carry the
// active search/quick filters (filter.js registers ui.withFilters, so core
// doesn't import filter.js); /squads never does, as its filter row is hidden.
export function routeUrl(view, squad) {
  var path = PAGES[view] ? PAGES[view] : view === "squads" ? "/squads" : view === "triage" ? "/triage" : view === "settings" ? "/settings" + (state.section ? "/" + state.section : "")
           : squad !== ALL ? "/squad/" + enc(squad) : "/";
  var search = state.project ? "?project=" + enc(state.project) : "";
  if (view === "board" && ui.withFilters) search = ui.withFilters(search);
  return path + search;
}

export function syncUrl() {
  var url = routeUrl(state.view, state.squad);
  if (url !== window.location.pathname + window.location.search) {
    try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
  }
}

function setRoute(r) {
  state.view = r.view;
  state.squad = r.squad;
  state.section = r.section || "";
  // The shared HTML can paint before the modules and the first poll. Its
  // board-only shell stays hidden until the router has selected the board.
  document.documentElement.toggleAttribute("data-board-route", r.view === "board");
}

// Apply the URL's view; refetch when the task set it needs changed.
export function applyRoute() {
  var r = parseRoute();
  var squadChanged = r.squad !== state.squad;
  setRoute(r);
  state.squadMissing = null;
  var projectChanged = false;
  if (needsProject() && state.project === ALL && state.projects.length) {
    switchProject(state.projects[0].name, false);
    projectChanged = true;
  }
  if (state.ready) ui.renderProjectPicker();
  ui.renderSquadPicker();
  ui.render();
  if (state.ready && (squadChanged || projectChanged)) {
    state.gen++;
    state.tasks = [];
    ui.render();
    refresh().catch(function (err) { showNotice(err.network ? err.message : "Couldn't load tasks: " + err.message); });
  }
}

export function go(url) {
  try { history.pushState(null, "", url); } catch (e) { window.location.assign(url); return; }
  applyRoute();
  window.scrollTo(0, 0);
}

// Called once at startup: the view and ?project= from the URL.
export function initRoute() {
  setRoute(parseRoute());
  var m = /[?&]project=([^&]*)/.exec(window.location.search);
  if (m) {
    try { state.urlProject = decodeURIComponent(m[1].replace(/\+/g, " ")); } catch (e) { /* ignore */ }
  }
}
