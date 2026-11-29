// PM local board: model routing on the task sheet and in bulk edit
// (pmtool/routing.py, docs/routing.md).
//   - the task sheet's field grid gets Model ("Use the rules" or a
//     registered model: a model set here wins over every rule) and Size
//     (Not set, S, M, L) after Status, Priority, Owner and Sprint, both
//     written through detail.js's edit(); under the grid one line says
//     what runs it: "Model: sonnet (rule 2: label security)", "(set on
//     this task)" or "(project default)", from GET
//     /api/route/<project>/<slug>, then a "How models are chosen"
//     disclosure; a warning when a rule or the task's model was skipped,
//     and the suggested size (only a suggestion) when none is set;
//   - with cards selected, the command menu offers "Set model of N
//     selected to X", "Route N selected by the rules" and "Set size of N
//     selected to S/M/L" / "Clear size of N selected" (bulk-write.js).
// The route is refetched only when something it depends on changed (the
// task's model, size, labels, priority or squad, a rule, a model), so polls
// don't flicker, and a select is never rebuilt while it has focus.
import { $, api, el, enc, errorText, eventKind, feature, findTask, state } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { edit } from "/detail.js";
import { enabledModels, loadModels } from "/settings-models.js";
import { batchEdit } from "/bulk-write.js";
import { selectedIds, selectionSize } from "/bulk-edit.js";

export var SIZES = ["S", "M", "L"];
var SIZE_LABEL = { S: "S (small)", M: "M (medium)", L: "L (large)" };
var S = {};            // the section's nodes
var gen = 0;           // bumped when rules or models change
var route = null;      // {key, data} of the last answer
var asked = null;      // key of the request in flight
var modelsSig = null;  // the Model select's options as drawn

// ------------------------------------------------------------ text

// "Model: sonnet (rule 2: label security)".
export function routeText(r) {
  if (!r) return "";
  return "Model: " + r.model + " (" + r.why + ")";
}

export function warnText(r) {
  var w = (r && r.warnings) || [];
  return w.map(function (x) { return x.charAt(0).toUpperCase() + x.slice(1) + "."; }).join(" ");
}

export function sizeHint(r) {
  var s = r && !r.size && r.suggested_size;
  if (!s) return "";
  return "Suggested size: " + s.size + " (" + s.why + "). Only a suggestion: set it to use it in rules.";
}

// What the route depends on, so it is fetched again only when that changes.
export function routeKey(t, g) {
  return JSON.stringify([t.id, t.model || "", t.size || "", t.priority, t.squad || "",
                         (t.labels || []).slice().sort(), g]);
}

// ------------------------------------------------------------ the section

// A field of the sheet's grid (detail.js's .controls): label over select.
function field(id, label) {
  var wrap = el("label");
  wrap.id = id + "-wrap";
  var sel = el("select");
  sel.id = id;
  wrap.append(document.createTextNode(label + " "), sel);
  return { wrap: wrap, sel: sel };
}

var HOW = "First answer wins: a model set on this task; then the first rule in Settings > Models " +
  "that matches its labels, priority, size or squad; then its squad\u2019s model; then the " +
  "project\u2019s worker model. A model that was removed or turned off is skipped, with a warning here.";

function build() {
  var m = field("detail-model", "Model"), z = field("detail-size", "Size");
  S.model = m.sel;
  S.size = z.sel;
  [["", "Not set"]].concat(SIZES.map(function (s) { return [s, SIZE_LABEL[s]]; }))
    .forEach(function (o) { S.size.append(new Option(o[1], o[0])); });
  var grid = $("detail-status").closest(".controls");
  grid.append(m.wrap, z.wrap);
  // What runs it, right under the fields that choose it.
  var sec = el("div", "route-sec");
  sec.id = "detail-route";
  S.why = el("p", "route-why");
  S.why.id = "detail-route-why";
  S.why.setAttribute("role", "status");
  S.warn = el("p", "route-warn");
  S.warn.hidden = true;
  S.hint = el("p", "muted small route-hint");
  S.hint.hidden = true;
  S.help = el("details", "route-how");
  S.help.append(el("summary", null, "How models are chosen"), el("p", "muted small", HOW));
  sec.append(S.why, S.warn, S.hint, S.help);
  S.sec = sec;
  grid.after(sec);
  S.model.addEventListener("change", function () { write({ model: S.model.value }); });
  S.size.addEventListener("change", function () { write({ size: S.size.value }); });
  // detail.js redraws the sheet without a board render (opening it, its
  // own edits): its id line is rewritten each time, so follow that.
  if (window.MutationObserver) new MutationObserver(renderRoute).observe($("detail-id"), { childList: true });
}

function write(fields) {
  var id = state.openId;
  if (!id) return;
  edit(id, fields).then(renderRoute);
}

