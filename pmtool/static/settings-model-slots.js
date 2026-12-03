// PM local board: Settings > Project's "Slots per model", the board's `pm
// project slots`: a model with worker slots of its own runs that many
// workers besides the shared "Workers at once" (docs/spikes/mixed-model-
// routing.md, 6.1). One row per model with a count (its name, a number field,
// a Remove button) and an "Add a model" select of the enabled models with no
// count yet. It reads GET /api/model-slots/<project> and writes POST
// /api/model-slots/<project> {model, slots | null}; a number saves on change
// or Enter, Esc puts the saved value back. A poll that brings the pref's
// event, a run start or finish, or a model change reads it again, and never
// overwrites a field that has focus or unsaved text. It sits under Workers at
// once.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";
import { enabledModels, loadModels } from "/settings-models.js";

var KEY = "workers.model_slots";
var MAX = 32;
var cfg = {};        // project -> payload or "loading"
var box = null;      // {wrap, list, state, error, select, add, help, for}
var rows = {};       // model -> {li, input, running, remove, dirty}
var busy = false;

function own(c) {
  return (c && c.pools || []).filter(function (p) { return p.model !== null; });
}

function setState(text, err) {
  box.state.textContent = text;
  box.error.hidden = !err;
  box.error.textContent = err || "";
}

function fetchFor(name) {
  cfg[name] = "loading";
  api("GET", "/api/model-slots/" + enc(name)).then(function (c) {
    cfg[name] = c;
    var p = settingsProject();
    if (p && p.name === name) draw(c);
  }, function (err) {
    delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read the slots per model: ", err));
  });
}

function post(model, slots, done) {
  var p = settingsProject();
  if (!p || busy) return;
  busy = true;
  setState("Saving…", "");
  api("POST", "/api/model-slots/" + enc(p.name), { model: model, slots: slots }).then(function (c) {
    busy = false;
    cfg[p.name] = c;
    if (rows[model]) rows[model].dirty = false;
    setState("Saved", "");
    draw(c);
    if (done) done(c);
  }, function (err) {
    busy = false;
    setState("Not saved", err.message);
    if (rows[model]) rows[model].input.setAttribute("aria-invalid", "true");
  });
}

function runningText(pool) {
  return pool.running + " running";
}

function saveRow(model) {
  var r = rows[model];
  if (!r) return;
  var v = r.input.value.trim();
  var n = Number(v);
  if (v === "" || !(n >= 0 && n <= MAX && Math.floor(n) === n)) {
    setState("Not saved", "Enter a whole number from 0 to " + MAX + ", or remove the model to share Workers at once again.");
    r.input.setAttribute("aria-invalid", "true");
    return;
  }
  r.input.removeAttribute("aria-invalid");
  var p = settingsProject(), c = p && cfg[p.name];
  var saved = own(c).filter(function (x) { return x.model === model; })[0];
  if (saved && saved.slots === n) { r.dirty = false; return; }
  post(model, n);
}

function rowFor(pool) {
  var model = pool.model;
  var li = el("li", "model-slots-row");
  var id = "set-model-slots-" + Object.keys(rows).length + "-" + Date.now().toString(36);
  var label = el("label", "mono model-slots-name", model);
  label.htmlFor = id;
  var input = el("input");
  input.type = "number";
  input.id = id;
  input.min = 0;
  input.max = MAX;
  input.step = 1;
  input.inputMode = "numeric";
  input.setAttribute("aria-describedby", box.help.id + " " + box.error.id);
  var running = el("span", "muted small model-slots-running", runningText(pool));
  var remove = el("button", "model-slots-remove", "Remove");
  remove.type = "button";
  remove.setAttribute("aria-label", "Remove " + model + " (back to sharing Workers at once)");
  var r = rows[model] = { li: li, input: input, running: running, remove: remove, dirty: false };
  input.value = String(pool.slots);
  input.addEventListener("input", function () { r.dirty = true; if (box.state.textContent === "Saved") box.state.textContent = ""; });
  input.addEventListener("change", function () { saveRow(model); });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveRow(model); }
    else if (e.key === "Escape" && r.dirty) {
      // Back to the saved value; the Esc stops here.
      e.preventDefault();
      e.stopPropagation();
      r.dirty = false;
      var p = settingsProject(), c = p && cfg[p.name];
      var saved = own(c).filter(function (x) { return x.model === model; })[0];
      if (saved) input.value = String(saved.slots);
      input.removeAttribute("aria-invalid");
      setState("", "");
    }
  });
  remove.addEventListener("click", function () {
    var next = li.nextElementSibling;
    var nextModel = next && next.dataset.model;
    post(model, null, function () {
      announce(model + " shares Workers at once again");
      var to = nextModel && rows[nextModel] ? rows[nextModel].remove : box.select.disabled ? null : box.select;
      (to || box.add).focus();
    });
  });
  li.dataset.model = model;
  li.append(label, input, running, remove);
  return li;
}

