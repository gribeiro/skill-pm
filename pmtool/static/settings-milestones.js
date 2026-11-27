// PM local board: Settings > Milestones, for the project picked in the
// header (milestones.js has the data and the sprint strip's line).
//   - a small form adds one (name, optional target date and goal);
//   - one row per milestone, open ones first: its progress (the same words
//     and bar as the strip), target, goal and sprints (milestone-sprints.js:
//     add a sprint, take one out), with Edit (rename,
//     target, goal: inline), Close and Reopen. Closing one whose sprints
//     are not all closed asks first and says which are open;
//   - Move up and Move down (where it can move) change its place among the
//     milestones of its status (open ones stay first), as pm milestone
//     move --before/--after; focus stays on the button (or its twin at the
//     end of the list) and the new place is announced.
// Writes go to /api/milestones/<project>[/<id>[/close|/reopen|/move]] as you
// (stored as typed; secret-warning.js warns under a box). A poll rebuilds a
// row only when its data changed and never touches an open editor, so
// typed text and focus survive.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { settingsProject, settingsSection } from "/settings.js";
import { bar, load, milestones, onMilestones, progressText, store, storeAll, targetWords } from "/milestones.js";
import { sprintsPart, sprintsSig } from "/milestone-sprints.js";

var box = null, addForm = null, list = null, empty = null, pickNote = null;
var items = {};   // id -> {li, view, sig, editor, confirm}
var builtFor = null;

function field(id, label, input, help) {
  var wrap = el("div", "settings-field ms-field");
  var l = el("label", null, label);
  l.htmlFor = id;
  input.id = id;
  var err = el("p", "field-error");
  err.id = id + "-err";
  err.hidden = true;
  var desc = [err.id];
  wrap.append(l, input);
  if (help) {
    var h = el("p", "muted small settings-help", help);
    h.id = id + "-help";
    wrap.append(h);
    desc.unshift(h.id);
  }
  wrap.append(err);
  input.setAttribute("aria-describedby", desc.join(" "));
  return { wrap: wrap, input: input, err: err };
}

function textInput(max) {
  var i = el("input");
  i.type = "text";
  i.autocomplete = "off";
  i.maxLength = max;
  return i;
}

function dateInput() {
  var i = el("input");
  i.type = "date";
  return i;
}

// An error without an answer (api.js: err.network) is about the form, not
// a field: it shows above the buttons; the rest go to their field (Name
// when the server named none).
function formError(f) {
  var form = f.name.wrap.closest("form"), p = form && form.querySelector(".ms-form-err");
  if (form && !p) {
    p = el("p", "field-error ms-form-err");
    p.setAttribute("role", "alert");
    p.hidden = true;
    form.querySelector(".ms-actions").before(p);
  }
  return p;
}

function showErrors(f, err) {
  var p = formError(f);
  if (err.network) {
    clearErrors(f);
    if (p) { p.textContent = err.message; p.hidden = false; }
    return;
  }
  var key = err.field && f[err.field] ? err.field : "name";
  Object.keys(f).forEach(function (k) {
    if (!f[k].err) return;
    var on = k === key;
    f[k].err.hidden = !on;
    // .field-error puts the "!" in front (003-overlays.css).
    f[k].err.textContent = on ? err.message.charAt(0).toUpperCase() + err.message.slice(1) : "";
    if (on) f[k].input.setAttribute("aria-invalid", "true"); else f[k].input.removeAttribute("aria-invalid");
  });
  f[key].input.focus();
}

function clearErrors(f) {
  var p = f.name.wrap.closest("form") && f.name.wrap.closest("form").querySelector(".ms-form-err");
  if (p) { p.hidden = true; p.textContent = ""; }
  Object.keys(f).forEach(function (k) {
    if (!f[k].err) return;
    f[k].err.hidden = true;
    f[k].err.textContent = "";
    f[k].input.removeAttribute("aria-invalid");
  });
}

