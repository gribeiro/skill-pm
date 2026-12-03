// PM local board: the Codex preset of Settings > Models' form
// (settings-model-form.js holds the form; this module its Codex parts).
//   - a "Codex (the codex program)" provider choice: no API key, an
//     optional model id, and the full-access sentence above the form's
//     buttons, so it is read before saving (pmtool/codex_sandbox.py);
//   - "Find Codex's models": POST /api/model-discover/codex (what pm model
//     discover codex lists: new, registered, name taken, can't register,
//     yours but not in the catalog) and, after a confirmation, POST
//     /api/model-discover/codex/register with the new names shown;
//   - codexTestText(r): the Test result of a Codex model (the program, its
//     version, the login, the catalog) for the form and the list.
import { api, el, errorText, feature } from "/core.js";
import { announce } from "/keys.js";

export var CODEX_LABEL = "Codex (the codex program)";
// codex_sandbox.CONFINES, word for word (tests/test_model_form_codex.py).
export var FULL_ACCESS = "A Codex worker runs with your full file and network access: only its brief's rules, pm's role checks and the review stand between it and the rest of your machine, as for a Claude worker.";
var ASKING = "Asking Codex for its models… It can take up to a minute; the rest of the board keeps working.";

// Does pm worker launch start `m` with the codex template (runner codex
// as set, no command of its own)? As pm model test decides it.
export function isCodex(m) {
  return !!m && m.runner === "codex" && !(m.options && m.options.command != null);
}

// Does pm worker launch start a program for `m` (the codex program or a
// command; an OpenAI model with no runner runs codex)? A device on the
// network can't add, change or test one (lan_rules.LOOPBACK_ONLY_WHEN).
// (Only the kinds that run a program; any other provider runs none here.)
var DEFAULT_KIND = { openai: "codex", "openai-compatible": "codex", command: "command" };
export function runsAProgram(m) {
  if (!m) return false;
  if (m.options && m.options.command != null) return true;
  var kind = m.runner || DEFAULT_KIND[m.provider];
  return kind === "codex" || kind === "command";
}
// The providers a device on the network can't choose, and why.
export var PROGRAM_CHOICES = ["openai", "openai-compatible", "codex", "command"];
export var LOCAL_ONLY = "On this computer only: OpenAI, OpenAI-compatible, Codex and Custom command models (they run the codex program or a command), and Find Codex's models.";
// A model row's line, for a device on the network.
export function rowLocalOnly(m) {
  return (isCodex(m) ? "Changed and tested" : "Changed") + " on this computer only: it runs " +
    (m.provider === "command" || (m.options && m.options.command != null) ? "a command." : "the codex program.");
}

// What the form says about a Codex model's sandbox (options.sandbox).
export function sandboxText(m) {
  var s = m && m.options && m.options.sandbox;
  if (!s || s === "none") return FULL_ACCESS;
  return "Sandbox " + s + ": a Codex worker on this model can't commit (Codex keeps .git read-only in its " + s +
    " sandbox" + (s === "read-only" ? ", and it can't change files" : "") + ").";
}

// One line for POST /api/models/<name>/test on a Codex model.
export function codexTestText(r) {
  if (!r.codex) return "Failed: " + (r.error || "the codex program was not found");
  var facts = [(r.version || "no version given") + " at " + r.codex];
  facts.push(r.login === "logged in" ? "logged in" : r.login === "not logged in" ? "not logged in" : "login not checked");
  if (r.in_catalog === true) facts.push("its model id is in Codex's catalog");
  else if (r.in_catalog === false) facts.push("but its model id is not in Codex's catalog");
  else if (r.in_catalog === null) facts.push("Codex did not give a model list" + (r.catalog ? " (" + r.catalog + ")" : ""));
  else facts.push("no model id: Codex uses its default");
  var out = (r.ok ? "Works: " : "Failed: ") + facts.join(", ");
  if (!r.ok && r.error) out += ". " + r.error;
  if (r.note) out += " (" + r.note + ")";
  return out;
}

