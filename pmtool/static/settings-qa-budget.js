// PM local board: Settings > Project's "QA budget", the board's
// `pm project set --qa-budget`: the cap on what each run of the QA lead may
// spend. Only the user changes it (pmtool/qa.py, "Who changes the cap"): no
// agent may, and `pm prefs` and PUT /api/prefs refuse the key, so this field
// is the board's own write, PUT /api/projects/<name>/qa-budget (from this
// computer only). It reads GET /api/projects/<name>/qa-budget and saves on
// change, Enter or when the field loses focus; an empty field means no cap.
// Esc puts the saved value back. A poll that brings a qa.budget pref event
// refetches it, and a poll never overwrites the field while it has focus or
// unsaved text. It sits right under QA at sprint end.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";
// Loaded first, so its row (QA at sprint end) comes right before this one.
import "/settings-qa.js";

var KEY = "qa.budget";
var cfg = {};          // project -> {usd} or "loading"
var saving = false;
var row = null;        // {input, state, error, dirty, queued, for}

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
  if (err) row.input.setAttribute("aria-invalid", "true");
  else row.input.removeAttribute("aria-invalid");
}

function shown(c) { return c.usd === null ? "" : String(c.usd); }

function fetchFor(name) {
  cfg[name] = "loading";
  api("GET", "/api/projects/" + enc(name) + "/qa-budget").then(function (c) {
    cfg[name] = c;
    var p = settingsProject();
    if (p && p.name === name) show(c);
  }, function (err) {
    delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read the QA budget: ", err));
  });
}

function show(c) {
  row.input.disabled = false;
  if (saving || row.dirty || document.activeElement === row.input) return;
  if (row.input.value !== shown(c)) row.input.value = shown(c);
}

// null: empty (no cap); undefined: text the number field can't read.
function wanted() {
  if (row.input.validity && row.input.validity.badInput) return undefined;
  var v = row.input.value.trim();
  return v === "" ? null : Number(v);
}

function save() {
  var p = settingsProject();
  if (!p) return;
  if (saving) { row.queued = true; return; }
  var c = cfg[p.name];
  var v = wanted();
  if (v === undefined) {
    setState("Not saved", "Enter an amount in USD above 0, or leave it empty for no cap.");
    return;
  }
  if (c && typeof c === "object" && !row.error.textContent && v === c.usd) { row.dirty = false; return; }
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/projects/" + enc(p.name) + "/qa-budget", { usd: v }).then(function (c2) {
    saving = false;
    cfg[p.name] = c2;
    row.dirty = false;
    setState(c2.usd === null ? "Saved. No cap." : "Saved", "");
    if (document.activeElement !== row.input || v === null) row.input.value = shown(c2);
    if (row.queued) { row.queued = false; save(); }
  }, function (err) {
    saving = false;
    row.queued = false;
    setState("Not saved", err.message);
  });
}

function build() {
  var id = "set-qa-budget";
  var wrap = el("div", "settings-field settings-number settings-qa-budget");
  var top = el("div", "settings-field-top");
  var label = el("label", null, "QA budget");
  label.htmlFor = id;
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var input = el("input");
  input.type = "number";
  input.id = id;
  input.min = 0.01;
  input.step = "any";
  input.inputMode = "decimal";
  input.disabled = true; // until the setting is read
  var line = el("div", "settings-unit");
  line.append(input, el("span", "muted", "USD per QA run"));
  var help = el("p", "muted small settings-help",
                "The most each run of the QA lead may spend. Leave it empty for no cap. " +
                "Only you can change it: agents, the PM and the QA lead included, are refused.");
  help.id = id + "-help";
  var error = el("p", "field-error");
  error.id = id + "-err";
  error.hidden = true;
  input.setAttribute("aria-describedby", help.id + " " + error.id);
  wrap.append(top, line, help, error);
  row = { input: input, state: stateEl, error: error, dirty: false, queued: false, for: null };
  input.addEventListener("input", function () {
    row.dirty = true;
    if (row.state.textContent.indexOf("Saved") === 0) row.state.textContent = "";
  });
  input.addEventListener("change", save);
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save(); }
    else if (e.key === "Escape" && row.dirty) {
      // Back to the saved value; the Esc stops here.
      e.preventDefault();
      e.stopPropagation();
      row.dirty = false;
      var p = settingsProject(), c = p && cfg[p.name];
      if (c && typeof c === "object") input.value = shown(c);
      setState("", "");
    }
  });
  return wrap;
}

function render(p) {
  if (!row) return;
  if (row.for !== p.name) {
    row.for = p.name;
    row.dirty = false;
    setState("", "");
    row.input.disabled = true;
    row.input.value = "";
  }
  var c = cfg[p.name];
  if (!c) fetchFor(p.name);
  else if (c !== "loading") show(c);
}

// The pref changed (the CLI, another tab): read it again.
function onEvents(events) {
  (events || []).forEach(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    if (/^pref_(set|unset)$/.test(e.kind || "") && d.key === KEY &&
        cfg[e.project] && cfg[e.project] !== "loading") delete cfg[e.project];
  });
  var p = settingsProject();
  if (p && row && state.view === "settings" && !cfg[p.name]) fetchFor(p.name);
}

projectRow({ after: "test_cmd", build: build, render: render });

feature({ name: "settings-qa-budget", order: 373, onEvents: onEvents });