// ------------------------------------------------------------ add

function buildAdd() {
  var f = {
    name: field("ms-add-name", "Name", textInput(80)),
    target: field("ms-add-target", "Target date (optional)", dateInput()),
    goal: field("ms-add-goal", "Goal (optional)", textInput(4000), "What is done when this milestone is.")
  };
  var form = el("form", "ms-add");
  form.setAttribute("aria-labelledby", "ms-add-h");
  var h = el("h4", null, "Add a milestone");
  h.id = "ms-add-h";
  var grid = el("div", "ms-add-grid");
  grid.append(f.name.wrap, f.target.wrap, f.goal.wrap);
  var btn = el("button", "primary", "Add milestone");
  btn.type = "submit";
  var actions = el("div", "ms-actions");
  actions.append(btn);
  form.append(h, grid, actions);
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var p = settingsProject();
    if (!p || btn.disabled) return;
    clearErrors(f);
    btn.disabled = true;
    api("POST", "/api/milestones/" + enc(p.name), {
      name: f.name.input.value, target: f.target.input.value, goal: f.goal.input.value
    }).then(function (m) {
      btn.disabled = false;
      f.name.input.value = f.target.input.value = f.goal.input.value = "";
      store(m);
      announce("Added milestone " + m.name);
      f.name.input.focus();
    }, function (err) {
      btn.disabled = false;
      showErrors(f, err);
    });
  });
  return form;
}

// ------------------------------------------------------------ rows

// The milestones of m's status in list order (open ones list first).
function group(m) {
  return milestones().filter(function (x) { return x.project === m.project && x.status === m.status; });
}

function sig(m) {
  var g = group(m), at = g.findIndex(function (x) { return x.id === m.id; });
  return JSON.stringify([at === 0, at === g.length - 1, m.name, m.status, m.goal, m.target, m.days_left, m.tasks, m.sprint_counts,
                         (m.sprints || []).map(function (s) { return s.name + ":" + s.status; }), sprintsSig()]);
}

function action(text, name, fn, cls) {
  var b = el("button", cls || null, text);
  b.type = "button";
  b.dataset.action = name;
  b.addEventListener("click", fn);
  return b;
}

function drawView(it, m) {
  var head = el("div", "ms-row-head");
  var h = el("h4", "ms-row-name", m.name);
  h.id = "ms-row-" + m.id + "-name";
  head.append(h);
  if (m.status === "closed") head.append(el("span", "ms-badge", "Closed"));
  var prog = el("p", "ms-row-progress");
  var t = m.tasks || {};
  prog.append(el("span", null, progressText(m)), bar(m),
              el("span", "ms-pct", t.total ? Math.round(100 * t.done / t.total) + "%" : "no tasks"));
  var parts = [head, prog];
  var tw = targetWords(m);
  if (tw) parts.push(el("p", tw.overdue ? "ms-row-target ms-overdue-text" : "ms-row-target muted small", tw.text));
  if (m.goal) {
    var g = el("p", "ms-row-goal");
    g.append(el("b", null, "Goal: "), document.createTextNode(m.goal));
    parts.push(g);
  }
  var p = settingsProject();
  parts.push(sprintsPart(m, p ? p.name : m.project, function () { return it.li; }));
  var acts = el("div", "ms-actions");
  acts.append(action("Edit", "edit", function () { openEditor(m.id); }));
  if (m.status === "open") acts.append(action("Close", "close", function () { closeIt(m.id, false); }));
  else acts.append(action("Reopen", "reopen", function () { reopen(m.id); }));
  var g = group(m), at = g.findIndex(function (x) { return x.id === m.id; });
  if (at > 0) acts.append(action("Move up", "up", function () { move(m.id, -1); }));
  if (at >= 0 && at < g.length - 1) acts.append(action("Move down", "down", function () { move(m.id, 1); }));
  acts.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-describedby", h.id); });
  parts.push(acts);
  var had = it.view.contains(document.activeElement) ? document.activeElement.dataset.action : null;
  it.view.replaceChildren.apply(it.view, parts);
  if (had) {
    var again = it.view.querySelector('[data-action="' + had + '"]') || it.view.querySelector("button");
    if (again) again.focus({ preventScroll: true });
  }
}