// The Model select: "Use the rules", then each enabled model; a task model
// that is no longer enabled stays listed (and selected) as unavailable.
function fillModels(t) {
  var names = enabledModels().map(function (m) { return m.name; });
  var own = t.model || "";
  var extra = own && names.indexOf(own) < 0 ? own : "";
  var sig = JSON.stringify([names, extra]);
  if (sig !== modelsSig && document.activeElement !== S.model) {
    modelsSig = sig;
    var opts = [new Option("Use the rules", "")];
    names.forEach(function (n) { opts.push(new Option(n, n)); });
    if (extra) {
      var o = new Option(extra + " (not available)", extra);
      o.disabled = true;
      opts.push(o);
    }
    S.model.replaceChildren.apply(S.model, opts);
  }
  if (S.model.value !== own) S.model.value = own;
}

function show(r) {
  var text = routeText(r);
  if (S.why.textContent !== text) S.why.textContent = text;
  var w = warnText(r);
  S.warn.hidden = !w;
  if (S.warn.textContent !== w) S.warn.textContent = w;
  var hint = sizeHint(r);
  S.hint.hidden = !hint;
  if (S.hint.textContent !== hint) S.hint.textContent = hint;
}

export function renderRoute() {
  if (!S.sec || !state.openId) return;
  var t = findTask(state.openId);
  if (!t) return;
  S.sec.hidden = false;
  fillModels(t);
  var size = t.size || "";
  if (S.size.value !== size && document.activeElement !== S.size) S.size.value = size;
  var key = routeKey(t, gen);
  if (route && route.key === key) { show(route.data); return; }
  // Another task: clear what the last one said; the same task keeps its
  // line until the new answer comes (no flicker).
  if (!route || JSON.parse(route.key)[0] !== t.id) show(null);
  // An edit of this task still on its way: asking now could get the old
  // answer (write() asks again once it is saved).
  if (asked === key || state.pending[t.id]) return;
  asked = key;
  api("GET", "/api/route/" + enc(t.project) + "/" + enc(t.slug)).then(function (data) {
    if (asked === key) asked = null;
    route = { key: key, data: data };
    var cur = state.openId && findTask(state.openId);
    if (cur && routeKey(cur, gen) === key) show(data);
  }, function (err) {
    if (asked === key) asked = null;
    if (state.openId !== t.id) return;
    S.why.textContent = errorText("Couldn't work out the model: ", err);
  });
}

// ------------------------------------------------------------ events

function onEvents(events) {
  var models = false, rules = false;
  events.forEach(function (e) {
    if (e.kind === "route_rule") rules = true;
    else if (/^model_/.test(e.kind)) models = true;
    else if (e.kind === "project") rules = true; // the worker model is the default
  });
  if (!models && !rules) return;
  gen++;
  if (models) loadModels(true).then(renderRoute, function () {});
  else renderRoute();
}

function conditions(d) {
  var c = d.conditions || {}, words = { labels: "label", priorities: "priority", sizes: "size", squads: "squad" };
  return Object.keys(words).filter(function (k) { return (c[k] || []).length; })
    .map(function (k) { return words[k] + " " + c[k].join(" or "); }).join(", ");
}

eventKind("route_rule", { board: false, sentence: function (d) {
  var what = "routing rule " + d.rule + " (" + conditions(d) + " → " + d.model + ")";
  if (d.action === "add") return ["Added " + what];
  if (d.action === "remove") return ["Removed " + what];
  if (d.action === "move") return ["Moved " + what.replace("rule " + d.rule, "rule " + d.from + " to " + d.rule)];
  return ["Changed " + what];
} });

// ------------------------------------------------------------ bulk

registerCommand(function () {
  if (state.view !== "board") return [];
  var n = selectionSize();
  if (!n) return [];
  var who = n + " selected", out = [];
  enabledModels().forEach(function (m) {
    out.push({ id: "bulk:model:" + m.name, title: "Set model of " + who + " to " + m.name, group: "Selection",
               keywords: "selection bulk model routing worker",
               run: function () { batchEdit(selectedIds(), { model: m.name }); } });
  });
  out.push({ id: "bulk:model:", title: "Route " + who + " by the rules", group: "Selection",
             keywords: "selection bulk model routing rules clear",
             run: function () { batchEdit(selectedIds(), { model: "" }); } });
  SIZES.forEach(function (s) {
    out.push({ id: "bulk:size:" + s, title: "Set size of " + who + " to " + s, group: "Selection",
               keywords: "selection bulk size routing",
               run: function () { batchEdit(selectedIds(), { size: s }); } });
  });
  out.push({ id: "bulk:size:", title: "Clear size of " + who, group: "Selection", keywords: "selection bulk size",
             run: function () { batchEdit(selectedIds(), { size: "" }); } });
  return out;
});

function bind() {
  build();
  loadModels().then(renderRoute, function () {});
}

feature({ name: "task-model", order: 780, bind: bind, render: renderRoute, onEvents: onEvents });
