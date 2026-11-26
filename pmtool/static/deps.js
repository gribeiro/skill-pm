// PM local board: the detail sheet's "Depends on" and "Blocks" lists.
// Both come from the loaded tasks: "Blocks" is every task of the same
// project whose depends_on names this one. Each entry is a button with a
// status chip (text, not colour alone) that opens that task's sheet.
import { $, LANE_LABEL, byPriorityThenUpdated, cssEscape, el, state, ui } from "/core.js";

function bySlug(project, slug) {
  for (var i = 0; i < state.tasks.length; i++) {
    var x = state.tasks[i];
    if (x.project === project && x.slug === slug) return x;
  }
  return null;
}

// Tasks of t's project that depend on t, highest priority first.
export function blockedBy(t) {
  return state.tasks.filter(function (x) {
    return x.project === t.project && x.id !== t.id &&
           (x.depends_on || []).indexOf(t.slug) !== -1;
  }).sort(byPriorityThenUpdated);
}

function chip(status, text) {
  var c = el("span", "dep-status", text);
  if (status) c.dataset.status = status;
  return c;
}

export function item(dep, slug, open) {
  var li = el("li");
  if (!dep) {
    // Not among the loaded tasks (e.g. outside the squad filter): show the
    // slug, without a link, since there is no sheet to open.
    li.className = "dep-missing";
    li.append(chip(null, "Not loaded"), el("span", "dep-slug", slug));
    li.title = "This task isn't loaded on the board";
    return li;
  }
  var label = LANE_LABEL[dep.status] || dep.status;
  var b = el("button", "dep-link");
  b.type = "button";
  b.dataset.id = dep.id;
  b.append(chip(dep.status, label), el("span", "dep-title", dep.title || dep.slug),
           el("span", "dep-slug", dep.slug));
  b.setAttribute("aria-label", (dep.title || dep.slug) + " (" + dep.slug + "), " + label);
  b.addEventListener("click", function () { open(dep.id); });
  li.append(b);
  return li;
}

function fill(list, entries) {
  // A refresh rebuilds the list; keep keyboard focus on the same entry.
  var a = document.activeElement;
  var focusId = a && list.contains(a) ? a.dataset.id : null;
  list.textContent = "";
  if (!entries.length) { list.append(el("li", "muted", "None")); return; }
  entries.forEach(function (e) { list.append(e); });
  var again = focusId && list.querySelector('[data-id="' + cssEscape(focusId) + '"]');
  if (again) again.focus();
}

// open(id) opens another task's sheet in place.
export function renderDeps(t, open) {
  fill($("detail-deps"), (t.depends_on || []).map(function (slug) {
    return item(bySlug(t.project, slug), slug, open);
  }));
  fill($("detail-blocks"), blockedBy(t).map(function (x) {
    return item(x, x.slug, open);
  }));
  if (ui.renderRelations) ui.renderRelations(t, open); // sub-tasks and links (relations.js)
}
