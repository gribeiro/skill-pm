// PM local board: Settings > Project. Every field `pm project set` can
// change, for the project picked in the header. Each field saves on its own
// (a text field when it loses focus or on Enter, a switch, number or select
// when it changes) through POST /api/projects/<name>, which checks values as
// the CLI does and logs the change with source local-board; the field then
// says "Saved" or shows the server's error under it. A poll that brings new
// values updates the fields the user isn't editing. The project id is
// shown read-only with the `pm project rename` command; other modules add
// rows with projectRow() (the QA switch, settings-qa.js).
import { $, api, el, enc, feature, state, ui } from "/core.js";
import { settingsProject, settingsSection, settingsUrl, storeProject } from "/settings.js";
import { enabledModels, loadModels } from "/settings-models.js";

// kind: text | textarea | switch | number | model. `effect` is the one line a
// switch that changes what the PM does on its own carries. `group` starts a
// group of fields with a heading (one long flat list was hard to scan).
var FIELDS = [
  { key: "goal", label: "Goal", kind: "textarea", rows: 3, group: "What the PM works from",
    help: "What the PM is working towards. It plans tasks from this." },
  { key: "conventions", label: "Conventions", kind: "textarea", rows: 4,
    help: "Rules every worker gets in its brief." },
  { key: "base", label: "Base branch", kind: "text", mono: true, group: "Branches and merging",
    help: "Workers branch from it and the PM merges into it." },
  { key: "test_cmd", label: "Test command", kind: "text", mono: true,
    help: "Run on each branch before it is merged. Leave it empty to skip." },
  // The QA switch (settings-qa.js) goes after the test command, through
  // projectRow(): it has its own route.
  { key: "auto_merge", label: "Merge without asking", kind: "switch",
    effect: "On: the PM merges a branch that passes review by itself. Off: the branch waits in Review, owned by you, until you say merge." },
  { key: "auto_push", label: "Push after each merge", kind: "switch",
    effect: "On: the PM pushes the base branch to its remote after every merge, without asking. A failed push pauses this until you turn it on again." },
  { key: "prefers_pr", label: "Use pull requests", kind: "switch",
    help: "The PM asks before its first push, then opens a pull request for each task instead of merging it locally." },
  { key: "max_workers", label: "Workers at once", kind: "number", min: 1, max: 99, group: "Workers and the PM",
    help: "How many workers the PM runs at the same time." },
  { key: "worker_model", label: "Worker model", kind: "model",
    help: "The model workers run on. Add or turn on models under " },
  { key: "archive_after_days", label: "Archive done tasks after", kind: "number", min: 0, max: 3650, unit: "days", group: "Archive",
    help: "How long a done task stays on the board. 0 keeps them." }
];
var DEFAULTS = { auto_merge: true, auto_push: false, prefers_pr: false, max_workers: 6,
                 worker_model: "opus", archive_after_days: 14 };

var rows = {};        // key -> {input, state, error}
var saving = {};      // key -> true while its request is out
var builtFor = null;  // project name the inputs were filled for
var pickerBox = null, formBox = null, pickerFor = null, idBox = null;
var EXTRA = [];       // projectRow() specs

// A row other modules add to the form: {after: field key, build() -> node,
// render(project)}. Registered at import, before the section is built.
export function projectRow(spec) { EXTRA.push(spec); }

function value(p, key) {
  var v = p[key];
  if (v === null || v === undefined) v = DEFAULTS[key] !== undefined ? DEFAULTS[key] : "";
  if (key in { auto_merge: 1, auto_push: 1, prefers_pr: 1 }) return !!v;
  return v;
}

function inputValue(f, input) {
  if (f.kind === "switch") return input.checked;
  if (f.kind === "number") return input.value.trim() === "" ? input.value : Number(input.value);
  return input.value;
}

function show(f, input, v) {
  if (f.kind === "switch") { if (input.checked !== v) input.checked = v; return; }
  if (f.kind === "model") fillModels(input, String(v));
  if (input.value !== String(v)) input.value = String(v);
}

