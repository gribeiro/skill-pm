// PM local board: routing between /, /squads and /squad/<name>.

import { showNotice } from "/api.js";
import { refresh, switchProject } from "/poll.js";
import { ALL, enc, needsProject, state, ui } from "/state.js";

// ------------------------------------------------------------ routing

export function parseRoute() {
  var path = window.location.pathname;
  if (/^\/squads\/?$/.test(path)) return { view: "squads", squad: ALL };
  var m = /^\/squad\/([^\/]+)\/?$/.exec(path);
  if (m) {
    var name;
    try { name = decodeURIComponent(m[1]); } catch (e) { name = m[1]; }
    return { view: "board", squad: name };
  }
  return { view: "board", squad: ALL };
}

export function routeUrl(view, squad) {
  var path = view === "squads" ? "/squads" : squad !== ALL ? "/squad/" + enc(squad) : "/";
  return path + (state.project ? "?project=" + enc(state.project) : "");
}

export function syncUrl() {
  var url = routeUrl(state.view, state.squad);
  if (url !== window.location.pathname + window.location.search) {
    try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
  }
}

// Apply the URL's view; refetch when the task set it needs changed.
export function applyRoute() {
  var r = parseRoute();
  var squadChanged = r.squad !== state.squad;
  state.view = r.view;
  state.squad = r.squad;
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
    refresh().catch(function (err) { showNotice("Couldn't load tasks: " + err.message); });
  }
}

export function go(url) {
  try { history.pushState(null, "", url); } catch (e) { window.location.assign(url); return; }
  applyRoute();
  window.scrollTo(0, 0);
}

// Called once at startup: the view and ?project= from the URL.
export function initRoute() {
  var r = parseRoute();
  state.view = r.view;
  state.squad = r.squad;
  var m = /[?&]project=([^&]*)/.exec(window.location.search);
  if (m) {
    try { state.urlProject = decodeURIComponent(m[1].replace(/\+/g, " ")); } catch (e) { /* ignore */ }
  }
}
