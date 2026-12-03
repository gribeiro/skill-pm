// PM local board: the add / edit form of Settings > Models.
//   - a provider picker (Anthropic, OpenAI, OpenAI-compatible / local,
//     Custom command) that shows only the fields that provider needs, and
//     presets (OpenAI, Ollama, LM Studio) that fill the provider and base URL;
//   - name (when adding), model id with "Fetch models" (the provider's list,
//     from the Test route's model_ids), base URL, "Use an environment
//     variable instead", the command, runner and options of a custom one;
//   - the API key: a write-only password field. Its value is read once, sent
//     in the one PUT /api/models/<name>/key and cleared from the field at
//     that moment; it is never kept in a variable past that request, nor in
//     localStorage, the URL or a log. Afterwards the form shows only "Key
//     saved, ends in abcd" with Replace and Remove;
//   - Test (inline result), Save, Cancel. The server's errors go under the
//     field they are about (its `field`, else read from the message);
//   - the Codex choice (settings-model-codex.js): preset codex, no key, an
//     optional model id, the full-access sentence and "Find Codex's models".
import { api, el, enc, errorText, feature } from "/core.js";
import { announce } from "/keys.js";
import { HOSTS, backendText, loadModels, modelsData, recordTest, renderList, storeModel, testText, thisComputer } from "/settings-models.js";
import { BASE_HINT, buildModelForm } from "/settings-model-build.js";
import { PROGRAM_CHOICES, buildCodex, isCodex, runsAProgram } from "/settings-model-codex.js";

var NAME_RE = /^[A-Za-z0-9._:-]{1,64}$/, ALIAS_RE = NAME_RE, ENV_RE = /^[A-Z_][A-Z0-9_]{0,127}$/, RUNNER_RE = /^[a-z0-9._-]{0,32}$/;

var form = null;   // {box, model (null when adding), f: field nodes, done, replacing}

// ------------------------------------------------------------ errors

// Which field an API error is about: its `field`, else read from the text.
export function errorField(err) {
  if (err.field) return err.field === "key" ? "key" : err.field;
  var m = String(err.message || "");
  // "the name in Codex must be ...", "this name in Codex looks like ...".
  var host = HOSTS.filter(function (h) { return m.indexOf("name in " + h[1]) >= 0; })[0];
  if (host) return "host_alias." + host[0];
  if (/host_alias/.test(m)) return "host_alias." + HOSTS[0][0];
  if (/API key/i.test(m)) return "key";
  if (/model name|already exists/.test(m)) return "name";
  if (/model id|model_id/.test(m)) return "model_id";
  if (/base URL|base_url/i.test(m)) return "base_url";
  if (/api_key_env/.test(m)) return "api_key_env";
  if (/option|JSON/.test(m)) return "options";
  if (/runner/.test(m)) return "runner";
  if (/provider|preset/.test(m)) return "provider";
  return null;
}

function setError(name, msg) {
  var wrap = form.box.querySelector('[data-field="' + name + '"]');
  var input = wrap && wrap.querySelector("input, select, textarea");
  if (!wrap || !input || wrap.hidden) { form.general.textContent = msg; form.general.hidden = false; return null; }
  var e = wrap.querySelector(".field-error");
  e.textContent = msg;
  e.hidden = false;
  input.setAttribute("aria-invalid", "true");
  return input;
}

function clearErrors() {
  form.box.querySelectorAll(".field-error").forEach(function (e) { e.hidden = true; e.textContent = ""; });
  form.box.querySelectorAll('[aria-invalid="true"]').forEach(function (n) { n.removeAttribute("aria-invalid"); });
  form.general.hidden = true;
  form.general.textContent = "";
}

// ------------------------------------------------------------ the form

function provider() {
  var r = form.box.querySelector('input[name="mf-provider"]:checked');
  return r ? r.value : "openai";
}