function byId(id) { return milestones().filter(function (m) { return m.id === id; })[0] || null; }

function openEditor(id) {
  var it = items[id], m = byId(id);
  if (!it || !m || it.editor) return;
  var f = {
    name: field("ms-" + id + "-name", "Name", textInput(80)),
    target: field("ms-" + id + "-target", "Target date", dateInput(), "Leave it empty for no target."),
    goal: field("ms-" + id + "-goal", "Goal", textInput(4000))
  };
  f.name.input.value = m.name;
  f.target.input.value = m.target || "";
  f.goal.input.value = m.goal || "";
  var form = el("form", "ms-edit");
  form.setAttribute("aria-label", "Edit milestone " + m.name);
  var grid = el("div", "ms-add-grid");
  grid.append(f.name.wrap, f.target.wrap, f.goal.wrap);
  var save = el("button", "primary", "Save");
  save.type = "submit";
  var acts = el("div", "ms-actions");
  acts.append(action("Cancel", "cancel", function () { closeEditor(id, true); }), save);
  form.append(grid, acts);
  form.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeEditor(id, true); }
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var p = settingsProject();
    if (!p || save.disabled) return;
    clearErrors(f);
    save.disabled = true;
    api("POST", "/api/milestones/" + enc(p.name) + "/" + id, {
      name: f.name.input.value, target: f.target.input.value, goal: f.goal.input.value
    }).then(function (out) {
      save.disabled = false;
      store(out);
      closeEditor(id, true);
      announce(out.changed && out.changed.length ? "Saved milestone " + out.name : "Nothing changed");
    }, function (err) {
      save.disabled = false;
      showErrors(f, err);
    });
  });
  it.editor = form;
  it.view.hidden = true;
  it.li.append(form);
  f.name.input.focus();
  f.name.input.select();
}

function closeEditor(id, refocus) {
  var it = items[id];
  if (!it || !it.editor) return;
  it.editor.remove();
  it.editor = null;
  it.view.hidden = false;
  redraw();
  if (refocus) { var b = it.view.querySelector('[data-action="edit"]'); if (b) b.focus(); }
}

function closeIt(id, force) {
  var p = settingsProject(), it = items[id];
  if (!p || !it) return;
  api("POST", "/api/milestones/" + enc(p.name) + "/" + id + "/close", { force: force }).then(function (m) {
    dropConfirm(it);
    store(m);
    announce("Closed milestone " + m.name);
    var b = it.view.querySelector('[data-action="reopen"]');
    if (b) b.focus();
  }, function (err) {
    if (err.status === 409 && !force) { askClose(id, err.message); return; }
    announce(errorText("Not closed: ", err));
  });
}

function askClose(id, message) {
  var it = items[id];
  dropConfirm(it);
  var c = el("div", "ms-confirm");
  c.setAttribute("role", "group");
  c.setAttribute("aria-label", "Close this milestone?");
  var q = el("p", null, message + " Close the milestone anyway?");
  q.id = "ms-" + id + "-ask";
  var acts = el("div", "ms-actions");
  var yes = action("Close anyway", "force", function () { closeIt(id, true); }, "danger");
  yes.setAttribute("aria-describedby", q.id);
  acts.append(action("Cancel", "cancel-close", function () {
    dropConfirm(it);
    var b = it.view.querySelector('[data-action="close"]');
    if (b) b.focus();
  }), yes);
  c.append(q, acts);
  c.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); acts.firstChild.click(); }
  });
  it.confirm = c;
  it.li.append(c);
  yes.focus();
  announce(q.textContent);
}

function dropConfirm(it) {
  if (it && it.confirm) { it.confirm.remove(); it.confirm = null; }
}

