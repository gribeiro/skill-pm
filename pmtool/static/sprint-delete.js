// PM local board: delete an empty planned sprint from the sprint strip, as
// `pm sprint delete NAME` does (pmtool/sprint_delete.py). When the selected
// sprint is planned and has no tasks (and the board isn't scoped to one
// squad, whose view counts only its own tasks), a line under the strip's
// legend says so and offers "Delete sprint"; it asks inline first (Cancel,
// then Delete sprint, the primary last). When a goal request was planned
// into the sprint the server refuses (409) and the line says which and
// offers "Delete anyway" (force=1): the request's plan then shows the sprint
// as deleted. Writes DELETE /api/sprints/<project>/<sprint>; a full refetch
// follows and the Sprint picker falls back to its default. The line keeps its
// state across polls (rebuilt only when its text changes) and focus moves to
// the next control. The announcement names the saved views that still pick
// the sprint and the triage snoozes it moved. Activity sentence for
// sprint_delete.
import { $, SPRINT_PREFIX, ALL, api, el, enc, errorText, eventKind, feature, refresh, state } from "/core.js";
import { announce } from "/keys.js";
import { sprintLabel } from "/sprint-label.js";

var box = null, sig = "", busy = false;
// {sprint, step: "ask" | "plans", text} while asking; null otherwise.
var asking = null;

eventKind("sprint_delete", {
  sentence: function (d) { return [String(d.sprint || "A sprint") + " deleted"]; }
});

function selected() {
  if (!state.project || state.project === ALL || state.squad !== ALL) return null;
  if (state.sprint.indexOf(SPRINT_PREFIX) !== 0) return null;
  var name = state.sprint.slice(SPRINT_PREFIX.length);
  var s = state.sprints.filter(function (x) { return x.name === name; })[0];
  if (!s || s.status !== "planned") return null;
  var has = (state.tasks || []).some(function (t) { return t.sprint === name; });
  return has ? null : s;
}

function button(text, cls, act, label) {
  var b = el("button", cls, text);
  b.type = "button";
  b.dataset.act = act;
  if (label) b.setAttribute("aria-label", label);
  return b;
}

function paint(s) {
  var key = s ? JSON.stringify([state.project, s.name, asking]) : "";
  if (key === sig) return;
  sig = key;
  var had = box.contains(document.activeElement) ? document.activeElement.dataset.act : null;
  box.hidden = !s;
  if (!s) { box.replaceChildren(); return; }
  var label = sprintLabel(s.name, true);
  var kids;
  if (asking && asking.sprint === s.name && asking.step === "ask") {
    kids = [el("span", null, "Delete " + label + "? It has no tasks."),
            button("Cancel", "", "no"),
            button("Delete sprint", "primary", "yes", "Delete " + label)];
  } else if (asking && asking.sprint === s.name && asking.step === "plans") {
    kids = [el("span", null, asking.text + " Delete it anyway? The request's plan will show it as deleted."),
            button("Cancel", "", "no"),
            button("Delete anyway", "primary", "force", "Delete " + label + " anyway")];
  } else {
    kids = [el("span", "muted", "No tasks in this planned sprint."),
            button("Delete sprint", "", "ask", "Delete " + label)];
  }
  box.replaceChildren.apply(box, kids);
  if (had) {
    var again = box.querySelector('[data-act="' + had + '"]') || box.querySelector("[data-act=yes], [data-act=force], [data-act=ask]");
    if (again) again.focus({ preventScroll: true });
  }
}

function focusAfter(act) {
  var b = box.querySelector('[data-act="' + act + '"]');
  if (b) b.focus({ preventScroll: true });
}

// What the delete said, for the announcement: the saved views that still
// pick the sprint (left as they are; sprint-gone.js shows them) and the
// triage items snoozed until it started (moved, or back in triage).
export function deletedText(label, r) {
  var out = "Deleted " + label + ".", v = r.views || [], sn = r.snoozes || {};
  var names = v.map(function (x) { return "“" + x.name + "”"; }).join(", ");
  if (v.length) out += " Saved view" + (v.length === 1 ? " " : "s ") + names + (v.length === 1 ? " still picks it." : " still pick it.");
  var moved = (sn.moved || []).length, woke = (sn.woke || []).length;
  var items = function (n) { return n + " triage item" + (n === 1 ? "" : "s"); };
  if (moved) out += " " + items(moved) + " snoozed until it started now wait" + (moved === 1 ? "s" : "") + " for " + sn.until + ".";
  if (woke) out += " " + items(woke) + " snoozed until it started " + (woke === 1 ? "is" : "are") + " back in triage.";
  return out;
}

function remove(s, force) {
  if (busy) return;
  busy = true;
  var project = state.project, label = sprintLabel(s.name, true);
  api("DELETE", "/api/sprints/" + enc(project) + "/" + enc(s.name) + (force ? "?force=1" : "")).then(function (r) {
    busy = false;
    asking = null;
    announce(deletedText(label, r || {}));
    var pick = $("sprint");
    if (pick) pick.focus({ preventScroll: true });
    refresh();
  }, function (err) {
    busy = false;
    if (err && err.status === 409 && !force) {
      asking = { sprint: s.name, step: "plans", text: "A goal request was planned into " + label + "." };
      paint(selected());
      focusAfter("force");
      return;
    }
    asking = null;
    paint(selected());
    announce(errorText("Not deleted: ", err));
  });
}

function onClick(e) {
  var b = e.target.closest("button[data-act]");
  var s = selected();
  if (!b || !s) return;
  var act = b.dataset.act;
  if (act === "ask") { asking = { sprint: s.name, step: "ask" }; paint(s); focusAfter("yes"); }
  else if (act === "no") { asking = null; paint(s); focusAfter("ask"); }
  else if (act === "yes") remove(s, false);
  else if (act === "force") remove(s, true);
}

function onKey(e) {
  if (e.key === "Escape" && asking) {
    e.stopPropagation();
    asking = null;
    paint(selected());
    focusAfter("ask");
  }
}

function render() {
  var legend = $("sprint-legend");
  if (!legend) return;
  if (!box) {
    box = el("p", "sprint-delete");
    box.id = "sprint-delete";
    box.hidden = true;
    box.addEventListener("click", onClick);
    box.addEventListener("keydown", onKey);
  }
  if (box.previousElementSibling !== legend) legend.after(box);
  var s = selected();
  if (asking && (!s || asking.sprint !== s.name)) asking = null;
  paint(s);
}

feature({ name: "sprint-delete", order: 650, render: render });