function sync() {
  var p = provider(), f = form.f, codex = p === "codex", http = p !== "command" && !codex, env = http && f.useEnv.checked;
  var m = form.model, saved = !!(m && m.has_key), keyed = http || (codex && saved);  // a Codex model's key only to replace or remove
  form.box.querySelector(".mf-presets").hidden = !http || p === "anthropic";
  ["base_url", "envbox"].forEach(function (k) { form.wrap[k].hidden = !http; });
  form.wrap.keybox.hidden = !keyed;
  ["command", "runner", "options"].forEach(function (k) { form.wrap[k].hidden = p !== "command"; });
  f.base_url.placeholder = BASE_HINT[p] || "";
  form.wrap.api_key_env.hidden = !env;
  form.keyHint.hidden = !keyed || env || !saved || form.replacing;
  form.wrap.key.hidden = !keyed || env || (saved && !form.replacing);
  form.saveKey.hidden = !form.model || form.wrap.key.hidden;
  form.cancelKey.hidden = !form.replacing;
  form.keyHintText.textContent = saved ? "Key saved, ends in " + (m.key_hint || "…") : "";
  form.where.textContent = "The key is stored in " + backendText(modelsData().key_backend) +
    ", never in the board's database. Only its last 4 characters are shown.";
  form.fetch.hidden = !form.model || !http;
  form.test.hidden = !form.model;
  form.codex.show(codex, m);
  // A device on the network: no choice that runs a program, and no Save or
  // Test on a model that does (lan_rules.LOOPBACK_ONLY_WHEN).
  var local = thisComputer(), away = !local && (PROGRAM_CHOICES.indexOf(p) >= 0 || runsAProgram(m));
  form.box.querySelectorAll('input[name="mf-provider"]').forEach(function (r) {
    r.disabled = !local && PROGRAM_CHOICES.indexOf(r.value) >= 0 && !r.checked;
  });
  form.codex.away(!local, away);
  [form.save, form.test, form.fetch].forEach(function (b) { b.disabled = away; });
}

function fill(m) {
  var f = form.f, o = (m && m.options) || {};
  form.box.querySelectorAll('input[name="mf-provider"]').forEach(function (r) {
    r.checked = r.value === (isCodex(m) ? "codex" : m ? m.provider : thisComputer() ? "openai" : "anthropic");
  });
  f.name.value = m ? m.name : "";
  f.name.readOnly = !!m;
  f.model_id.value = m ? m.model_id : "";
  f.base_url.value = m ? m.base_url || "" : "";
  f.useEnv.checked = !!(m && m.api_key_env);
  f.api_key_env.value = m ? m.api_key_env || "" : "";
  f.command.value = typeof o.command === "string" ? o.command : "";
  var rest = Object.assign({}, o), names = o.host_alias && typeof o.host_alias === "object" ? o.host_alias : {};
  delete rest.command;
  delete rest.host_alias; // its own boxes
  HOSTS.forEach(function (h) { f.alias[h[0]].value = typeof names[h[0]] === "string" ? names[h[0]] : ""; });
  f.options.value = Object.keys(rest).length ? JSON.stringify(rest, null, 2) : "";
  f.runner.value = m ? m.runner || "" : "";
  f.enabled.checked = m ? !!m.enabled : true;
  f.key.value = "";
  form.replacing = false;
  form.title.textContent = m ? "Edit " + m.name : "Add a model";
  form.save.textContent = m ? "Save changes" : "Add model";
  form.result.textContent = "";
  form.ids.textContent = "";
  form.codex.reset();
  clearErrors();
  sync();
}