function btn(label, run, cls) {
  var b = el("button", cls || null, label);
  b.type = "button";
  b.addEventListener("click", run);
  return b;
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

function names(list) {
  return list.length < 3 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
}

// The Codex parts, added to the form's card `card` (buildModelForm's
// nodes in `form`); `h` holds the form's handlers (sync, refresh).
export function buildCodex(form, h) {
  var card = form.box, ui = { answer: null, asking: false, confirm: false };
  // The provider choice, before Custom command.
  var label = el("label", "mf-radio"), radio = el("input");
  radio.type = "radio"; radio.name = "mf-provider"; radio.value = "codex";
  radio.addEventListener("change", h.sync);
  label.append(radio, document.createTextNode(" " + CODEX_LABEL));
  var cmd = card.querySelector('input[name="mf-provider"][value="command"]');
  cmd.closest("label").before(label);
  // On a device on the network: why some choices are off (the server
  // refuses them, lan_rules.LOOPBACK_ONLY_WHEN).
  var away = el("p", "muted small mf-local-only", LOCAL_ONLY);
  away.id = "mf-local-only";
  away.hidden = true;
  card.querySelector(".mf-presets").before(away);

  var find = btn("Find Codex's models", function () { ask(null); });
  var idWrap = form.wrap.model_id;
  idWrap.querySelector("button").after(find);
  var help = idWrap.querySelector(".settings-help"), helpWas = help.textContent;

  var panel = el("section", "mf-codex-find");
  panel.setAttribute("aria-label", "Codex's models");
  var status = el("p", "mf-codex-status");
  status.setAttribute("role", "status");
  status.tabIndex = -1;
  var error = el("p", "field-error");
  error.setAttribute("role", "alert");
  var list = el("ul", "mf-codex-list");
  list.setAttribute("aria-label", "Models Codex lists");
  var reg = btn("Register", function () { setConfirm(true); });
  var confirmBox = el("div", "mf-codex-confirm");
  var question = el("p");
  var cancel = btn("Cancel", function () { setConfirm(false); reg.focus(); });
  var yes = btn("Register", function () { ask(newNames()); });
  confirmBox.append(question, cancel, yes);  // the confirming button last
  confirmBox.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || ui.asking) return;
    e.preventDefault();
    e.stopPropagation();  // Cancel, not the form's Close
    cancel.click();
  });
  panel.append(status, error, list, reg, confirmBox);
  idWrap.after(panel);

  var note = el("p", "mf-codex-note", FULL_ACCESS);
  note.id = "mf-codex-note";
  card.querySelector(".mf-actions").before(note);

  function newNames() {
    return ((ui.answer && ui.answer.models) || []).filter(function (m) { return m.state === "new"; })
      .map(function (m) { return m.slug; });
  }

  function setConfirm(on) {
    ui.confirm = on;
    draw();
    if (on) cancel.focus();
  }

  function row(code, name, text, state) {
    var li = el("li", "mf-codex-row");
    li.dataset.state = state;
    li.append(el("code", "mf-codex-slug", code), el("span", "mf-codex-name", name || ""),
              el("span", "mf-codex-state", text));
    return li;
  }

  function draw() {
    var a = ui.answer, fresh = newNames();
    panel.hidden = !a && !ui.asking;
    panel.setAttribute("aria-busy", ui.asking ? "true" : "false");
    error.hidden = !(a && a.error);
    error.textContent = a && a.error ? a.summary || a.error : "";  // .field-error adds the "!"
    list.replaceChildren.apply(list, a ? (a.models || []).map(function (m) {
      return row(m.slug, m.display_name, m.text || m.state, m.state);
    }).concat((a.missing || []).map(function (m) {
      return row(m.name, "yours", "model id " + m.model_id + ": not in Codex's catalog", "missing");
    })) : []);
    list.hidden = !list.childNodes.length;
    reg.textContent = "Register " + plural(fresh.length, "new model", "new models");
    reg.hidden = !fresh.length || ui.confirm;
    confirmBox.hidden = !ui.confirm || !fresh.length;
    question.textContent = "Register " + names(fresh) + "? " + (fresh.length === 1 ? "It runs" : "Each runs") +
      " through Codex with your full file and network access, and shows as unverified until a run on it succeeds. Models you have are not changed.";
    yes.textContent = "Register " + plural(fresh.length, "model", "models");
    find.disabled = reg.disabled = yes.disabled = cancel.disabled = ui.asking;
    // The slugs, for the Model id field's list (as Fetch models fills it).
    form.ids.replaceChildren.apply(form.ids, a ? (a.models || []).map(function (m) { return new Option(m.slug, m.slug); }) : []);
  }

  // List (registering === null) or register those names; focus goes back
  // where it was (a disabled button drops it to the page).
  function ask(registering) {
    if (ui.asking) return;
    var back = registering ? status : document.activeElement === find ? find : null;
    ui.asking = true;
    ui.confirm = false;
    status.textContent = ASKING;
    draw();
    var req = registering ? api("POST", "/api/model-discover/codex/register", { names: registering })
                          : api("POST", "/api/model-discover/codex", {});
    req.then(function (a) {
      ui.asking = false;
      ui.answer = a;
      var said = a.summary || a.error || "";
      if (registering && !a.error) {
        said = a.registered.length ? "Registered " + names(a.registered) + " (runner codex, sandbox none, unverified)."
                                   : "Nothing new to register.";
        if (a.registered.length) h.refresh();
      }
      status.textContent = a.error ? "" : said;  // an error says it in the alert line
      draw();
      announce(said);
      if (back) (back === status && a.error ? find : back.hidden ? status : back).focus();
    }, function (err) {
      ui.asking = false;
      status.textContent = errorText("Couldn't ask Codex: ", err);
      draw();
      announce(status.textContent);
      if (back) (back.hidden ? status : back).focus();
    });
  }

  return {
    // Codex chosen (`on`) for model `m` (null when adding): show its parts.
    show: function (on, m) {
      find.hidden = !on;
      note.hidden = !on;
      note.textContent = sandboxText(m);
      if (!on) { panel.hidden = true; ui.confirm = false; }
      else draw();
      help.textContent = on ? "Optional. Leave it empty and Codex uses its own default; Find Codex's models lists the ones it offers."
                            : helpWas;
      if (on) form.save.setAttribute("aria-describedby", note.id);
      else form.save.removeAttribute("aria-describedby");
    },
    // `network`: a device on the network; `locked`: this choice or model
    // runs a program, so nothing here may be sent.
    away: function (network, locked) {
      away.hidden = !network;
      if (network) form.box.querySelector(".mf-providers").setAttribute("aria-describedby", away.id);
      else form.box.querySelector(".mf-providers").removeAttribute("aria-describedby");
      if (locked) find.disabled = true;
      else find.disabled = ui.asking;
    },
    reset: function () { ui.answer = null; ui.confirm = false; status.textContent = ""; draw(); }
  };
}

feature({ name: "settings-model-codex", order: 216 });
