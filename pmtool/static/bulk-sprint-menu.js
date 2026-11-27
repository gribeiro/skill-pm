// PM local board: the bulk bar's Sprint… menu (bulk-bar.js) grouped by
// milestone, as the three Sprint pickers are (sprint-picker.js
// groupByMilestone()): a heading per milestone (open ones in their order,
// then closed ones), then "No milestone"; "No sprint" stays first. A
// heading isn't a menu item: each group is a role=group named "Milestone
// <name>" with an aria-hidden heading, so the arrows and 1-9 skip it. With
// no sprint in a milestone the menu stays flat, as before.
import { el, feature } from "/core.js";
import { describeSprint, groupByMilestone } from "/sprint-picker.js";

// values: [[value, label]] ("" is No sprint); item(label, value) makes one
// menu item. The nodes to put under the menu's own heading, in order.
export function sprintMenuNodes(values, item) {
  var rows = groupByMilestone(values.map(function (v) {
    return Object.assign(describeSprint(v[0], v[1], "", [""]), { value: v[0], text: v[1] });
  }));
  var grouped = rows.some(function (r) { return r.milestone; });
  var out = [], holder = null, at = null;
  rows.forEach(function (r) {
    var node = item(r.text, r.value);
    if (!grouped || r.pinned) { out.push(node); return; }
    if (r.group !== at) {
      at = r.group;
      holder = el("div", "bulk-group");
      holder.setAttribute("role", "group");
      holder.setAttribute("aria-label", r.groupLabel);
      var h = el("div", "move-head bulk-group-head", r.group);
      h.setAttribute("aria-hidden", "true");
      holder.append(h);
      out.push(holder);
    }
    holder.append(node);
  });
  return out;
}

feature({ name: "bulk-sprint-menu", order: 620 });