function fillModels(sel, want) {
  var names = enabledModels().map(function (m) { return m.name; });
  if (want && names.indexOf(want) < 0) names.unshift(want);
  var have = Array.prototype.map.call(sel.options, function (o) { return o.value; });
  if (have.join("\n") === names.join("\n")) return;
  sel.textContent = "";
  names.forEach(function (n) {
    var m = enabledModels().filter(function (x) { return x.name === n; })[0];
    var id = m && m.model_id && m.model_id !== n ? " (" + m.model_id + ")" : "";
    sel.append(new Option(m ? n + id : n + " (not on: see Models)", n));
  });
}

function setState(r, text, err) {
  r.state.textContent = text;
  r.error.hidden = !err;
  r.error.textContent = err || "";
  if (err) r.input.setAttribute("aria-invalid", "true");
  else r.input.removeAttribute("aria-invalid");
}

function save(f) {
  var p = settingsProject(), r = rows[f.key];
  if (!p) return;
  if (saving[f.key]) { r.queued = true; return; }
  var v = inputValue(f, r.input);
  if (v === value(p, f.key) && !r.error.textContent) return;
  var body = {};
  body[f.key] = v;
  saving[f.key] = true;
  setState(r, "Saving…", "");
  api("POST", "/api/projects/" + enc(p.name), body).then(function (row) {
    saving[f.key] = false;
    storeProject(row);
    r.dirty = false;
    setState(r, row.push_resumed ? "Saved. Pushing resumed." : "Saved", "");
    ui.render();
    r.input.dispatchEvent(new CustomEvent("pm-draft-saved", { bubbles: true })); // stale.js: not a draft now
    if (r.queued) { r.queued = false; save(f); }
  }, function (err) {
    saving[f.key] = false;
    r.queued = false;
    setState(r, "Not saved", err.message);
    if (f.kind === "switch" || f.kind === "model") { r.dirty = false; show(f, r.input, value(p, f.key)); }
  });
}

function fieldRow(f) {
  var id = "set-" + f.key.replace(/_/g, "-");
  var wrap = el("div", "settings-field settings-" + f.kind);
  var label = el("label", null, f.label);
  label.htmlFor = id;
  var input;
  if (f.kind === "textarea") { input = el("textarea"); input.rows = f.rows; }
  else if (f.kind === "model") input = el("select");
  else {
    input = el("input");
    input.type = f.kind === "switch" ? "checkbox" : f.kind === "number" ? "number" : "text";
    if (f.kind === "number") { input.min = f.min; input.max = f.max; input.step = 1; input.inputMode = "numeric"; }
    if (f.kind === "text") { input.autocomplete = "off"; input.spellcheck = false; }
  }
  input.id = id;
  if (f.mono) input.className = "mono";
  // A switch that changes what the PM does on its own says so in a line
  // set off from plain help (css/210-settings.css, .settings-effect).
  var help = el("p", f.effect ? "small settings-help settings-effect" : "muted small settings-help");
  help.id = id + "-help";
  help.textContent = f.effect || f.help;
  if (f.kind === "model") {
    var a = el("a", null, "Models");
    a.href = settingsUrl("models");
    a.dataset.route = "";
    help.append(a, document.createTextNode("."));
  }
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  var error = el("p", "field-error");
  error.id = id + "-err";
  error.hidden = true;
  input.setAttribute("aria-describedby", help.id + " " + error.id);
  var top = el("div", "settings-field-top");
  if (f.kind === "switch") { label.prepend(input); top.append(label, stateEl); }
  else {
    top.append(label, stateEl);
  }
  wrap.append(top);
  if (f.kind !== "switch") {
    if (f.unit) {
      var line = el("div", "settings-unit");
      line.append(input, el("span", "muted", f.unit));
      wrap.append(line);
    } else wrap.append(input);
  }
  wrap.append(help, error);
  var r = rows[f.key] = { input: input, state: stateEl, error: error, dirty: false };
  input.addEventListener("input", function () { r.dirty = true; if (r.state.textContent === "Saved") r.state.textContent = ""; });
  input.addEventListener("change", function () { r.dirty = true; save(f); });
  if (f.kind === "text" || f.kind === "number") {
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save(f); }
      else if (e.key === "Escape" && r.dirty) {
        // Back to the saved value; the Esc stops here.
        e.preventDefault();
        e.stopPropagation();
        var p = settingsProject();
        r.dirty = false;
        if (p) show(f, input, value(p, f.key));
        setState(r, "", "");
      }
    });
  }
  return wrap;
}

