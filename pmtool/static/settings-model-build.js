// PM local board: the markup of Settings > Models' add / edit form
// (settings-model-form.js holds its behaviour). buildModelForm(box, h)
// appends the form to `box` and returns its nodes; `h` holds the handlers
// (sync, submit, test(fetchList), saveKey, keyEnter, replace, cancelReplace,
// removeKey, close, say). Every provider gets the "Name in each host" boxes
// (f.alias[host kind]). The API key field is type=password,
// autocomplete=off and has no name, so no native submit could carry it.
import { el, feature } from "/core.js";
import { HOSTS, PROVIDER_LABEL } from "/settings-models.js";

var PRESETS = [["OpenAI", "openai", "https://api.openai.com/v1"],
               ["Ollama", "openai-compatible", "http://localhost:11434/v1"],
               ["LM Studio", "openai-compatible", "http://localhost:1234/v1"]];
export var BASE_HINT = { anthropic: "https://api.anthropic.com/v1", openai: "https://api.openai.com/v1",
                  "openai-compatible": "http://localhost:11434/v1" };
function field(id, label, input, help) {
  var wrap = el("div", "settings-field");
  wrap.dataset.field = id;
  var l = el("label", null, label);
  input.id = "mf-" + id;
  l.htmlFor = input.id;
  var err = el("p", "field-error");
  err.id = input.id + "-err";
  err.hidden = true;
  var desc = [err.id];
  wrap.append(l, input);
  if (help) {
    var h = el("p", "muted small settings-help", help);
    h.id = input.id + "-help";
    wrap.append(h);
    desc.unshift(h.id);
  }
  wrap.append(err);
  input.setAttribute("aria-describedby", desc.join(" "));
  return wrap;
}

function text(mono, placeholder) {
  var i = el("input");
  i.type = "text";
  i.autocomplete = "off";
  i.spellcheck = false;
  if (mono) i.className = "mono";
  if (placeholder) i.placeholder = placeholder;
  return i;
}

function btn(label, run, cls) {
  var b = el("button", cls || null, label);
  b.type = "button";
  b.addEventListener("click", run);
  return b;
}

