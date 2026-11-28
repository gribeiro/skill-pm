// PM local board: the routing rules in Settings > Models (pmtool/routing.py,
// docs/routing.md). Under the model list, "Routing rules": the project's
// rules in order (first match wins), each as "1. label security → sonnet"
// with Move up, Move down, Edit and Remove (Remove asks inline: Keep, then
// Remove last), a warning on a rule whose model was removed or turned off
// ("Skipped: model gpt was removed"), then the default; "Add a rule" opens
// a form (labels, priorities, sizes, squads, model; Cancel, then Save rule
// last). Every write goes through /api/route-rules/<project> and the
// list is redrawn only when it changed, keeping focus on the same control.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { settingsProject } from "/settings.js";
import { enabledModels, loadModels } from "/settings-models.js";

var PRIORITIES = ["P0", "P1", "P2"], SIZES = ["S", "M", "L"];
var box = null, listEl, defEl, addBtn, formBox, statusEl, intro;
var data = null, forProject = null, drawn = null, busy = false;
var confirmN = null, rowError = {}, form = null; // form: {n (null = adding), nodes}
var wasShown = false;

// While a write is in flight a click does nothing (the buttons stay
// enabled, so the focused one keeps focus).
function btn(label, key, run, cls) {
  var b = el("button", cls || null, label);
  b.type = "button";
  if (key) b.dataset.k = key;
  b.addEventListener("click", function (e) { if (!busy) run(e); });
  return b;
}

function path(n, rest) {
  return "/api/route-rules/" + enc(forProject) + (n ? "/" + n : "") + (rest || "");
}

// ------------------------------------------------------------ loading

function load() {
  var p = settingsProject();
  forProject = p ? p.name : null;
  if (!forProject) { data = null; draw(); return Promise.resolve(); }
  statusEl.textContent = data ? "" : "Loading rules…";
  var want = forProject;
  return api("GET", path()).then(function (d) {
    if (want !== forProject) return;
    data = d;
    statusEl.textContent = "";
    draw();
  }, function (err) { statusEl.textContent = errorText("Couldn't load the routing rules: ", err); });
}

function send(method, url, body, done, n) {
  busy = true;
  delete rowError[n || "form"];
  draw();
  return api(method, url, body).then(function (d) {
    busy = false;
    data = d;
    confirmN = null;
    draw();
    if (done) done(d);
  }, function (err) {
    busy = false;
    rowError[n || "form"] = err.message || String(err);
    draw();
    if (form && !n) showFormError(rowError.form);
  });
}

// ------------------------------------------------------------ the list

function stateText(r) {
  if (r.model_state === "removed") return "Skipped: model " + r.model + " was removed";
  if (r.model_state === "off") return "Skipped: model " + r.model + " is turned off";
  return "";
}

function ruleRow(r, count) {
  var li = el("li", "route-rule" + (r.model_state !== "ok" ? " is-skipped" : ""));
  li.dataset.rule = r.rule;
  var head = el("div", "route-rule-head");
  var num = el("span", "route-num", r.rule + ".");
  var text = el("span", "route-text", r.text.replace(" -> ", " \u2192 "));
  text.id = "route-rule-" + r.id;
  head.append(num, text);
  li.append(head);
  var warn = stateText(r);
  if (warn) li.append(el("p", "route-warn", warn));
  var acts = el("div", "route-actions");
  var n = r.rule;
  var up = btn("Move up", "up:" + r.id, function () { move(n, -1); });
  var down = btn("Move down", "down:" + r.id, function () { move(n, 1); });
  up.disabled = n === 1;
  down.disabled = n === count;
  acts.append(up, down, btn("Edit", "edit:" + r.id, function () { openForm(r); }));
  if (confirmN !== r.id) acts.append(btn("Remove", "remove:" + r.id, function () { confirmN = r.id; draw(); }, "danger"));
  acts.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-describedby", text.id); });
  li.setAttribute("aria-busy", busy ? "true" : "false");
  li.append(acts);
  if (confirmN === r.id) {
    var c = el("div", "model-confirm route-confirm");
    var keep = btn("Keep", "no:" + r.id, function () { confirmN = null; draw(); });
    c.append(el("p", null, "Remove rule " + n + "?"), keep,
             btn("Remove", "yes:" + r.id, function () { remove(n); }, "danger"));
    c.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      keep.click();
    });
    li.append(c);
  }
  if (rowError[n]) {
    var e = el("p", "field-error", rowError[n]);
    e.setAttribute("role", "alert");
    li.append(e);
  }
  return li;
}