// The model's fields from the form, or null after showing what is wrong.
function values() {
  clearErrors();
  var f = form.f, p = provider(), out = { provider: p, model_id: f.model_id.value.trim(), enabled: f.enabled.checked };
  var bad = [];
  if (!form.model) {
    out.name = f.name.value.trim();
    if (!NAME_RE.test(out.name)) bad.push(["name", "A name of 1 to 64 letters, digits, '.', '_', ':' or '-'."]);
    else if (modelsData().models.some(function (x) { return x.name === out.name; })) bad.push(["name", "A model named " + out.name + " already exists."]);
  }
  if (!out.model_id && p !== "codex") bad.push(["model_id", "A model id is required."]);
  else if (/\s/.test(out.model_id)) bad.push(["model_id", "The model id can't contain spaces."]);
  if (p === "codex") {
    // Preset codex: provider openai, runner codex, sandbox none, no key.
    if (form.model) out.runner = "codex";
    else { delete out.provider; out.preset = "codex"; }
    if (form.model && form.model.provider === "command") out.options = {};
  } else if (p !== "command") {
    if (isCodex(form.model)) out.runner = "";
    out.base_url = f.base_url.value.trim();
    if (out.base_url && !/^https?:\/\/[^\s\/@]+/.test(out.base_url)) bad.push(["base_url", "An http:// or https:// URL with a host, without a user name or password."]);
    out.api_key_env = f.useEnv.checked ? f.api_key_env.value.trim() : "";
    if (f.useEnv.checked && !ENV_RE.test(out.api_key_env)) bad.push(["api_key_env", "A variable name in capitals, digits and '_', such as OPENAI_API_KEY."]);
    if (form.model && form.model.provider === "command") out.options = {};
  } else {
    var opts = {};
    if (f.options.value.trim()) {
      try { opts = JSON.parse(f.options.value); } catch (e) { opts = null; }
      if (!opts || typeof opts !== "object" || Array.isArray(opts)) { bad.push(["options", "Options must be a JSON object, such as {\"timeout\": 60}."]); opts = {}; }
    }
    if (f.command.value.trim()) opts.command = f.command.value.trim();
    else bad.push(["command", "The command that runs a worker is required."]);
    out.options = opts;
    out.runner = f.runner.value.trim();
    if (!RUNNER_RE.test(out.runner)) bad.push(["runner", "Up to 32 lowercase letters, digits, '.', '_' or '-'."]);
    out.base_url = "";
    out.api_key_env = "";
  }
  // Name in each host: merged into the options the model already has (an
  // HTTP provider's are otherwise kept as they are).
  var alias = {};
  HOSTS.forEach(function (h) {
    var v = f.alias[h[0]].value.trim();
    if (!v) return;
    if (!ALIAS_RE.test(v)) bad.push(["host_alias." + h[0], "1 to 64 letters, digits, '.', '_', ':' or '-'."]);
    alias[h[0]] = v;
  });
  if (!out.options) out.options = Object.assign({}, (form.model && form.model.options) || {});
  delete out.options.host_alias;
  if (Object.keys(alias).length) out.options.host_alias = alias;
  if (!bad.length) return out;
  var first = null;
  bad.forEach(function (b) { var n = setError(b[0], b[1]); first = first || n; });
  if (first) first.focus();
  return null;
}

// The only place the key is read: into this request's body, after which the
// field is emptied. Resolves to the model view, or null without a key typed.
function sendKey(name) {
  var input = form.f.key;
  if (form.wrap.key.hidden || !input.value) return Promise.resolve(null);
  var body = { key: input.value };
  input.value = "";
  var req = api("PUT", "/api/models/" + enc(name) + "/key", body);
  body.key = null;
  body = null;
  return req;
}

function busy(on) {
  form.box.querySelectorAll("button, input, textarea").forEach(function (n) {
    if (on) { n.dataset.was = n.disabled ? "1" : ""; n.disabled = true; }
    else if (n.dataset.was !== undefined) { n.disabled = n.dataset.was === "1"; delete n.dataset.was; }
  });
}

function fail(err) {
  var n = setError(errorField(err) || "general", err.message);
  if (n) n.focus(); else form.general.focus();
  announce(errorText("Not saved: ", err));
}

