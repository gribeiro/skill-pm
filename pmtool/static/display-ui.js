// PM local board: the Display options popover (display.js holds the options).
//   - a "Display" button in the filter row (Shift+V) opens a small dialog:
//     Layout (Board or List), Group rows by, Show empty groups, Order by and
//     its direction, Density, the card fields, and Reset to default;
//   - Ctrl+B (Cmd+B on a Mac) switches between the board and the list;
//   - command-menu entries for the common switches (registerCommand).
// The popover lives outside the board, so polls don't touch it; its controls
// follow the options when they change elsewhere (a command, another tab).
import { $, el, feature, state, ui } from "/core.js";
import { registerCommand } from "/cmdk.js";
import {
  DEFAULTS, FIELDS, GROUPS, NATURAL_DIR, ORDERS, changeDisplay, getDisplay,
  onDisplayChange, resetDisplay
} from "/display.js";
import { announce, typing } from "/keys.js";

var GROUP_LABEL = { none: "No grouping", priority: "Priority", owner: "Owner", sprint: "Sprint",
                    squad: "Squad", label: "Label" };
export var ORDER_LABEL = { priority: "Priority", updated: "Last updated", created: "Created", title: "Title" };
export var DIR_LABEL = { priority: ["P0 first", "P2 first"], updated: ["Oldest first", "Newest first"],
                  created: ["Oldest first", "Newest first"], title: ["A to Z", "Z to A"] };
var FIELD_LABEL = { slug: "Slug", priority: "Priority", owner: "Owner", sprint: "Sprint", labels: "Labels",
                    runs: "Run badges", git: "Git chip", waits: "Waits on", comments: "Comments",
                    time: "Updated time" };
var MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");

var btn = null, pop = null, open = false, F = {};

// ------------------------------------------------------------ the popover

function option(v, text) { return new Option(text, v); }

function radios(legend, nameAttr, values) {
  var fs = el("fieldset", "display-seg");
  fs.append(el("legend", null, legend));
  values.forEach(function (v) {
    var lab = el("label"), input = el("input");
    input.type = "radio";
    input.name = nameAttr;
    input.value = v[0];
    lab.append(input, el("span", null, v[1]));
    fs.append(lab);
  });
  return fs;
}

function row(text, control) {
  var lab = el("label", "display-row");
  lab.append(el("span", null, text), control);
  return lab;
}

function check(text, id) {
  var lab = el("label", "display-check"), input = el("input");
  input.type = "checkbox";
  input.id = id;
  lab.append(input, el("span", null, text));
  return lab;
}

function build() {
  pop = el("div", "move-menu display-pop");
  pop.id = "display-pop";
  pop.hidden = true;
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Display options");
  F.layout = radios("Layout", "display-layout", [["board", "Board"], ["list", "List"]]);
  F.group = el("select");
  F.group.id = "display-group";
  GROUPS.forEach(function (g) { F.group.append(option(g, GROUP_LABEL[g])); });
  F.empty = check("Show empty groups", "display-empty");
  F.order = el("select");
  F.order.id = "display-order";
  ORDERS.forEach(function (o) { F.order.append(option(o, ORDER_LABEL[o])); });
  F.dir = el("select");
  F.dir.id = "display-dir";
  F.density = radios("Density", "display-density", [["comfortable", "Comfortable"], ["compact", "Compact"]]);
  var fields = el("fieldset", "display-fields");
  fields.append(el("legend", null, "Card fields"));
  FIELDS.forEach(function (k) { fields.append(F["f-" + k] = check(FIELD_LABEL[k], "display-f-" + k)); });
  var reset = el("button", "link display-reset", "Reset to default");
  reset.type = "button";
  reset.addEventListener("click", function () { resetDisplay(); announce("Display options reset to default"); });
  pop.append(el("h2", "display-title", "Display"), F.layout, row("Group rows by", F.group), F.empty,
             row("Order by", F.order), row("Direction", F.dir), F.density, fields, reset);
  document.body.append(pop);

  pop.addEventListener("change", onChange);
  pop.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
  });
  pop.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !pop.contains(to) && to !== btn) close(false);
  });
  document.addEventListener("pointerdown", function (e) {
    if (open && !pop.contains(e.target) && !btn.contains(e.target)) close(false);
  }, true);
  window.addEventListener("resize", place);
}

function onChange(e) {
  var n = e.target;
  if (n.name === "display-layout") changeDisplay({ layout: n.value });
  else if (n.name === "display-density") changeDisplay({ density: n.value });
  else if (n === F.group) changeDisplay({ group: n.value });
  else if (n.id === "display-empty") changeDisplay({ showEmpty: n.checked });
  else if (n === F.order) changeDisplay({ order: n.value, dir: NATURAL_DIR[n.value] });
  else if (n === F.dir) changeDisplay({ dir: n.value });
  else if (n.id && n.id.indexOf("display-f-") === 0) {
    var f = {};
    f[n.id.slice(10)] = n.checked;
    changeDisplay({ fields: f });
  }
}