function draw() {
  if (!box) return;
  var none = !forProject;
  intro.textContent = none ? "Pick a project to see and edit its routing rules." :
    "Rules pick the model a task's worker runs on: the first rule that matches wins. A model set on a task wins over every rule; with no match, the squad's or project's worker model runs it.";
  addBtn.hidden = none || !data;
  var rules = (data && data.rules) || [];
  var sig = JSON.stringify([forProject, rules, data && data.default, busy, confirmN, rowError]);
  if (sig === drawn) return;
  drawn = sig;
  var a = document.activeElement, k = a && listEl.contains(a) ? a.dataset.k : null;
  listEl.hidden = none || !data;
  listEl.replaceChildren.apply(listEl, rules.length ? rules.map(function (r) { return ruleRow(r, rules.length); })
    : [el("li", "muted route-empty", "No rules yet: every task runs on the default below.")]);
  defEl.hidden = none || !data;
  defEl.textContent = data ? "Then: the squad's worker model for a task in a squad, else the project's (" + data.default + ")." : "";
  addBtn.disabled = !!(data && rules.length >= data.max_rules);
  if (k) {
    var q = function (key) { return listEl.querySelector('[data-k="' + key.replace(/["\\]/g, "\\$&") + '"]'); };
    var id = k.replace(/^[a-z]+:/, "");
    var target = q(k) || (/^remove:/.test(k) && q("no:" + id)) || (/^(yes|no):/.test(k) && q("remove:" + id)) || q("edit:" + id);
    if (target && target.disabled) target = target.closest("li").querySelector("button:not([disabled])");
    if (target) target.focus({ preventScroll: true });
  }
}

function move(n, by) {
  send("POST", path(n, "/move"), { by: by }, function (d) {
    var to = n + by;
    announce("Rule " + n + " is now rule " + to);
    var r = d.rules[to - 1];
    var b = r && listEl.querySelector('[data-k="' + (by < 0 ? "up:" : "down:") + r.id + '"]');
    if (b && b.disabled) b = listEl.querySelector('[data-k="' + (by < 0 ? "down:" : "up:") + r.id + '"]');
    if (b) b.focus({ preventScroll: true });
  }, n);
}

function remove(n) {
  send("DELETE", path(n), undefined, function () {
    announce("Removed rule " + n);
    addBtn.focus({ preventScroll: true });
  }, n);
}

// ------------------------------------------------------------ the form

function checks(name, values, have) {
  var fs = el("fieldset", "route-checks");
  fs.append(el("legend", null, name));
  values.forEach(function (v) {
    var l = el("label", "route-check"), c = el("input");
    c.type = "checkbox";
    c.value = v;
    c.checked = have.indexOf(v) >= 0;
    l.append(c, document.createTextNode(" " + v));
    fs.append(l);
  });
  return fs;
}

function textField(id, label, value, help) {
  var wrap = el("div", "settings-field");
  var l = el("label", null, label), i = el("input");
  i.type = "text";
  i.id = id;
  i.autocomplete = "off";
  i.spellcheck = false;
  i.value = value.join(", ");
  l.htmlFor = id;
  wrap.append(l, i);
  if (help) {
    var h = el("p", "muted small settings-help", help);
    h.id = id + "-help";
    i.setAttribute("aria-describedby", h.id);
    wrap.append(h);
  }
  return { wrap: wrap, input: i };
}

function openForm(r) {
  closeForm();
  var card = el("section", "model-form route-form");
  card.setAttribute("aria-labelledby", "route-form-h");
  var h = el("h4", null, r ? "Edit rule " + r.rule : "Add a rule");
  h.id = "route-form-h";
  h.tabIndex = -1;
  var labels = textField("route-labels", "Labels", r ? r.labels : [], "Matches a task with any of these labels; separate them with commas.");
  labels.input.setAttribute("list", "label-options");
  var pri = checks("Priority", PRIORITIES, r ? r.priorities : []);
  var size = checks("Size", SIZES, r ? r.sizes : []);
  var squads = textField("route-squads", "Squads", r ? r.squads : [], "Matches a task in any of these squads.");
  var mwrap = el("div", "settings-field");
  var ml = el("label", null, "Model"), msel = el("select");
  msel.id = "route-model";
  ml.htmlFor = msel.id;
  var names = enabledModels().map(function (m) { return m.name; });
  if (r && names.indexOf(r.model) < 0) names.push(r.model);
  names.forEach(function (n) { msel.append(new Option(n, n)); });
  if (r) msel.value = r.model;
  mwrap.append(ml, msel);
  var help = el("p", "muted small settings-help", "All the conditions you fill in must hold. Leave a condition empty to ignore it; a rule needs at least one.");
  var err = el("p", "field-error");
  err.setAttribute("role", "alert");
  err.hidden = true;
  var row = el("div", "route-form-actions");
  // Cancel, then the primary Save rule last.
  row.append(btn("Cancel", null, function () { closeForm(true); }),
             btn("Save rule", null, function () { save(); }, "primary"));
  card.append(h, labels.wrap, pri, size, squads.wrap, mwrap, help, err, row);
  card.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeForm(true); }
    if (e.key === "Enter" && e.target.tagName === "INPUT" && e.target.type === "text") { e.preventDefault(); save(); }
  });
  formBox.append(card);
  form = { n: r ? r.rule : null, id: r ? r.id : null, card: card, labels: labels.input, pri: pri,
           size: size, squads: squads.input, model: msel, err: err };
  addBtn.hidden = true;
  h.focus();
}

