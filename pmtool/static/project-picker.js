// PM local board: the header's Project and Squad selects as searchable
// comboboxes (combobox.js), as sprint-picker.js does for Sprint. A long name
// ends in an ellipsis in every browser (a native select's text-overflow is
// ignored by Safari, which clips it) and shows whole as the box's tooltip.
// Each select stays in the page, hidden, with its id, options and change
// event, so board.js, squads.js, stale.js, cmdk.js, last-project.js and the
// URL state read and set it as before; the box mirrors it. "All projects"
// and "All squads" are pinned: typing filters only the names. The labels
// keep their for="project" / for="squad" (the header's width rules use
// them), so a click on the word focuses the box from here.
import { $, ALL, feature } from "/core.js";
import { selectCombobox } from "/combobox.js";
import { nameFrom } from "/sprint-picker.js";

var FIELDS = [
  // select id, an id for its name, the word for the empty and count lines
  ["project", "project-filter-name", "project", "projects"],
  ["squad", "squad-filter-name", "squad", "squads"]
];

export var headerPickers = {};

function bindProjectPicker() {
  FIELDS.forEach(function (f) {
    var sel = $(f[0]);
    if (!sel || headerPickers[f[0]]) return;
    var label = sel.labels && sel.labels[0], name = nameFrom(sel, f[1]);
    var cb = headerPickers[f[0]] = selectCombobox(sel, {
      id: f[0] + "-combo", labelledBy: name, emptyText: "No " + f[2] + " matches",
      countText: function (n) { return n === 1 ? "1 " + f[2] + " matches" : n + " " + f[3] + " match"; },
      describe: function (value, text) { return { label: text, search: text, pinned: value === ALL }; }
    });
    if (label) {
      label.addEventListener("click", function (e) {
        if (cb.input.contains(e.target) || e.target.closest(".combo")) return;
        e.preventDefault();
        cb.focus();
      });
    }
  });
}

// After each board render: refresh in place (a field hidden meanwhile closes).
function refreshPickers() {
  Object.keys(headerPickers).forEach(function (k) { headerPickers[k].refresh(); });
}

feature({ name: "project-picker", order: 452, bind: bindProjectPicker, render: refreshPickers });
