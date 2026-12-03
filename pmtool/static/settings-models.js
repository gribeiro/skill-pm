// PM local board: Settings > Models. The worker-model registry (GET
// /api/models): one row per model with its provider, model id, whether it is
// on, its key state ("Key saved, ends in abcd", "No key", "Uses $VAR"), the
// hosts whose sub-agent tool runs it ("Claude Code as opus"), the last
// Test result of this page and, for a model Codex's catalog gave, "unverified:
// from Codex's catalog, no run yet" until a run on it succeeds; actions to turn it on or off, Test,
// Edit, "Use for workers" (the project's worker model) and Remove (the
// server's reason is shown when it refuses, e.g. a model in use). Add and
// Edit open the form in settings-model-form.js. The list is rebuilt only
// when what it shows changed, and focus goes back to the same control.
// No key ever reaches this module: the API returns has_key and key_hint only.
import { api, el, enc, errorText, feature, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { settingsProject, settingsSection, storeProject } from "/settings.js";
import { closeModelForm, openModelForm } from "/settings-model-form.js";
import { codexTestText, isCodex, rowLocalOnly, runsAProgram } from "/settings-model-codex.js";

export var PROVIDER_LABEL = { anthropic: "Anthropic", openai: "OpenAI",
                              "openai-compatible": "OpenAI-compatible / local", command: "Custom command" };
// [host kind, label]: the hosts whose own sub-agent tool can run a model
// (options.host_alias, docs/routing.md).
export var HOSTS = [["claude-code", "Claude Code"], ["codex", "Codex"], ["antigravity", "Antigravity"]];
var data = { models: [], key_backend: "", this_computer: true }, loaded = false, inflight = null;
var tests = {};      // name -> {ok, text} from this page's last Test
var rowUi = {};      // name -> {busy, confirm, error}
var listEl = null, drawn = null, emptyEl = null, addBtn = null, formBox = null;

export function loadModels(force) {
  if (inflight) return inflight;
  if (loaded && !force) return Promise.resolve(data);
  inflight = api("GET", "/api/models").then(function (d) {
    data = { models: (d && d.models) || [], key_backend: (d && d.key_backend) || "",
             this_computer: !d || d.this_computer !== false };
    loaded = true;
    inflight = null;
    return data;
  }, function (err) { inflight = null; throw err; });
  return inflight;
}

export function modelsData() { return data; }
// False for a device on the network (GET /api/models' this_computer).
export function thisComputer() { return data.this_computer !== false; }
export function enabledModels() { return data.models.filter(function (m) { return m.enabled; }); }

// Where keys go, from GET /api/models' key_backend.
export function backendText(b) {
  return b === "keychain" ? "the macOS Keychain" : b === "file" ? "a private file on this machine" : "this machine's secret store";
}

export function keyState(m) {
  if (m.runner === "agent") return "No key needed: runs as the host's sub-agent";
  if (m.provider === "command") return "No key: runs a command";
  if (isCodex(m) && !m.has_key) return "No key needed: uses the codex program's own login";
  var parts = [];
  if (m.api_key_env) parts.push("Uses $" + m.api_key_env);
  if (m.has_key) parts.push("Key saved" + (m.key_hint ? ", ends in " + m.key_hint : ""));
  return parts.join(". ") || "No key";
}

// "Claude Code as opus, Codex as gpt-5-codex": each host whose sub-agent
// tool runs `m` (its options.host_alias name; in Claude Code, a model with
// the agent runner by its model id), as routing.host_alias reads it.
export function hostsText(m) {
  var names = (m.options && typeof m.options.host_alias === "object" && m.options.host_alias) || {};
  var out = HOSTS.map(function (h) {
    var n = typeof names[h[0]] === "string" && names[h[0]].trim();
    if (!n && h[0] === "claude-code" && m.runner === "agent") n = m.model_id || m.name;
    return n ? h[1] + " as " + n : null;
  }).filter(Boolean);
  return out.join(", ") || "No host (pm worker launch only)";
}

// A model `pm model discover codex` registered (options.discovered), as
// pm model show says it: unverified until a run on it exits 0.
export function verifiedText(m) {
  var d = m.options && m.options.discovered;
  if (!d || typeof d !== "object") return "";
  return d.verified === true ? "verified: a run succeeded" : "unverified: from Codex's catalog, no run yet";
}

// One line for a test result (POST /api/models/<name>/test).
export function testText(r) {
  if (r.runner === "codex") return codexTestText(r);
  if (!r.ok) return "Failed: " + (r.error || "unknown error");
  var out = "Works";
  if (r.status) out += ": HTTP " + r.status;
  if (r.model_listed === true) out += ", model listed";
  else if (r.model_listed === false) out += ", but its model id is not in the provider's list";
  if (r.note) out += " (" + r.note + ")";
  return out;
}

export function recordTest(name, r) { tests[name] = { ok: !!r.ok, text: testText(r) }; }

// The model as the API answered it (add, edit, key): into the list.
export function storeModel(m) {
  var i = data.models.map(function (x) { return x.name; }).indexOf(m.name);
  var row = Object.assign({}, m);
  ["backend", "key_deleted"].forEach(function (k) { delete row[k]; });
  if (i >= 0) data.models[i] = Object.assign({}, data.models[i], row);
  else data.models.push(row);
  data.models.sort(function (a, b) { return a.name < b.name ? -1 : 1; });
  renderList();
}

function workerModel() {
  var p = settingsProject();
  return p ? (p.worker_model || "opus") : null;
}

function button(text, key, run, cls) {
  var b = el("button", cls || null, text);
  b.type = "button";
  b.dataset.k = key;
  b.addEventListener("click", run);
  return b;
}

function setRow(name, patch) {
  rowUi[name] = Object.assign({}, rowUi[name] || {}, patch);
  renderList();
}

function act(name, method, path, body, ok) {
  setRow(name, { busy: true, error: "" });
  return api(method, path, body).then(function (res) {
    setRow(name, { busy: false, confirm: false });
    ok(res);
  }, function (err) { setRow(name, { busy: false, confirm: false, error: err.message }); });
}

function testModel(m) {
  act(m.name, "POST", "/api/models/" + enc(m.name) + "/test", {}, function (r) {
    recordTest(m.name, r);
    renderList();
    announce(m.name + ": " + tests[m.name].text);
  });
}

function setEnabled(m, on) {
  act(m.name, "POST", "/api/models/" + enc(m.name), { enabled: on }, function (row) {
    storeModel(row);
    announce(m.name + (on ? " turned on" : " turned off"));
  });
}

function useForWorkers(m) {
  var p = settingsProject();
  if (!p) return;
  act(m.name, "POST", "/api/projects/" + enc(p.name), { worker_model: m.name }, function (row) {
    storeProject(row);
    renderList();
    ui.render();
    announce("Workers in " + p.name + " now use " + m.name);
  });
}

function remove(m) {
  act(m.name, "DELETE", "/api/models/" + enc(m.name), undefined, function () {
    data.models = data.models.filter(function (x) { return x.name !== m.name; });
    delete tests[m.name];
    delete rowUi[m.name];
    closeModelForm(m.name);
    renderList();
    announce("Removed " + m.name);
    if (addBtn) addBtn.focus();
  });
}

function modelRow(m, worker) {
  var u = rowUi[m.name] || {}, t = tests[m.name];
  var li = el("li", "model-row" + (m.enabled ? "" : " is-off"));
  li.dataset.model = m.name;
  var head = el("div", "model-head");
  var h = el("h4", "model-name", m.name);
  h.id = "model-" + m.name.replace(/[^A-Za-z0-9_-]/g, "_") + "-h";
  head.append(h, el("span", "model-provider", isCodex(m) ? "Codex" : PROVIDER_LABEL[m.provider] || m.provider));
  if (m.name === worker) head.append(el("span", "model-badge", "Workers use this"));
  li.append(head);
  var facts = el("dl", "model-facts"), seen = verifiedText(m);
  [["Model id", m.model_id || "none", "mono"], ["Key", keyState(m)], ["Sub-agent in", hostsText(m)],
   ["Last test", t ? t.text : "Not tested yet", t ? (t.ok ? "test-ok" : "test-bad") : "muted"]]
    .concat(seen ? [["Verified", seen, seen.charAt(0) === "u" ? "muted" : null]] : [])
    .forEach(function (f) { facts.append(el("dt", null, f[0]), el("dd", f[2] || null, f[1])); });
  li.append(facts);

  var acts = el("div", "model-actions");
  var sw = el("label", "model-switch");
  var box = el("input");
  box.type = "checkbox";
  box.checked = !!m.enabled;
  box.disabled = !!u.busy;
  box.dataset.k = "on:" + m.name;
  box.addEventListener("change", function () { setEnabled(m, box.checked); });
  sw.append(box, document.createTextNode(" On"));
  acts.append(sw,
    button("Test", "test:" + m.name, function () { testModel(m); }),
    button("Edit", "edit:" + m.name, function () { openModelForm(formBox, m, done); }));
  if (worker !== null && m.name !== worker && m.enabled) {
    acts.append(button("Use for workers", "use:" + m.name, function () { useForWorkers(m); }));
  }
  if (!u.confirm) acts.append(button("Remove", "remove:" + m.name, function () { setRow(m.name, { confirm: true, error: "" }); }, "danger"));
  // A device on the network can't change a model that runs a program, nor
  // test a Codex one (it starts the program): the server refuses both.
  var away = !thisComputer() && runsAProgram(m);
  acts.querySelectorAll("button").forEach(function (b) {
    b.disabled = !!u.busy || (away && isCodex(m) && b.dataset.k === "test:" + m.name);
    b.setAttribute("aria-describedby", h.id);
  });
  if (away) {
    box.disabled = true;
    box.title = rowLocalOnly(m);
    li.append(el("p", "muted small model-local-only", rowLocalOnly(m)));
  }
  li.append(acts);
  if (u.confirm) {
    var c = el("div", "model-confirm");
    var keep = button("Keep", "no:" + m.name, function () { setRow(m.name, { confirm: false }); });
    // Keep, then the confirming Remove last, like every other confirm.
    c.append(el("p", null, "Remove " + m.name + "?" + (m.has_key ? " Its saved key is deleted too." : "")),
             keep,
             button("Remove", "yes:" + m.name, function () { remove(m); }, "danger"));
    // Escape is Keep (focus back on Remove), as on the other Settings confirms.
    c.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || u.busy) return;
      e.preventDefault();
      e.stopPropagation();
      keep.click();
    });
    li.append(c);
  }
  if (u.busy) li.append(el("p", "muted small", "Working…"));
  if (u.error) {
    var e = el("p", "field-error", u.error);
    e.setAttribute("role", "alert");
    li.append(e);
  }
  return li;
}

