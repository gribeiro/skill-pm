// PM local board: the knowledge base page, the board module of the built-in
// plugin `kb` (served as /x/kb/kb.js; data from /api/x/kb/...; design in
// docs/kb/design.md). A wiki for agents that the user can read: reading
// first, editing second.
//   - the page /kb (board.page), a "Knowledge" header link where the row has
//     room (board.navLink: a row of the phone's Filters disclosure too),
//     "Go to Knowledge base" in the command menu and G then K
//     (/kb-events.js's knowledgeKey()). All of them exist only while the
//     knowledge base is on for the board's project (GET /api/x/kb says per
//     project), or for some project when the board shows all of them;
//   - the page is the list of entries (kb-list.js) or one entry with its
//     attempt timeline (kb-entry.js), picked by the URL's hash
//     (/kb?project=P#entry=SLUG; &project=P under All projects), so Back,
//     reload and the Activity feed's links (kb-events.js) all work;
//   - the task sheet's Knowledge section: its linked entries, link and
//     unlink (kb-sheet.js, a board.detailSection);
//   - each poll's kb_* events refresh what shows; a plugins.* pref (the
//     plugin turned off or on) refetches where it is on.
// Writes go through board.api() (the page token) as the user's; forms are
// in kb-forms.js. Unmounting drops it all.
import { ALL, el, state } from "/core.js";
import { entryUrl, knowledgeKey, openUrl } from "/kb-events.js";
import { pageView, routeUrl } from "/route.js";
import { headSub, renderList } from "./kb-list.js";
import { renderEntry } from "./kb-entry.js";
import { renderSheet, sheetEvents } from "./kb-sheet.js";

var PATH = "/kb", TITLE = "Knowledge base";
var board = null, offs = [], status = null, loading = null;
var page = null;        // {box, key, view} while the page has been rendered
var lists = {};         // project -> the list's filters, kept across views

// ------------------------------------------------------------ where it is on

export function enabledFor(p) { return !!(status && status.projects && status.projects[p]); }

function anyOn() {
  return !!status && Object.keys(status.projects || {}).some(enabledFor);
}

function wanted() { return state.project === ALL ? anyOn() : enabledFor(state.project); }

function loadStatus() {
  if (!board || loading) return loading;
  var b = board;
  loading = b.api("GET", "").then(function (d) {
    if (board !== b) return;
    status = d || { projects: {} };
    sync();
    if (page) show(true);
  }, function () { /* keep the last answer; the next render retries */ })
    .then(function () { loading = null; });
  return loading;
}

// Add or drop the page, its link and key. board.page() can render the board
// (it applies the route when the URL is the page), which calls sync() again:
// `adding` keeps that from adding the page twice.
var adding = false;
function sync() {
  if (!board || adding) return;
  var on = wanted();
  if (on && !offs.length) {
    adding = true;
    try {
      offs.push(board.page({ path: PATH, title: TITLE, render: openPage }));
      offs.push(board.navLink({ title: "Knowledge", href: PATH }));
    } finally { adding = false; }
    knowledgeKey(true);
  } else if (!on && offs.length) {
    page = null;
    offs.splice(0).forEach(function (off) { off(); });
    knowledgeKey(false);
  }
}

// ------------------------------------------------------------ the URL

function readHash() {
  var out = { entry: "", project: "" };
  window.location.hash.replace(/^#/, "").split("&").forEach(function (kv) {
    var i = kv.indexOf("=");
    if (i < 1) return;
    var k = kv.slice(0, i), v = "";
    try { v = decodeURIComponent(kv.slice(i + 1)); } catch (e) { v = ""; }
    if (k === "entry" || k === "project") out[k] = v;
  });
  return out;
}

function listUrl(project) {
  var view = pageView(PATH), base = view ? routeUrl(view) : PATH;
  return base + (state.project === ALL && project ? "#project=" + encodeURIComponent(project) : "");
}

function onPage() { var v = pageView(PATH); return !!v && state.view === v; }

// ------------------------------------------------------------ the page