function submit() {
  var v = values();
  if (!v) return;
  var adding = !form.model;
  var path = adding ? "/api/models" : "/api/models/" + enc(form.model.name);
  if (!adding) delete v.name;
  busy(true);
  api("POST", path, v).then(function (m) {
    form.model = m;
    storeModel(m);
    return sendKey(m.name).then(function (k) { if (k) { form.model = k; storeModel(k); } return form.model; },
      function (err) { fill(form.model); throw err; });
  }).then(function (m) {
    busy(false);
    fill(m);
    form.result.textContent = adding ? "Added " + m.name + "." : "Saved.";
    announce(adding ? "Added " + m.name : "Saved " + m.name);
    if (adding) form.title.focus();
    if (form.done) form.done(m);
  }, function (err) { busy(false); sync(); fail(err); });
}

function saveKey() {
  if (!form.f.key.value) { setError("key", "Paste the key first."); form.f.key.focus(); return; }
  clearErrors();
  busy(true);
  var name = form.model.name;
  sendKey(name).then(function (m) {
    busy(false);
    form.model = m;
    form.replacing = false;
    storeModel(m);
    sync();
    form.keyReplace.focus();
    announce("Key saved for " + name);
  }, function (err) { busy(false); sync(); fail(err); form.f.key.focus(); });
}

function removeKey() {
  busy(true);
  api("DELETE", "/api/models/" + enc(form.model.name) + "/key").then(function (m) {
    busy(false);
    form.model = m;
    storeModel(m);
    sync();
    form.f.key.focus();
    announce("Key removed");
  }, function (err) { busy(false); sync(); fail(err); });
}

function runTest(fetchList) {
  var name = form.model.name;
  form.result.textContent = fetchList ? "Asking the provider for its models…" :
    isCodex(form.model) ? "Checking the codex program, its login and its catalog…" : "Testing…";
  busy(true);
  api("POST", "/api/models/" + enc(name) + "/test", {}).then(function (r) {
    busy(false);
    recordTest(name, r);
    var ids = r.model_ids || [];
    if (fetchList) {
      form.ids.textContent = "";
      ids.forEach(function (id) { form.ids.append(new Option(id, id)); });
      form.result.textContent = r.ok ? ids.length + (ids.length === 1 ? " model" : " models") +
        " found. Pick one in the Model id field." : testText(r);
    } else form.result.textContent = testText(r);
    form.result.className = "model-result " + (r.ok ? "test-ok" : "test-bad");
    storeModel(form.model);
  }, function (err) { busy(false); form.result.textContent = errorText("Failed: ", err); form.result.className = "model-result test-bad"; });
}

var HANDLERS = {
  sync: function () { sync(); },
  submit: function () { submit(); },
  test: function (fetchList) { runTest(fetchList); },
  saveKey: function () { saveKey(); },
  keyEnter: function () { if (form.model) saveKey(); else submit(); },
  replace: function () { form.replacing = true; sync(); form.f.key.focus(); },
  cancelReplace: function () { form.replacing = false; form.f.key.value = ""; sync(); form.keyReplace.focus(); },
  removeKey: function () { removeKey(); },
  close: function () { closeModelForm(); },
  refresh: function () { loadModels(true).then(function () { renderList(); }, function () {}); },
  say: function (msg) { announce(msg); }
};

export function openModelForm(box, model, done) {
  if (!form || form.box.parentNode !== box) {
    box.textContent = "";
    form = buildModelForm(box, HANDLERS);
    form.codex = buildCodex(form, HANDLERS);
  }
  form.model = model ? Object.assign({}, model) : null;
  form.done = done;
  form.opener = document.activeElement;
  form.box.hidden = false;
  fill(form.model);
  form.box.scrollIntoView({ block: "nearest" });
  (model ? form.f.model_id : form.box.querySelector('input[name="mf-provider"]:checked')).focus();
}

// Close the form (only if it shows `name`, when given); focus goes back to
// the button that opened it.
export function closeModelForm(name) {
  if (!form || form.box.hidden || (name && (!form.model || form.model.name !== name))) return;
  form.f.key.value = "";
  form.box.hidden = true;
  var back = form.opener;
  form.model = null;
  if (back && back.isConnected) back.focus();
  else { var add = document.getElementById("model-add"); if (add) add.focus(); }
}

feature({ name: "settings-model-form", order: 214 });
