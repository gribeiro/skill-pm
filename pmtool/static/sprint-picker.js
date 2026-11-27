// PM local board: the three Sprint selects as searchable comboboxes
// (combobox.js): the header filter (#sprint, board.js), the detail sheet's
// field (#detail-sprint, detail.js) and the New task form's
// (#create-sprint, create.js). Each select stays in the page, hidden, and
// keeps its id, options and change event, so board.js, detail.js,
// create.js, closed.js, stale.js, views.js, the URL state and the command
// menu's sprint entries read and set it as before; the box mirrors it.
// The rows are the select's options in its order (active, planned, then
// closed sprints, as the server sends them) under a heading per status,
// each with its status as text; "All sprints" and "No sprint" are pinned:
// typing filters only the sprints, by name. A sprint in a milestone shows
// it as a second line (milestones.js sets sprintMilestone()), and typing
// the milestone's name finds its sprints.
import { $, ALL, NO_SPRINT, SPRINT_PREFIX, el, feature } from "/core.js";
import { selectCombobox } from "/combobox.js";

export var STATUS_TEXT = { active: "Active", planned: "Planned", closed: "Closed" };

// fn(sprint name) -> the name of its milestone, or null.
var milestoneOf = null;
export function sprintMilestone(fn) { milestoneOf = fn; }

// One option of a Sprint select, from its value and text: the sprint's
// name (the value, less `prefix`), its status (the text's " (active)" or
// " (closed)" suffix; none is planned), or a pinned non-sprint entry.
export function describeSprint(value, text, prefix, pinned) {
  if (pinned.indexOf(value) !== -1) return { pinned: true, search: text };
  var name = prefix && value.indexOf(prefix) === 0 ? value.slice(prefix.length) : value;
  var m = text.indexOf(name) === 0 ? /^ \((\w+)\)$/.exec(text.slice(name.length)) : null;
  var status = m ? m[1] : "planned", word = STATUS_TEXT[status] || status;
  var out = { label: name, search: name, status: word, group: word };
  var ms = milestoneOf ? milestoneOf(name) : null;
  if (ms) { out.detail = "Milestone: " + ms; out.search = name + "\n" + ms; }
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
      describe: function (value, text) { return describeSprint(value, text, f[2], f[3]); }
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
