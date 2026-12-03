// PM local board: open the project object named by a saved job result link.
import { feature, state } from "/core.js";
import { openSprintUpdate } from "/sprint-updates.js";
import { openTriageItem } from "/triage.js";

let handled, opening;
function render() {
  if (!state.ready || opening) return;
  const field = state.view === "triage" ? "item" : state.view === "board" ? "update" : null;
  const raw = field && new URLSearchParams(location.hash.slice(1)).get(field);
  if (!raw || !/^[1-9]\d*$/.test(raw) || !Number.isSafeInteger(Number(raw))) {
    handled = null;
    return;
  }
  const project = new URLSearchParams(location.search).get("project");
  if (!project || project !== state.project) return;
  const key = project + "/" + field + "/" + raw;
  if (handled === key) return;
  opening = true;
  try {
    const opened = field === "item" ? openTriageItem(project, Number(raw)) : openSprintUpdate(Number(raw));
    if (opened) handled = key;
  } finally {
    opening = false;
  }
}

feature({ name: "skill-run-links", order: 553, render, bind: () => {
  window.addEventListener("kb-route", render);
  window.addEventListener("hashchange", render);
}, ui: { sprintUpdatesLoaded: render, triageItemsLoaded: render } });