function fillSelect(c) {
  var taken = {};
  own(c).forEach(function (p) { taken[p.model] = true; });
  var names = enabledModels().map(function (m) { return m.name; }).filter(function (n) { return !taken[n]; });
  var sig = names.join("\n");
  if (box.select.dataset.sig === sig) return;
  box.select.dataset.sig = sig;
  var keep = box.select.value;
  box.select.textContent = "";
  if (!names.length) box.select.append(new Option("No other enabled model", ""));
  names.forEach(function (n) { box.select.append(new Option(n, n)); });
  if (names.indexOf(keep) >= 0) box.select.value = keep;
  box.select.disabled = !names.length;
  box.add.disabled = !names.length;
}

function draw(c) {
  box.list.hidden = !own(c).length;
  var seen = {};
  own(c).forEach(function (pool) {
    seen[pool.model] = true;
    var r = rows[pool.model];
    if (!r) { box.list.append(rowFor(pool)); return; }
    r.running.textContent = runningText(pool);
    if (!r.dirty && document.activeElement !== r.input && r.input.value !== String(pool.slots)) r.input.value = String(pool.slots);
  });
  Object.keys(rows).forEach(function (m) {
    if (!seen[m]) { rows[m].li.remove(); delete rows[m]; }
  });
  // Keep the list in the payload's order (by name), moving a row only when
  // it is out of place: a moved node loses focus.
  own(c).forEach(function (pool, i) {
    var li = rows[pool.model].li;
    if (box.list.children[i] !== li) box.list.insertBefore(li, box.list.children[i] || null);
  });
  fillSelect(c);
}

function build() {
  var wrap = el("div", "settings-field model-slots");
  wrap.setAttribute("role", "group");
  var top = el("div", "settings-field-top");
  var title = el("span", "settings-label", "Slots per model");
  title.id = "set-model-slots-title";
  wrap.setAttribute("aria-labelledby", title.id);
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(title, stateEl);
  var help = el("p", "muted small settings-help",
                "A model with slots of its own runs that many workers on top of Workers at once; every other model shares those. A task routed to it waits for one of its slots.");
  help.id = "set-model-slots-help";
  var list = el("ul", "model-slots-list");
  list.hidden = true;
  var addLine = el("div", "model-slots-add");
  var addLabel = el("label", null, "Add a model");
  var select = el("select");
  select.id = "set-model-slots-add";
  addLabel.htmlFor = select.id;
  var add = el("button", null, "Add");
  add.type = "button";
  add.setAttribute("aria-label", "Add the chosen model with slots of its own");
  addLine.append(addLabel, select, add);
  var error = el("p", "field-error");
  error.id = "set-model-slots-err";
  error.hidden = true;
  select.setAttribute("aria-describedby", help.id);
  wrap.append(top, help, list, addLine, error);
  box = { wrap: wrap, list: list, state: stateEl, error: error, select: select, add: add, help: help, for: null };
  add.addEventListener("click", function () {
    var model = select.value;
    if (!model) return;
    post(model, 1, function () {
      announce(model + " added with 1 slot of its own");
      if (rows[model]) { rows[model].input.focus(); rows[model].input.select(); }
    });
  });
  return wrap;
}

function render(p) {
  if (!box) return;
  if (box.for !== p.name) {
    box.for = p.name;
    Object.keys(rows).forEach(function (m) { rows[m].li.remove(); });
    rows = {};
    box.list.hidden = true;
    box.select.dataset.sig = "";
    setState("", "");
  }
  var c = cfg[p.name];
  if (!c) { loadModels().then(function () {}, function () {}); fetchFor(p.name); }
  else if (c !== "loading") draw(c);
}

// The pref changed, a run started or ended, or a model changed: read again.
function onEvents(events) {
  var p = settingsProject();
  var hit = (events || []).some(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    return (/^pref_(set|unset)$/.test(e.kind || "") && d.key === KEY) ||
      /^run_(start|finish)$/.test(e.kind || "") || /^model_/.test(e.kind || "");
  });
  if (!hit || !p || !box || busy || state.view !== "settings") return;
  if (cfg[p.name] && cfg[p.name] !== "loading") fetchFor(p.name);
}

projectRow({ after: "max_workers", build: build, render: render });

feature({ name: "settings-model-slots", order: 374, onEvents: onEvents });
