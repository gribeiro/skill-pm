// PM local board: Settings > Project's "Test time limit", the board's
// `pm project set --test-timeout`. How long the tests of pm merge, pm review,
// pm test and pm squad integrate may run before pm stops them. It reads
// GET /api/projects/<name>/test-timeout and saves (on change, Enter or when
// the field loses focus) with PUT, which checks the value as the CLI does;
// an empty field goes back to the default (900 seconds). Esc puts the saved
// value back. A poll that brings a test.timeout pref event refetches it,
// and a poll never overwrites the field while it has focus or unsaved text.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";

var KEY = "test.timeout";
var cfg = {};          // project -> {seconds, set, default} or "loading"
var saving = false;
var row = null;        // {input, state, error, dirty, queued, for}

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
  if (err) row.input.setAttribute("aria-invalid", "true");
  else row.input.removeAttribute("aria-invalid");
}

function fetchFor(name) {
  cfg[name] = "loading";
  api("GET", "/api/projects/" + enc(name) + "/test-timeout").then(function (c) {
    cfg[name] = c;
    var p = settingsProject();
    if (p && p.name === name) show(c);
  }, function (err) {
    delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read the test time limit: ", err));
  });
}

function show(c) {
  row.input.disabled = false;
  if (saving || row.dirty || document.activeElement === row.input) return;
  if (row.input.value !== String(c.seconds)) row.input.value = String(c.seconds);
}

function wanted() {
  var v = row.input.value.trim();
  return v === "" ? null : Number(v);
}

function save() {
  var p = settingsProject();
  if (!p) return;
  if (saving) { row.queued = true; return; }
  var c = cfg[p.name];
  var v = wanted();
  if (c && typeof c === "object" && !row.error.textContent &&
      (v === c.seconds || v === null && !c.set)) { row.dirty = false; return; }
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/projects/" + enc(p.name) + "/test-timeout", { seconds: v }).then(function (c2) {
    saving = false;
    cfg[p.name] = c2;
    row.dirty = false;
    setState(c2.set ? "Saved" : "Saved. Back to the default.", "");
    if (document.activeElement !== row.input || v === null) row.input.value = String(c2.seconds);
    if (row.queued) { row.queued = false; save(); }
  }, function (err) {
    saving = false;
    row.queued = false;
    setState("Not saved", err.message);
  });
}

function build() {
  var id = "set-test-timeout";
  var wrap = el("div", "settings-field settings-number settings-test-timeout");
  var top = el("div", "settings-field-top");
  var label = el("label", null, "Test time limit");
  label.htmlFor = id;
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var input = el("input");
  input.type = "number";
  input.id = id;
  input.min = 1;
  input.max = 86400;
  input.step = 1;
  input.inputMode = "numeric";
  input.disabled = true; // until the setting is read
  var line = el("div", "settings-unit");
  line.append(input, el("span", "muted", "seconds"));
  var help = el("p", "muted small settings-help",
                "How long the tests may run in pm merge, pm review and pm test before they are stopped. " +
                "Leave it empty for the default, 900 (15 minutes).");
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
      if (c && typeof c === "object") input.value = String(c.seconds);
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

feature({ name: "settings-test-timeout", order: 371, onEvents: onEvents });