export function buildModelForm(box, h) {
  var f = {}, wrap = {};
  var card = el("section", "model-form");
  card.setAttribute("aria-labelledby", "mf-title");
  var title = el("h4", null, "Add a model");
  title.id = "mf-title";
  title.tabIndex = -1;
  card.append(title);

  var fs = el("fieldset", "mf-providers");
  fs.append(el("legend", null, "Provider"));
  Object.keys(PROVIDER_LABEL).forEach(function (p) {
    var l = el("label", "mf-radio"), r = el("input");
    r.type = "radio"; r.name = "mf-provider"; r.value = p;
    r.addEventListener("change", h.sync);
    l.append(r, document.createTextNode(" " + PROVIDER_LABEL[p]));
    fs.append(l);
  });
  var presets = el("div", "mf-presets");
  presets.setAttribute("role", "group");
  presets.setAttribute("aria-label", "Presets");
  presets.append(el("span", "muted small", "Presets:"));
  PRESETS.forEach(function (pr) {
    presets.append(btn(pr[0], function () {
      card.querySelector('input[name="mf-provider"][value="' + pr[1] + '"]').checked = true;
      f.base_url.value = pr[2];
      h.sync();
      h.say(pr[0] + " preset: base URL " + pr[2]);
    }));
  });
  fs.append(presets);
  card.append(fs);

  f.name = text(true, "gpt-4o");
  wrap.name = field("name", "Name", f.name, "How the PM and the CLI refer to it (pm project set --worker-model NAME).");
  f.model_id = text(true);
  f.model_id.setAttribute("list", "mf-ids");
  wrap.model_id = field("model_id", "Model id", f.model_id, "The provider's id for the model.");
  var ids = el("datalist");
  ids.id = "mf-ids";
  var fetchB = btn("Fetch models", function () { h.test(true); });
  wrap.model_id.querySelector("input").after(fetchB, ids);
  f.base_url = text(true);
  wrap.base_url = field("base_url", "Base URL", f.base_url, "Leave it empty for the provider's usual address.");

  f.key = el("input");
  f.key.type = "password";
  f.key.autocomplete = "off";
  f.key.spellcheck = false;
  wrap.key = field("key", "API key", f.key);
  var saveK = btn("Save key", h.saveKey), cancelK = btn("Cancel", h.cancelReplace);
  wrap.key.querySelector("input").after(cancelK, saveK);  // the confirming button last
  var hint = el("div", "mf-key-hint"), hintText = el("span");
  var replace = btn("Replace", h.replace);
  hint.append(hintText, replace, btn("Remove", h.removeKey, "danger"));
  var where = el("p", "muted small settings-help");
  var keybox = el("div", "mf-keybox");
  keybox.append(hint, wrap.key, where);
  wrap.keybox = keybox;

  var envLabel = el("label", "mf-check");
  f.useEnv = el("input");
  f.useEnv.type = "checkbox";
  f.useEnv.addEventListener("change", function () { h.sync(); if (f.useEnv.checked) f.api_key_env.focus(); });
  envLabel.append(f.useEnv, document.createTextNode(" Use an environment variable instead"));
  wrap.envbox = el("div", "settings-field");
  wrap.envbox.append(envLabel);
  f.api_key_env = text(true, "OPENAI_API_KEY");
  wrap.api_key_env = field("api_key_env", "Variable name", f.api_key_env, "Its value is used when it is set in the PM's environment, and wins over a saved key.");

  f.command = text(true, "my-runner --model {model}");
  wrap.command = field("command", "Command", f.command, "What the PM runs to start a worker on this model.");
  f.runner = text(true);
  wrap.runner = field("runner", "Runner name (optional)", f.runner);
  f.options = el("textarea");
  f.options.rows = 3;
  f.options.className = "mono";
  f.options.spellcheck = false;
  wrap.options = field("options", "Other options (JSON)", f.options, "Stored in plain text: never put a key here.");

  // Name in each host (options.host_alias, docs/routing.md): for every
  // provider, one optional box per host.
  var hosts = el("fieldset", "mf-hosts");
  hosts.append(el("legend", null, "Name in each host"));
  var hostHelp = el("p", "muted small settings-help", "The name this model has in that host's own sub-agent tool; " +
    "leave empty if the host can't run it. In Claude Code, a model with the agent runner needs none: its model id is the name.");
  hostHelp.id = "mf-hosts-help";
  hosts.setAttribute("aria-describedby", hostHelp.id);
  hosts.append(hostHelp);
  f.alias = {};
  HOSTS.forEach(function (hk) {
    f.alias[hk[0]] = text(true);
    var w = field("alias-" + hk[0], hk[1], f.alias[hk[0]]);
    w.dataset.field = "host_alias." + hk[0];
    hosts.append(w);
  });
  wrap.hosts = hosts;

  var on = el("label", "mf-check");
  f.enabled = el("input");
  f.enabled.type = "checkbox";
  on.append(f.enabled, document.createTextNode(" On (workers can use it)"));
  var general = el("p", "field-error");
  general.setAttribute("role", "alert");
  general.hidden = true;
  general.tabIndex = -1;
  var result = el("p", "model-result");
  result.setAttribute("role", "status");
  var save = btn("Add model", h.submit, "primary");
  var test = btn("Test", function () { h.test(false); });
  var acts = el("div", "row mf-actions");
  acts.append(test, btn("Close", h.close), save);  // primary last (direction.md)
  card.append(wrap.name, wrap.model_id, wrap.base_url, wrap.envbox, wrap.api_key_env, keybox,
              wrap.command, wrap.runner, wrap.options, hosts, on, general, acts, result);
  // Typing in a field clears its error.
  card.addEventListener("input", function (e) {
    var w = e.target.closest ? e.target.closest(".settings-field") : null;
    var err = w && w.querySelector(".field-error");
    if (!err || err.hidden) return;
    err.hidden = true;
    err.textContent = "";
    e.target.removeAttribute("aria-invalid");
  });
  card.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.tagName === "INPUT" && e.target.type !== "checkbox" && e.target.type !== "radio") {
      e.preventDefault();
      if (e.target === f.key) h.keyEnter(); else h.submit();
    } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); h.close(); }
  });
  box.append(card);
  return { box: card, f: f, wrap: wrap, title: title, save: save, test: test, fetch: fetchB, ids: ids,
           result: result, general: general, keyHint: hint, keyHintText: hintText, keyReplace: replace,
           saveKey: saveK, cancelKey: cancelK, where: where };
}


feature({ name: "settings-model-build", order: 215 });
