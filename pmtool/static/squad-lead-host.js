// PM local board: where a squad's lead runs, on the squad's page (task
// squad-lead-on-codex; docs/hosts.md "Squad leads on Codex"). In the lead
// panel (squad-page-head.js), under the facts line:
//   - which host and model the lead runs on ("The lead runs on Codex, model
//     sol (gpt-6.2-sol)."), its tokens and cost for a Codex lead, and what
//     its next launch runs on when that differs;
//   - for a Codex lead, the one sentence on what pm enforces on it (its
//     budget, which pm checks itself, and its time limit) and, with a
//     budget, what this run spent (lead_host.spend);
//   - its transcript's path;
//   - the squad's Lead model setting: a select of the enabled models (each
//     with its host) and Save, which posts /api/squads/<p>/<name>/lead-model.
// Everything comes from the row's lead_host. Drawn in place on every
// render: a poll never resets a select you changed or that has focus.
import { $, ALL, SUPERVISOR, api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";

var box = null;   // the nodes, made once
var saving = false;

function current() {
  var n = state.squad;
  return state.view === "board" && n && n !== ALL && n !== SUPERVISOR && !state.squadMissing ? n : null;
}

function rowOf(name) {
  return state.squadRows.filter(function (r) { return r.name === name && !r.supervisor; })[0] || null;
}

function build() {
  box = { name: null, dirty: false };
  box.wrap = el("div", "sq-lead-host");
  box.line = el("p", "sq-meta meta-line sq-lead-host-line");
  box.limits = el("p", "sq-meta meta-line sq-lead-host-limits");
  box.log = el("p", "sq-meta meta-line sq-lead-host-log");
  box.form = el("div", "sq-lead-model");
  var label = el("label", null, "Lead model");
  box.select = el("select");
  box.select.id = "sq-lead-model-select";
  label.htmlFor = box.select.id;
  box.select.setAttribute("aria-describedby", "sq-lead-model-help");
  box.save = el("button", null, "Save");
  box.save.type = "button";
  box.save.setAttribute("aria-label", "Save the lead model");
  box.help = el("p", "muted small sq-lead-model-help",
                "Read by the lead's next start: a model on Codex runs it as a headless codex exec session. A running lead keeps its model.");
  box.help.id = "sq-lead-model-help";
  box.error = el("p", "field-error");
  box.error.hidden = true;
  box.form.append(label, box.select, box.save);
  box.wrap.append(box.line, box.limits, box.log, box.form, box.help, box.error);
  box.select.addEventListener("change", function () { box.dirty = true; });
  box.save.addEventListener("click", save);
}

function place(panel) {
  var facts = panel.querySelector(":scope > .sq-head-facts");
  var after = panel.querySelector(":scope > .sq-refused-list") || facts;
  if (after && box.wrap.previousElementSibling !== after) after.after(box.wrap);
  else if (!after && box.wrap.parentNode !== panel) panel.append(box.wrap);
}

function sentence(h) {
  var out = [];
  if (h.host) {
    out.push("The lead runs on " + h.host_label + (h.model ? ", model " + h.model : "") +
             (h.model_id ? " (" + h.model_id + ")" : "") + ".");
  } else {
    out.push("The lead hasn't run yet.");
  }
  if (h.usage && h.usage.text) out.push(h.usage.text + ".");
  if (h.next_model && h.next_host && (!h.host || h.next_host !== h.host || h.next_model !== h.model)) {
    out.push("Its next start runs on " + h.next_host_label + ", model " + h.next_model + ".");
  }
  return out.join(" ");
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
  node.hidden = !text;
}

function fillSelect(h) {
  var sig = JSON.stringify([h.choices, h.worker_model]);
  if (box.select.dataset.sig !== sig) {
    box.select.dataset.sig = sig;
    var keep = box.dirty ? box.select.value : null;
    var opts = [el("option", null, "The worker model (" + (h.worker_model || "none") + ")")];
    opts[0].value = "";
    (h.choices || []).forEach(function (c) {
      var o = el("option", null, c.name + " (" + c.label + ")");
      o.value = c.name;
      opts.push(o);
    });
    box.select.replaceChildren.apply(box.select, opts);
    if (keep !== null) box.select.value = keep;
  }
  if (!box.dirty && document.activeElement !== box.select) {
    var want = h.setting || "";
    if (box.select.value !== want) box.select.value = want;
  }
}

function save() {
  if (saving || !box.name) return;
  var name = box.name, model = box.select.value || null;
  saving = true;
  box.save.disabled = true;
  box.error.hidden = true;
  api("POST", "/api/squads/" + enc(state.project) + "/" + enc(name) + "/lead-model", { model: model }).then(function (d) {
    saving = false;
    box.save.disabled = false;
    box.dirty = false;
    if (d && d.squad) {
      var list = state.squadRows;
      for (var i = 0; i < list.length; i++) {
        if (list[i].name === d.squad.name) { list[i] = Object.assign({}, list[i], d.squad); break; }
      }
    }
    var h = d && d.squad && d.squad.lead_host;
    announce("Lead model of squad " + name + (model ? " set to " + model : " cleared") +
             (h && h.next_host_label ? ": its next start runs on " + h.next_host_label + "." : "."));
    paint();
  }, function (err) {
    saving = false;
    box.save.disabled = false;
    box.error.textContent = errorText("Couldn't save the lead model: ", err);
    box.error.hidden = false;
    announce(box.error.textContent);
  });
}

export function paint() {
  if (!state.ready) return;
  var name = current();
  if (!name && !box) return;
  var panel = $("sq-head-panel");
  var r = name ? rowOf(name) : null;
  var h = r && r.lead_host;
  if (!panel || panel.hidden || !h) { if (box) box.wrap.hidden = true; return; }
  if (!box) build();
  if (box.name !== name) {
    box.name = name;
    box.dirty = false;
    box.select.dataset.sig = "";
    box.error.hidden = true;
  }
  place(panel);
  box.wrap.hidden = false;
  setText(box.line, sentence(h));
  setText(box.limits, [h.limits, h.spend && h.spend.text]
    .filter(Boolean).join(" "));
  setText(box.log, h.log && h.host ? "Transcript: " + h.log : "");
  fillSelect(h);
}

feature({ name: "squad-lead-host", order: 837, render: paint });
