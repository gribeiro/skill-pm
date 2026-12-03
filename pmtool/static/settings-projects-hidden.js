// PM local board: Settings > Projects on the board. Every project, hidden
// ones too, each with a switch "Show NAME on the board". A switch saves on
// its own through POST /api/projects/<name> {hidden} (the checks and the
// `project` event of pm project set, source local-board), then says Saved
// or shows the server's error under it, as the Settings > Project fields
// do; projects-shown.js then updates the header's picker, the lists and
// the totals at once. Hiding is display only. The list keeps its rows (and
// focus, order and scroll) across polls; a switch whose save is out is not
// overwritten by a poll. Reachable whatever the header shows, and with
// every project hidden (the board's empty page links here).
import { api, el, enc, feature, state } from "/core.js";
import { settingsSection } from "/settings.js";
import { SECTION, projectSaved } from "/projects-shown.js";

var list = null, summary = null, none = null;
var rows = {};    // name -> {li, input, state, error, note}
var saving = {};  // name -> true while its request is out
var seq = 0;      // row ids

function setState(r, text, err) {
  r.state.textContent = text;
  r.error.hidden = !err;
  r.error.textContent = err || "";
  if (err) r.input.setAttribute("aria-invalid", "true");
  else r.input.removeAttribute("aria-invalid");
}

function shown(p) { return !p.hidden; }

function save(name) {
  var r = rows[name];
  if (!r) return;
  if (saving[name]) { r.queued = true; return; }
  var want = r.input.checked;
  saving[name] = true;
  setState(r, "Saving…", "");
  api("POST", "/api/projects/" + enc(name), { hidden: !want }).then(function (row) {
    saving[name] = false;
    setState(r, "Saved", "");
    if (r.queued) { r.queued = false; if (r.input.checked !== want) { save(name); return; } }
    return projectSaved(row);
  }, function (err) {
    saving[name] = false;
    r.queued = false;
    setState(r, "Not saved", err.message);
    var p = byName(name);
    if (p) r.input.checked = shown(p);
  }).catch(function () { /* the board's own refresh says so */ });
}

function byName(name) {
  return (state.allProjects || []).filter(function (p) { return p.name === name; })[0] || null;
}

function row(name) {
  var id = "set-shown-" + (++seq);
  var li = el("li", "settings-field settings-switch ph-row");
  var top = el("div", "settings-field-top");
  var input = el("input");
  input.type = "checkbox";
  input.id = id;
  var label = el("label");
  label.htmlFor = id;
  var words = el("span", "ph-words", "Show ");
  words.append(el("span", "ph-name", name), document.createTextNode(" on the board"));
  label.append(input, words);
  var st = el("span", "settings-state small", "");
  st.setAttribute("role", "status");
  top.append(label, st);
  var note = el("p", "muted small settings-help ph-note", "Hidden: not in the project picker or All projects.");
  note.id = id + "-note";
  var error = el("p", "field-error");
  error.id = id + "-err";
  error.hidden = true;
  input.setAttribute("aria-describedby", note.id + " " + error.id);
  li.append(top, note, error);
  var r = rows[name] = { li: li, input: input, state: st, error: error, note: note };
  input.addEventListener("change", function () { save(name); });
  return r;
}

function build(box) {
  var intro = el("p", "muted settings-intro", "A hidden project is left out of the project picker and of everything All projects adds up or lists. Nothing else changes: its tasks, sprints and runs stay, its PM and workers keep running, every pm command still works on it, and a link with ?project= still opens it.");
  summary = el("p", "small ph-summary");
  none = el("p", "muted", "No projects yet.");
  none.hidden = true;
  list = el("ul", "ph-list");
  list.setAttribute("aria-label", "Projects on the board");
  box.append(intro, summary, none, list);
}

function render() {
  if (!list) return;
  var all = state.allProjects || [];
  none.hidden = all.length > 0 || !state.ready;
  var names = all.map(function (p) { return p.name; });
  // Rows in name order, kept across polls: only new ones are made, gone ones removed.
  Object.keys(rows).forEach(function (n) {
    if (names.indexOf(n) < 0) { rows[n].li.remove(); delete rows[n]; delete saving[n]; }
  });
  var at = null;
  all.forEach(function (p) {
    var r = rows[p.name] || row(p.name);
    var next = at ? at.nextSibling : list.firstChild;
    if (r.li !== next) list.insertBefore(r.li, next);
    at = r.li;
    if (!saving[p.name] && r.input.checked !== shown(p)) r.input.checked = shown(p);
    r.note.hidden = r.input.checked;
  });
  var on = all.filter(shown).length;
  summary.textContent = !all.length ? "" : on === all.length ? "Every project is on the board."
    : on === 0 ? "Every project is hidden: the board shows none until you turn one on."
    : on + " of " + all.length + " projects are on the board.";
}

settingsSection({ id: "projects", title: "Projects on the board", order: 12,
                  keywords: "projects hide hidden show visible board picker all projects",
                  build: build, render: render });

feature({ name: "settings-projects-hidden", order: 212 });
