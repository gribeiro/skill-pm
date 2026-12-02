// PM local board: the three Sprint selects as searchable comboboxes
// (combobox.js): the header filter (#sprint, board.js), the detail sheet's
// field (#detail-sprint, detail.js) and the New task form's
// (#create-sprint, create.js). Each select stays in the page, hidden, and
// keeps its id, options and change event, so board.js, detail.js,
// create.js, closed.js, stale.js, views.js, the URL state and the command
// menu's sprint entries read and set it as before; the box mirrors it.
// The rows are the select's options grouped by milestone, as `pm sprint
// list` groups them: a heading per milestone (open ones in their order,
// then closed ones, "(closed)" after the name), then "No milestone"; in a
// group the sprints keep the select's order (active, planned, closed) and
// each shows its status as text (milestones.js sets sprintMilestone()).
// With no sprint in a milestone the headings are the statuses (Active,
// Planned, Closed). "All sprints" and "No sprint" are pinned: typing
// filters only the sprints, by name or by their milestone's name, across
// the groups.
import { $, ALL, NO_SPRINT, SPRINT_PREFIX, el, feature } from "/core.js";
import { selectCombobox } from "/combobox.js";

export var STATUS_TEXT = { active: "Active", planned: "Planned", closed: "Closed" };

// fn(sprint name) -> its milestone {name, rank, closed} (rank: its place
// in the milestone list), or null.
var milestoneOf = null;
export function sprintMilestone(fn) { milestoneOf = fn; }

// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

// One option of a Sprint select, from its value and text: the sprint's
// name (the value, less `prefix`; shown through sprintText()), its status
// (the text's " (active)" or " (closed)" suffix; none is planned), or a
// pinned non-sprint entry.
export function describeSprint(value, text, prefix, pinned) {
  if (pinned.indexOf(value) !== -1) return { pinned: true, search: text };
  var name = prefix && value.indexOf(prefix) === 0 ? value.slice(prefix.length) : value, shown = sprintText(name);
  var m = text.indexOf(shown) === 0 ? /^ \((\w+)\)$/.exec(text.slice(shown.length)) : null;
  var status = m ? m[1] : "planned", word = STATUS_TEXT[status] || status;
  var out = { label: shown, search: shown, status: word, group: word };
  var ms = milestoneOf ? milestoneOf(name) : null;
  if (ms) { out.milestone = ms; out.search = shown + "\n" + ms.name; }
  return out;
}

export var NO_MILESTONE = "No milestone";

// The rows in list order: when any sprint is in a milestone, the sprints
// (in the slots between the pinned rows) sorted by their milestone's rank,
// stable, the ones in none last, each with its milestone as its group.
export function groupByMilestone(rows) {
  if (!rows.some(function (r) { return r.milestone; })) return rows;
  var slots = [], sprints = [];
  rows.forEach(function (r, i) { if (!r.pinned) { slots.push(i); sprints.push([r, i]); } });
  function rank(r) { return r.milestone ? r.milestone.rank : Infinity; }
  sprints.sort(function (a, b) { return rank(a[0]) - rank(b[0]) || a[1] - b[1]; });
  var out = rows.slice();
  sprints.forEach(function (x, k) {
    var r = Object.assign({}, x[0]), m = r.milestone;
    r.group = m ? m.name + (m.closed ? " (closed)" : "") : NO_MILESTONE;
    r.groupLabel = m ? "Milestone " + r.group : NO_MILESTONE;
    out[slots[k]] = r;
  });
  return out;
}

export function countText(n) {
  return n === 1 ? "1 sprint matches" : n + " sprints match";
}

var FIELDS = [
  // select id, an id for its name, value prefix, pinned values
  ["sprint", "sprint-filter-name", SPRINT_PREFIX, [ALL, NO_SPRINT]],
  ["detail-sprint", "detail-sprint-name", "", [""]],
  ["create-sprint", "create-sprint-name", "", [""]]
];

export var pickers = {};

// The select's label names the box: its word "Sprint" gets an id for the
// input's aria-labelledby (the header's .filter-name span; the sheet's
// bare text, put in a span; the form's whole label), and the label points
// at the input, so a click on it focuses the box. Returns that id.
export function nameFrom(sel, id) {
  var label = sel.labels && sel.labels[0];
  if (!label) return null;
  var n = label.querySelector(".filter-name");
  if (!n && label.contains(sel)) {
    var t = label.firstChild;
    if (!t || t.nodeType !== 3 || !t.textContent.trim()) return null;
    n = el("span", null, t.textContent.trim());
    t.replaceWith(n, " ");
  }
  n = n || label;
  if (!n.id) n.id = id;
  return n.id;
}

function bindSprintPicker() {
  FIELDS.forEach(function (f) {
    var sel = $(f[0]);
    if (!sel || pickers[f[0]]) return;
    var label = sel.labels && sel.labels[0], name = nameFrom(sel, f[1]);
    pickers[f[0]] = selectCombobox(sel, {
      id: f[0] + "-combo", labelledBy: name, emptyText: "No sprint matches", countText: countText,
      describe: function (value, text) { return describeSprint(value, text, f[2], f[3]); },
      arrange: groupByMilestone
    });
    if (label) label.htmlFor = f[0] + "-combo";
  });
}

// After each board render: a box whose field was hidden (no sprints, or
// another project) closes; the rest refresh in place.
function refreshPickers() {
  Object.keys(pickers).forEach(function (k) { pickers[k].refresh(); });
}

feature({ name: "sprint-picker", order: 451, bind: bindSprintPicker, render: refreshPickers });