// The controls show the current options.
function sync() {
  if (!pop) return;
  var d = getDisplay();
  pop.querySelectorAll('input[type="radio"]').forEach(function (r) {
    r.checked = (r.name === "display-layout" ? d.layout : d.density) === r.value;
  });
  if (F.group.value !== d.group) F.group.value = d.group;
  $("display-empty").checked = d.showEmpty;
  $("display-empty").disabled = d.group === "none";
  if (F.order.value !== d.order) F.order.value = d.order;
  var labels = DIR_LABEL[d.order];
  if (F.dir.dataset.order !== d.order) {
    F.dir.dataset.order = d.order;
    F.dir.replaceChildren(option("asc", labels[0]), option("desc", labels[1]));
  }
  if (F.dir.value !== d.dir) F.dir.value = d.dir;
  FIELDS.forEach(function (k) { $("display-f-" + k).checked = d.fields[k]; });
  var changed = JSON.stringify(d) !== JSON.stringify(DEFAULTS);
  btn.classList.toggle("is-set", changed);
  btn.setAttribute("aria-label", changed ? "Display options, changed" : "Display options");
}

// The button, or the Simple view button while Simple view hides it
// (simple-view.js's anchorFor(btn)).
function anchor() { return ui.anchorFor ? ui.anchorFor(btn) : btn; }

// Under the button, inside the window (a sheet across the width on a phone).
function place() {
  if (!open) return;
  var at = anchor(), r = at ? at.getBoundingClientRect() : null, pad = 8, w = pop.offsetWidth, h = pop.offsetHeight;
  var left = r ? Math.min(r.left, window.innerWidth - w - pad) : pad, top = r ? r.bottom + 4 : 64;
  if (top + h > window.innerHeight - pad) top = Math.max(pad, window.innerHeight - h - pad);
  pop.style.left = Math.max(pad, left) + "px";
  pop.style.top = top + "px";
}

export function openDisplay() {
  if (!pop) return;
  if (open) { close(true); return; }
  open = true;
  sync();
  pop.hidden = false;
  btn.setAttribute("aria-expanded", "true");
  place();
  var first = pop.querySelector("input:checked, select, input");
  if (first) first.focus({ preventScroll: true });
}

function close(refocus) {
  if (!open) return;
  open = false;
  pop.hidden = true;
  btn.setAttribute("aria-expanded", "false");
  var to = refocus && anchor();
  if (to) to.focus({ preventScroll: true });
}

// ------------------------------------------------------------ switches

export function toggleLayout() {
  var list = getDisplay().layout !== "list";
  changeDisplay({ layout: list ? "list" : "board" });
  announce(list ? "Showing the list" : "Showing the board");
}

function onBoard() { return state.view === "board" && !$("filter-row").hidden; }

registerCommand(function () {
  if (!onBoard()) return [];
  var d = getDisplay(), out = [];
  out.push({ id: "display:open", title: "Display options…", group: "Display", hint: "Shift+V",
             keywords: "view layout group order fields density", run: function () { openDisplay(); } });
  out.push({ id: "display:layout", title: d.layout === "list" ? "Show as a board" : "Show as a list",
             group: "Display", hint: MAC ? "⌘B" : "Ctrl+B", keywords: "layout list board table rows",
             run: toggleLayout });
  GROUPS.forEach(function (g) {
    if (g === d.group) return;
    out.push({ id: "display:group:" + g, title: g === "none" ? "Don't group rows" : "Group rows by " + GROUP_LABEL[g].toLowerCase(),
               group: "Display", keywords: "swimlanes rows group", run: function () { changeDisplay({ group: g }); announce(g === "none" ? "Rows not grouped" : "Rows grouped by " + GROUP_LABEL[g].toLowerCase()); } });
  });
  ORDERS.forEach(function (o) {
    if (o === d.order) return;
    out.push({ id: "display:order:" + o, title: "Order by " + ORDER_LABEL[o].toLowerCase(), group: "Display",
               keywords: "sort order", run: function () { changeDisplay({ order: o, dir: NATURAL_DIR[o] }); announce("Ordered by " + ORDER_LABEL[o].toLowerCase()); } });
  });
  var compact = d.density === "compact";
  out.push({ id: "display:density", title: compact ? "Use comfortable cards" : "Use compact cards", group: "Display",
             keywords: "density dense compact comfortable", run: function () { changeDisplay({ density: compact ? "comfortable" : "compact" }); } });
  out.push({ id: "display:reset", title: "Reset display options", group: "Display", keywords: "default",
             when: function () { return JSON.stringify(getDisplay()) !== JSON.stringify(DEFAULTS); },
             run: function () { resetDisplay(); announce("Display options reset to default"); } });
  return out;
});

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.altKey) return;
  var k = e.key;
  var display = (k === "V" || k === "v") && e.shiftKey && !e.ctrlKey && !e.metaKey;
  var layout = (k === "b" || k === "B") && (e.ctrlKey || e.metaKey) && !e.shiftKey && !(e.ctrlKey && e.metaKey);
  if (!display && !layout) return;
  if (typing(e.target) || typing(document.activeElement) || !onBoard()) return;
  if (document.querySelector("dialog[open]")) return;
  e.preventDefault();
  if (display) openDisplay();
  else toggleLayout();
}

function bindDisplayUi() {
  var filterRow = $("filter-row");
  btn = el("button", "display-btn", "Display");
  btn.type = "button";
  btn.id = "display-btn";
  btn.setAttribute("aria-haspopup", "dialog");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "display-pop");
  btn.setAttribute("aria-keyshortcuts", "Shift+V");
  btn.title = "Display options (Shift+V)";
  btn.addEventListener("click", function () { openDisplay(); });
  filterRow.append(btn);
  build();
  sync();
  onDisplayChange(sync);
  document.addEventListener("keydown", onKey);
}

feature({ name: "display-ui", order: 231, bind: bindDisplayUi });
