// PM local board: the projects the board shows, the one place that leaves
// out a project hidden from the board (projects.hidden; Settings > Projects
// on the board, settings-projects-hidden.js; pm project set --hidden).
// Hiding is display only: nothing about the project changes but this flag.
//   - poll.js keeps every project in state.allProjects and asks
//     ui.shownProjects() for state.projects, which the header's Project
//     picker (board.js, project-picker.js), the command menu's project
//     entries (cmdk.js reads that picker), Settings > Project's "Project to
//     change", last-project.js's pick and every module that adds up or lists
//     All projects (inbox, runs, requests, triage, transcripts) go by;
//   - under All projects poll.js also drops a hidden project's tasks
//     (ui.projectHidden), so the lanes and the Needs you strip go without
//     them, and feed.js its events; the server leaves them out of
//     GET /api/needs and of the Activity feed's first page (?hidden=0);
//   - a URL that names a hidden project (?project=NAME) still opens it: it
//     stays in state.projects while it is the project shown, and a line
//     says it is hidden, with a link to the Settings list;
//   - when every project is hidden, the board's empty page says so and links
//     to that list, so the user is never locked out.
// A hide or show this page saves goes through projectSaved(): the picker,
// the lists and the totals follow at once, without a reload.
import { $, ALL, el, feature, refresh, state, switchProject, syncUrl, ui } from "/core.js";
import { settingsUrl } from "/settings.js";

export var SECTION = "projects"; // Settings > Projects on the board

var kept = null;  // a hidden project opened by its URL, while it is shown
var mine = {};    // name -> {hidden, updated}: this page's saved writes
var line = null, emptyBox = null;

function byName(name) {
  var all = state.allProjects || [];
  for (var i = 0; i < all.length; i++) if (all[i].name === name) return all[i];
  return null;
}

// Whether `name` is hidden from the board (an unknown name is not).
export function projectHidden(name) {
  var p = byName(name);
  return !!(p && p.hidden);
}

// A list fetched before this page's own write is put right (the write's
// `updated` is newer), so a poll answer on its way never undoes a switch.
function settle(all) {
  all.forEach(function (p) {
    var m = mine[p.name];
    if (!m) return;
    var at = String(p.updated || "");
    if (at <= m.updated) p.hidden = m.hidden; // ours, or older than ours
    else if (at > m.updated) delete mine[p.name]; // a later change wins
  });
}

// state.projects from every project: hidden ones out, except the one a URL
// opened while it is the project shown (or still being opened).
export function shownProjects(all) {
  settle(all);
  if (!state.ready && state.urlProject && kept === null) {
    var u = all.filter(function (p) { return p.name === state.urlProject; })[0];
    if (u && u.hidden) kept = u.name;
  }
  if (kept !== null && state.ready && state.project !== kept) kept = null;
  var out = all.filter(function (p) { return !p.hidden || p.name === kept; });
  renderEmpty(all.length > 0 && out.length === 0);
  return out;
}

// After a hide or show saved from this page (`row`: the API's answer).
export function projectSaved(row) {
  mine[row.name] = { hidden: !!row.hidden, updated: String(row.updated || "") };
  state.allProjects = (state.allProjects || []).map(function (p) {
    if (p.name !== row.name) return p;
    var out = Object.assign({}, p, row);
    delete out.changed;
    return out;
  });
  if (kept === row.name) kept = null; // the user chose: follow the flag
  state.projects = shownProjects(state.allProjects);
  var names = state.projects.map(function (p) { return p.name; }), next = state.project;
  // The project picked in the header is hidden now: All projects (the one
  // left, when one is: the picker then has no All projects), remembered and
  // in the URL so the next load doesn't bring it back.
  if (state.project !== ALL && names.indexOf(state.project) < 0) next = names.length === 1 ? names[0] : ALL;
  else if (state.project === ALL && names.length === 1) next = names[0];
  if (next !== state.project) {
    switchProject(next, true);
    state.squad = ALL; // squads belong to one project
    syncUrl();
  }
  ui.renderProjectPicker();
  return refresh();
}

// ------------------------------------------------------------ the page

function settingsLink(text) {
  var a = el("a", null, text);
  a.href = settingsUrl(SECTION);
  a.dataset.route = "";
  return a;
}

// The board's empty page when every project is hidden (instead of "No
// projects yet", which would be wrong). Called before the picker renders.
function renderEmpty(allHidden) {
  var box = $("empty");
  if (!box) return;
  if (!emptyBox) {
    if (!allHidden) return;
    emptyBox = el("div", "ph-empty");
    emptyBox.id = "empty-all-hidden";
    var p = el("p", null, "Hidden projects are only off the board: their tasks are kept and their PM and workers keep running. ");
    p.append(settingsLink("Show a project again in Settings"), document.createTextNode("."));
    emptyBox.append(el("h2", null, "Every project is hidden"), p);
    box.append(emptyBox);
  }
  emptyBox.hidden = !allHidden;
  emptyBox.querySelector("a").href = settingsUrl(SECTION);
  Array.prototype.forEach.call(box.children, function (c) {
    if (c !== emptyBox) c.hidden = allHidden;
  });
}

// One line over the board while the project shown is hidden (a URL opened it).
function renderLine() {
  var on = state.ready && state.view === "board" && state.project !== ALL && projectHidden(state.project);
  if (!line) {
    if (!on) return;
    line = el("p", "ph-line");
    line.id = "project-hidden-line";
    $("empty").before(line);
  }
  if (on && line.dataset.name !== state.project) {
    line.dataset.name = state.project;
    line.textContent = state.project + " is hidden from the board: the project picker and All projects leave it out. ";
    line.append(settingsLink("Show it again in Settings"));
  }
  line.hidden = !on;
  if (on) line.querySelector("a").href = settingsUrl(SECTION); // keeps ?project=
}

// ?project= of the page's URL ("" without one).
function urlProject() {
  var m = /[?&]project=([^&]*)/.exec(window.location.search);
  try { return m ? decodeURIComponent(m[1].replace(/\+/g, " ")) : ""; } catch (e) { return ""; }
}

// A project the user left: drop the one a URL opened from the lists. A
// hidden project the board moved away from (hidden in another browser)
// leaves the URL too, so a reload doesn't open it again.
function render() {
  if (kept !== null && state.ready && state.project !== kept) {
    state.projects = shownProjects(state.allProjects || []);
    ui.renderProjectPicker();
  }
  var u = state.ready ? urlProject() : "";
  if (u && u !== state.project && u !== kept && projectHidden(u)) syncUrl();
  renderLine();
}

feature({ name: "projects-shown", order: 6, renderOrder: 1, render: render,
          ui: { shownProjects: shownProjects, projectHidden: projectHidden } });