function words(input) {
  return input.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
}

function checked(fs) {
  return Array.prototype.filter.call(fs.querySelectorAll("input"), function (c) { return c.checked; })
    .map(function (c) { return c.value; });
}

function showFormError(msg) {
  if (!form) return;
  form.err.textContent = msg;
  form.err.hidden = !msg;
}

function save() {
  if (!form || busy) return;
  var body = { labels: words(form.labels).map(function (s) { return s.toLowerCase(); }),
               priorities: checked(form.pri), sizes: checked(form.size),
               squads: words(form.squads), model: form.model.value };
  if (!body.labels.length && !body.priorities.length && !body.sizes.length && !body.squads.length) {
    showFormError("Fill in at least one condition: a label, a priority, a size or a squad.");
    form.labels.focus();
    return;
  }
  if (!body.model) { showFormError("Choose a model (Settings > Models lists them)."); return; }
  var n = form.n, rid = form.id;
  showFormError("");
  send("POST", n ? path(n) : path(), body, function (d) {
    var r = d.rule;
    closeForm();
    announce((n ? "Saved rule " : "Added rule ") + r.rule + ": " + r.text.replace(" -> ", " to "));
    var b = listEl.querySelector('[data-k="edit:' + (rid || r.id) + '"]');
    (b || addBtn).focus({ preventScroll: true });
  });
}

function closeForm(refocus) {
  var was = form;
  form = null;
  formBox.replaceChildren();
  delete rowError.form;
  if (addBtn) addBtn.hidden = !forProject || !data;
  if (refocus && was) {
    var b = was.id && listEl.querySelector('[data-k="edit:' + was.id + '"]');
    (b || addBtn).focus({ preventScroll: true });
  }
}

// ------------------------------------------------------------ wiring

function buildBlock(host) {
  box = el("section", "route-rules");
  box.id = "route-rules";
  box.setAttribute("aria-labelledby", "route-rules-h");
  var h = el("h4", "route-rules-title", "Routing rules");
  h.id = "route-rules-h";
  intro = el("p", "muted settings-intro");
  listEl = el("ol", "route-rule-list");
  listEl.setAttribute("aria-labelledby", "route-rules-h");
  defEl = el("p", "muted small route-default");
  addBtn = btn("Add a rule", "add", function () { openForm(null); });
  addBtn.id = "route-add";
  formBox = el("div", "route-form-box");
  statusEl = el("p", "muted small");
  statusEl.setAttribute("role", "status");
  box.append(h, intro, listEl, defEl, formBox, addBtn, statusEl);
  host.append(box);
}

// After every board render: put the block under Settings > Models once it
// is built, and load the rules each time that section is opened (or the
// project changes).
function render() {
  var host = document.getElementById("settings-models");
  if (!host || !host.dataset.built) return;
  if (!box) buildBlock(host);
  var on = state.view === "settings" && !host.hidden;
  var p = settingsProject(), name = p ? p.name : null;
  if (on && (!wasShown || name !== forProject)) {
    if (name !== forProject) { data = null; closeForm(); }
    loadModels().then(function () {}, function () {});
    load();
  }
  wasShown = on;
  draw();
}

function onEvents(events) {
  if (!box || !wasShown || busy) return;
  if (events.some(function (e) { return e.kind === "route_rule" || /^model_/.test(e.kind); })) load();
}

feature({ name: "settings-routing", order: 781, render: render, onEvents: onEvents });