function build(box) {
  pickerBox = el("div", "settings-pick");
  pickerBox.hidden = true;
  formBox = el("div", "settings-form");
  // The project id: read-only (renaming it touches every task id).
  idBox = el("div", "settings-field");
  var idLine = el("p", "settings-label", "Project id ");
  idLine.append(el("code", "mono settings-id"));
  var idHelp = el("p", "muted small settings-help", "What pm commands and task ids use. To change it, run ");
  idHelp.append(el("code", "mono"), document.createTextNode(" (try it with --dry-run first)."));
  idBox.append(idLine, idHelp);
  formBox.append(idBox);
  var group = formBox;
  FIELDS.forEach(function (f) {
    if (f.group) {
      group = el("section", "settings-group");
      var h = el("h4", "settings-group-title", f.group);
      h.id = "set-group-" + f.key.replace(/_/g, "-");
      group.setAttribute("aria-labelledby", h.id);
      group.append(h);
      formBox.append(group);
    }
    group.append(fieldRow(f));
    EXTRA.forEach(function (x) { if (x.after === f.key) group.append(x.build()); });
  });
  box.append(el("p", "muted settings-intro", "The brief the PM works from for this project. It reads these again before each decision, so a change applies from its next step."),
             pickerBox, formBox);
}

// "All projects" in the header: pick one here (it drives the header's picker).
function renderPicker() {
  var sig = (state.ready ? "1" : "0") + state.projects.map(function (p) { return p.name; }).join("\n");
  if (sig === pickerFor) return;
  pickerFor = sig;
  pickerBox.textContent = "";
  if (!state.projects.length) {
    pickerBox.append(el("p", "muted", state.ready ? "No projects yet." : "Loading…"));
    return;
  }
  var label = el("label", null, "Project to change");
  var sel = el("select");
  sel.id = "set-project-pick";
  label.htmlFor = sel.id;
  sel.append(new Option("Choose a project", ""));
  state.projects.forEach(function (p) { sel.append(new Option(p.name, p.name)); });
  sel.addEventListener("change", function () {
    var head = $("project");
    if (!sel.value || !head) return;
    head.value = sel.value;
    head.dispatchEvent(new Event("change", { bubbles: true }));
  });
  pickerBox.append(label, sel);
}

function render() {
  var p = settingsProject();
  var none = !p;
  pickerBox.hidden = !none;
  formBox.hidden = none;
  if (none) renderPicker();
  if (none) { builtFor = null; return; }
  var fresh = builtFor !== p.name;
  builtFor = p.name;
  if (fresh) {
    idBox.querySelector(".settings-id").textContent = p.name;
    idBox.querySelector(".settings-help code").textContent = "pm project rename " + p.name + " NEW";
  }
  EXTRA.forEach(function (x) { x.render(p); });
  FIELDS.forEach(function (f) {
    var r = rows[f.key];
    if (fresh) { r.dirty = false; setState(r, "", ""); }
    if (f.kind === "model") fillModels(r.input, String(value(p, f.key)));
    if (saving[f.key] || r.dirty || document.activeElement === r.input && f.kind !== "switch") return;
    show(f, r.input, value(p, f.key));
  });
}

settingsSection({ id: "project", title: "Project", order: 10,
                  keywords: "goal base branch test command time limit timeout qa conventions auto-merge auto-push pull request workers model archive id rename",
                  build: build, render: render,
                  show: function () { loadModels().then(function () { if (state.view === "settings") render(); }, function () {}); } });

feature({ name: "settings-project", order: 211 });