// One place up (-1) or down (1) among the milestones of its status.
function move(id, step) {
  var p = settingsProject(), m = byId(id);
  if (!p || !m) return;
  var g = group(m), at = g.findIndex(function (x) { return x.id === id; }), other = g[at + step];
  if (!other) return;
  var body = step < 0 ? { before: other.id } : { after: other.id };
  api("POST", "/api/milestones/" + enc(p.name) + "/" + id + "/move", body).then(function (out) {
    storeAll(p.name, out.milestones);
    var it = items[id], now = group(m), pos = now.findIndex(function (x) { return x.id === id; });
    var b = it && (it.view.querySelector('[data-action="' + (step < 0 ? "up" : "down") + '"]') ||
                   it.view.querySelector('[data-action="' + (step < 0 ? "down" : "up") + '"]'));
    if (b) b.focus({ preventScroll: false });
    announce("Moved milestone " + m.name + " to place " + (pos + 1) + " of " + now.length);
  }, function (err) { announce(errorText("Not moved: ", err)); });
}

function reopen(id) {
  var p = settingsProject(), it = items[id];
  if (!p || !it) return;
  api("POST", "/api/milestones/" + enc(p.name) + "/" + id + "/reopen", {}).then(function (m) {
    store(m);
    announce("Reopened milestone " + m.name);
    var b = it.view.querySelector('[data-action="close"]');
    if (b) b.focus();
  }, function (err) { announce(errorText("Not reopened: ", err)); });
}

// ------------------------------------------------------------ the section

function redraw() {
  if (!list) return;
  var p = settingsProject();
  pickNote.hidden = !!p;
  addForm.hidden = list.hidden = !p;
  if (!p) { empty.hidden = true; return; }
  if (builtFor !== p.name) {
    builtFor = p.name;
    items = {};
    list.replaceChildren();
  }
  var rows = milestones().filter(function (m) { return m.project === p.name; });
  empty.hidden = rows.length > 0;
  var keep = {};
  rows.forEach(function (m, i) {
    keep[m.id] = true;
    var it = items[m.id];
    if (!it) {
      var li = el("li", "ms-row"), view = el("div", "ms-row-view");
      li.setAttribute("aria-labelledby", "ms-row-" + m.id + "-name");
      li.append(view);
      it = items[m.id] = { li: li, view: view, sig: "", editor: null, confirm: null };
    }
    if (list.children[i] !== it.li) list.insertBefore(it.li, list.children[i] || null);
    var s = sig(m);
    if (s !== it.sig && !it.editor) { it.sig = s; drawView(it, m); }
    if (it.confirm && m.status === "closed") dropConfirm(it);
  });
  Object.keys(items).forEach(function (id) {
    if (!keep[id]) { items[id].li.remove(); delete items[id]; }
  });
}

function build(b) {
  box = b;
  var intro = el("p", "muted settings-intro", "A milestone names a goal that takes several sprints and shows how far along it is. Put a sprint in one here with Add a sprint, or with ");
  intro.append(el("code", "mono", "pm sprint add NAME --milestone M"), " or ", el("code", "mono", "pm sprint set NAME --milestone M"), ".");
  box.append(intro);
  pickNote = el("p", "muted", "Pick a project in the header to see its milestones.");
  pickNote.hidden = true;
  addForm = buildAdd();
  list = el("ul", "ms-list");
  list.setAttribute("aria-label", "Milestones");
  empty = el("p", "muted ms-empty", "No milestones yet.");
  empty.hidden = true;
  box.append(pickNote, addForm, empty, list);
  onMilestones(redraw);
}

settingsSection({ id: "milestones", title: "Milestones", order: 15,
                  keywords: "milestone goal target date progress sprints close reopen rename",
                  build: build, render: redraw,
                  show: function () { if (state.project) load(); redraw(); } });

feature({ name: "settings-milestones", order: 551 });