function context(project) {
  if (!lists[project]) lists[project] = { q: "", kind: "", tag: "", removed: false, shown: 0, from: "" };
  return {
    board: board, project: project, list: lists[project],
    api: function (method, rest, body) {
      return board.api(method, board.enc(project) + (rest ? "/" + rest : ""), body);
    },
    entryUrl: function (slug) { return entryUrl(project, slug); },
    listUrl: function () { return listUrl(project); },
    open: function (slug) { lists[project].from = slug; openUrl(entryUrl(project, slug)); },
    back: function () { openUrl(listUrl(project)); }
  };
}

// board.page()'s render: the page turned on, into an emptied box.
function openPage(box) {
  page = { box: el("div", "kb"), key: null, view: null, project: null };
  page.box.dataset.plugin = "kb";
  box.append(page.box);
  show(false, true);
}

// Show what the URL names, unless it already shows (force: rebuild).
function show(force, first) {
  if (!page || !page.box.isConnected || !onPage()) return;
  var h = readHash(), project = state.project !== ALL ? state.project : h.project;
  // Another project picked while an entry shows: back to its list.
  if (h.entry && page.project && state.project !== ALL && project !== page.project) {
    try { history.replaceState(null, "", window.location.pathname + window.location.search); } catch (e) { /* ignore */ }
    h.entry = "";
  }
  page.project = project;
  var key = (project || "") + "|" + h.entry;
  if (!force && key === page.key) return;
  var moved = page.key !== null && key !== page.key;
  page.key = key;
  headSub(page.box, "");
  if (!project || !enabledFor(project)) { page.view = null; chooser(project); return; }
  var ctx = context(project);
  ctx.focus = moved || (first && !!h.entry);
  page.view = h.entry ? renderEntry(page.box, ctx, h.entry) : renderList(page.box, ctx);
}

// All projects and none named: the knowledge base is per project.
function chooser(project) {
  var names = Object.keys((status && status.projects) || {}).filter(enabledFor).sort();
  var box = el("div", "kb-empty");
  box.append(el("h3", null, project ? "The knowledge base is off for " + project : "Pick a project"),
             el("p", null, "Each project has its own knowledge base. Pick one here, or in the Project picker."));
  var ul = el("ul", "kb-projects");
  names.forEach(function (n) {
    var a = el("a", null, n);
    a.href = listUrl(n);
    a.addEventListener("click", function (e) {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      openUrl(listUrl(n));
    });
    var li = el("li");
    li.append(a);
    ul.append(li);
  });
  if (names.length) box.append(ul);
  page.box.replaceChildren(box);
}

// ------------------------------------------------------------ hooks

function onEvents(events) {
  var prefs = events.some(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    return /^pref_(set|unset)$/.test(e.kind || "") && /^plugins\./.test(String(d.key || ""));
  });
  if (prefs) loadStatus();
  var kb = events.filter(function (e) { return /^kb_/.test(e.kind || "") || e.kind === "skill_source_undo"; });
  if (!kb.length) return;
  if (page && page.view && onPage() && kb.some(function (e) { return e.project === page.view.project; })) {
    page.view.refresh();
  }
  sheetEvents(kb);
}

function onRender() {
  if (status && state.project !== ALL && state.project && !(state.project in status.projects)) loadStatus();
  sync();
  show(false);
}

function onRoute() { show(false); }

export function mount(b) {
  board = b;
  b.onEvents(onEvents);
  b.onRender(onRender);
  b.detailSection({ title: "Knowledge", render: function (box, t) {
    if (!enabledFor(t.project)) return false;
    renderSheet(box, t, { board: b, url: function (slug) { return entryUrl(t.project, slug); }, go: openUrl });
  } });
  window.addEventListener("hashchange", onRoute);
  window.addEventListener("kb-route", onRoute);
  loadStatus();
  return function unmount() {
    window.removeEventListener("hashchange", onRoute);
    window.removeEventListener("kb-route", onRoute);
    knowledgeKey(false);
    board = null;
    offs = [];
    status = null;
    page = null;
  };
}