export function renderList() {
  if (!listEl) return;
  var worker = workerModel();
  var sig = JSON.stringify([data.models, worker, tests, rowUi]);
  emptyEl.hidden = !loaded || data.models.length > 0;
  if (sig === drawn) return;
  drawn = sig;
  var a = document.activeElement, k = a && listEl.contains(a) ? a.dataset.k : null;
  listEl.replaceChildren.apply(listEl, data.models.map(function (m) { return modelRow(m, worker); }));
  if (k) {
    var n = listEl.querySelector('[data-k="' + k.replace(/["\\]/g, "\\$&") + '"]');
    // The confirm row's buttons replace Remove: land on its Keep.
    if (!n && /^remove:/.test(k)) n = listEl.querySelector('[data-k="no:' + k.slice(7).replace(/["\\]/g, "\\$&") + '"]');
    if (!n && /^(yes|no):/.test(k)) n = listEl.querySelector('[data-k="remove:' + k.replace(/^(yes|no):/, "").replace(/["\\]/g, "\\$&") + '"]');
    if (n) n.focus({ preventScroll: true });
  }
}

// After the form saved, closed or removed a model.
function done(m) {
  if (m) storeModel(m);
  renderList();
}

function build(box) {
  box.append(el("p", "muted settings-intro", "Models the PM can run workers on. opus, sonnet and haiku run as Claude Code's sub-agents; a model with a name for Codex or Antigravity runs as theirs; others call their provider with an API key or run a command."));
  addBtn = button("Add a model", "add", function () { openModelForm(formBox, null, done); }, "primary");
  addBtn.id = "model-add";
  formBox = el("div", "model-form-box");
  emptyEl = el("p", "muted", "No models yet.");
  emptyEl.hidden = true;
  listEl = el("ul", "models-list");
  listEl.setAttribute("aria-label", "Models");
  var status = el("p", "muted small");
  status.id = "models-status";
  status.setAttribute("role", "status");
  box.append(addBtn, formBox, emptyEl, listEl, status);
}

function show() {
  var status = document.getElementById("models-status");
  if (!loaded) status.textContent = "Loading models…";
  loadModels(true).then(function () { status.textContent = ""; renderList(); },
                        function (err) { status.textContent = errorText("Couldn't load models: ", err); });
}

settingsSection({ id: "models", title: "Models", order: 30,
                  keywords: "models openai ollama lm studio local api key provider worker model",
                  build: build, show: show, render: renderList });

feature({ name: "settings-models", order: 213 });
