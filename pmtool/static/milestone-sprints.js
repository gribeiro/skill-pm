// PM local board: a milestone's sprints in Settings > Milestones
// (settings-milestones.js draws one per row), with the board's way to put a
// sprint in a milestone or take it out, as `pm sprint set NAME --milestone
// M` does: each sprint has a Remove button, and an open milestone has an
// "Add a sprint" picker of the project's other sprints (one in another
// milestone moves). Writes POST /api/sprint-milestone/<project>, then the
// milestones reload (two rows can change) and the next poll brings the
// sprint_milestone event to the Activity feed.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { sprintText } from "/sprint-label.js";
import { load, milestones } from "/milestones.js";

// What a milestone row's sprints part depends on besides the milestone: the
// project's sprints and which milestone each one is in.
export function sprintsSig() {
  return (state.sprints || []).map(function (s) { return s.name + ":" + s.status + ":" + (inMilestone(s.name) || ""); }).join("|");
}

function inMilestone(name) {
  var m = milestones().filter(function (x) { return (x.sprints || []).some(function (s) { return s.name === name; }); })[0];
  return m ? m.name : null;
}

function assign(project, sprint, milestone, said, focusAfter) {
  return api("POST", "/api/sprint-milestone/" + enc(project), { sprint: sprint, milestone: milestone }).then(function () {
    announce(said);
    return load();
  }).then(function () {
    var f = focusAfter && focusAfter();
    if (f) f.focus({ preventScroll: true });
  }, function (err) { announce(errorText("Not changed: ", err)); });
}

// The sprints part of milestone `m`'s row; `row()` finds the row again
// after the redraw (for focus).
export function sprintsPart(m, project, row) {
  var box = el("div", "ms-sprints");
  var sp = m.sprints || [];
  var h = el("p", "ms-row-sprints muted small", sp.length ? "Sprints:" : "No sprints yet.");
  box.append(h);
  if (sp.length) {
    var ul = el("ul", "ms-sprint-list");
    sp.forEach(function (s) {
      var li = el("li", "ms-sprint");
      var rm = el("button", "ms-sprint-remove", "Remove");
      rm.type = "button";
      rm.dataset.action = "remove-sprint:" + s.name;
      rm.setAttribute("aria-label", "Take " + sprintText(s.name) + " out of " + m.name);
      rm.addEventListener("click", function () {
        assign(project, s.name, "", "Took " + sprintText(s.name) + " out of " + m.name, function () {
          var r = row();
          return r && (r.querySelector(".ms-sprint-remove") || r.querySelector("#ms-" + m.id + "-add-sprint"));
        });
      });
      li.append(el("span", null, sprintText(s.name) + " (" + s.status + ")"), rm);
      ul.append(li);
    });
    box.append(ul);
  }
  if (m.status !== "open") return box;
  var others = (state.sprints || []).filter(function (s) { return !sp.some(function (x) { return x.name === s.name; }); });
  if (!others.length) return box;
  var form = el("form", "ms-add-sprint");
  var sel = el("select");
  sel.id = "ms-" + m.id + "-add-sprint";
  var label = el("label", null, "Add a sprint");
  label.htmlFor = sel.id;
  others.forEach(function (s) {
    var other = inMilestone(s.name);
    var o = el("option", null, sprintText(s.name) + " (" + (s.status || "planned") + ")" + (other ? ", now in " + other : ""));
    o.value = s.name;
    sel.append(o);
  });
  var add = el("button", null, "Add");
  add.type = "submit";
  add.setAttribute("aria-label", "Add the sprint to " + m.name);
  form.append(label, sel, add);
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (add.disabled || !sel.value) return;
    add.disabled = true;
    var name = sel.value;
    assign(project, name, m.name, "Put " + name + " in " + m.name, function () {
      var r = row();
      return r && (r.querySelector("#ms-" + m.id + "-add-sprint") || r.querySelector(".ms-sprint-remove"));
    }).then(function () { add.disabled = false; });
  });
  box.append(form);
  return box;
}

feature({ name: "milestone-sprints", order: 552 });
