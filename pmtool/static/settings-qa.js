// PM local board: Settings > Project's "QA at sprint end" switch, the board's
// `pm project set --qa/--no-qa`. It reads GET /api/projects/<name>/qa and a
// change goes to PUT /api/projects/<name>/qa, which runs the CLI's own code
// (qa.configure): turning QA on creates the QA squad or adopts the existing
// one, turning it off keeps the squad. The squad's name and scope are shown
// read-only (they change with `pm project set --qa-squad/--qa-scope`). A
// poll that brings a qa.* pref or squad event refetches the setting.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";

var cfg = {};          // project -> settings (GET payload) or "loading"
var saving = false;
var row = null;        // {wrap, input, state, help, squad, scope, error}

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
}

function fetchFor(name) {
  cfg[name] = "loading";
  api("GET", "/api/projects/" + enc(name) + "/qa").then(function (c) {
    cfg[name] = c;
    var p = settingsProject();
    if (p && p.name === name) show(c);
  }, function (err) {
    delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read the QA setting: ", err));
  });
}

function show(c) {
  row.input.disabled = false;
  if (!saving && row.input.checked !== c.enabled) row.input.checked = c.enabled;
  var squad = c.squad + (c.squad_exists ? "" : c.enabled ? " (created at the next sprint close)" : " (created when you turn QA on)");
  if (row.squad.textContent !== squad) row.squad.textContent = squad;
  var scope = c.scope.join(", ");
  if (row.scope.textContent !== scope) row.scope.textContent = scope;
}

// A click while a save is out is sent after it (the box shows the wish).
function save() {
  var p = settingsProject();
  if (!p) return;
  if (saving) { row.queued = true; return; }
  var on = row.input.checked;
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/projects/" + enc(p.name) + "/qa", { enabled: on }).then(function (c) {
    saving = false;
    cfg[p.name] = c;
    setState(c.created_squad ? "Saved. Created squad " + c.squad + "." : "Saved", "");
    if (row.queued && row.input.checked !== c.enabled) { row.queued = false; save(); return; }
    row.queued = false;
    show(c);
  }, function (err) {
    saving = false;
    row.queued = false;
    row.input.checked = !on;
    setState("Not saved", err.message);
  });
}

function fact(dl, name) {
  var dd = el("dd", "mono");
  dl.append(el("dt", null, name), dd);
  return dd;
}

function build() {
  var wrap = el("div", "settings-field settings-switch settings-qa");
  var top = el("div", "settings-field-top");
  var label = el("label");
  var input = el("input");
  input.type = "checkbox";
  input.id = "set-qa";
  input.disabled = true; // until the setting is read
  label.append(input, document.createTextNode("QA at sprint end"));
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var help = el("p", "small settings-help settings-effect",
                "On: closing a sprint adds a QA task for the QA squad, which tests what the sprint delivered and files bugs. " +
                "Off: no QA tasks; the squad and its history stay.");
  help.id = "set-qa-help";
  var dl = el("dl", "settings-facts settings-qa-facts");
  var squad = fact(dl, "Squad"), scope = fact(dl, "Scope");
  var how = el("p", "muted small settings-help", "To change the squad or its scope, run ");
  how.append(el("code", "mono", "pm project set --qa-squad NAME --qa-scope GLOB"), document.createTextNode("."));
  var error = el("p", "field-error");
  error.id = "set-qa-err";
  error.hidden = true;
  input.setAttribute("aria-describedby", help.id + " " + error.id);
  wrap.append(top, help, dl, how, error);
  row = { wrap: wrap, input: input, state: stateEl, error: error, squad: squad, scope: scope, for: null };
  input.addEventListener("change", save);
  return wrap;
}

function render(p) {
  if (!row) return;
  if (row.for !== p.name) {
    row.for = p.name;
    setState("", "");
    row.input.disabled = true;
    row.squad.textContent = row.scope.textContent = "…";
  }
  var c = cfg[p.name];
  if (!c) fetchFor(p.name);
  else if (c !== "loading") show(c);
}

// A qa.* pref or a squad changed (the CLI, another tab): read it again.
function onEvents(events) {
  (events || []).forEach(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    var qaPref = /^pref_(set|unset)$/.test(e.kind || "") && /^qa\./.test(String(d.key || ""));
    if ((qaPref || e.kind === "squad") && cfg[e.project] && cfg[e.project] !== "loading") delete cfg[e.project];
  });
  var p = settingsProject();
  if (p && row && state.view === "settings" && !cfg[p.name]) fetchFor(p.name);
}

projectRow({ after: "test_cmd", build: build, render: render });

feature({ name: "settings-qa", order: 370, onEvents: onEvents });
