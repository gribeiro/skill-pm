// PM local board: saved-job cards and their action menus.
import { el, ui } from "/core.js";
import { skillButton } from "/skills-editor.js";
import { metaSep } from "/meta-line.js";

export const RUN_LABELS = {
  starting: "Starting…", running: "Running", waiting: "Needs you", stopping: "Stopping…",
  succeeded: "Finished", failed: "Failed", stopped: "Stopped",
  timed_out: "Time limit reached", budget_reached: "Spend limit reached",
};
export const OPEN_STATES = new Set(["starting", "running", "waiting", "stopping"]);
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

let menu;

export function bindCardMenus() {
  document.addEventListener("pointerdown", event => {
    if (menu && !menu.root.contains(event.target)) closeMenu(false);
  });
}

export function closeCardMenu(card) {
  if (menu?.trigger === card.trigger) closeMenu(false);
}

export function closeMenu(restore) {
  if (!menu) return;
  const { trigger, panel } = menu;
  menu = null;
  panel.hidden = true;
  trigger.setAttribute("aria-expanded", "false");
  if (restore) trigger.focus({ preventScroll: true });
}

export function buildCard(job, edit, openHistory) {
  const root = el("article", "skills-card");
  root.dataset.slug = job.slug;
  const header = el("div", "skills-card-head");
  const heading = el("h3");
  heading.tabIndex = -1;
  const actionBox = el("div", "skills-card-menu");
  const trigger = skillButton("⋯", "quiet skills-card-actions");
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", "false");
  const panel = el("div", "skills-card-popup");
  panel.setAttribute("role", "menu");
  panel.setAttribute("aria-label", "Saved job actions");
  panel.hidden = true;
  const card = { root, heading, trigger, panel, job, items: new Map() };
  const actions = ["Edit", "Copy", "History", "Delete", "Copy built-in version"];
  function addItem(action, run) {
    const item = skillButton(action);
    item.tabIndex = -1;
    item.setAttribute("role", "menuitem");
    item.addEventListener("click", () => {
      if (item.getAttribute("aria-disabled") === "true") return;
      closeMenu(true);
      run();
    });
    card.items.set(action, item);
    panel.append(item);
    return item;
  }
  for (const action of actions) {
    addItem(action, () => {
      if (action === "History") openHistory(card.job.slug, trigger);
      else edit(action === "Copy built-in version" ? "Copy" : action,
        card.job, trigger, action === "Copy built-in version");
    });
  }
  function showMenu(last = false) {
    closeMenu(false);
    menu = { root: actionBox, trigger, panel };
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    focusItem(last ? -1 : 0);
  }
  function focusItem(index) {
    const items = [...card.items.values()].filter(item => !item.hidden);
    items[(index + items.length) % items.length].focus();
  }
  trigger.addEventListener("click", () => {
    if (menu?.trigger === trigger) closeMenu(true);
    else showMenu();
  });
  trigger.addEventListener("keydown", event => {
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    showMenu(event.key === "ArrowUp");
  });
  panel.addEventListener("keydown", event => {
    const items = [...card.items.values()].filter(item => !item.hidden);
    const index = items.indexOf(event.target);
    if (event.key === "Tab") { closeMenu(true); return; }
    if (event.key === "Escape") { event.stopPropagation(); closeMenu(true); return; }
    const target = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: -1 }[event.key];
    if (target === undefined) return;
    event.preventDefault();
    focusItem(target);
  });
  actionBox.addEventListener("focusout", event => {
    if (event.relatedTarget && !actionBox.contains(event.relatedTarget) && menu?.trigger === trigger) closeMenu(false);
  });
  actionBox.append(trigger, panel);
  header.append(heading, actionBox);
  const attention = el("div", "skills-run-attention skills-card-attention");
  attention.hidden = true;
  root.append(header, attention);
  card.description = el("p", "skills-card-description");
  card.model = el("p", "skills-card-model");
  const footer = el("div", "skills-card-footer");
  const lastRun = el("div", "skills-card-fact meta-line");
  card.runState = el("span");
  card.time = el("time", "skills-card-time");
  card.timeSep = metaSep();
  card.lastRunLabel = el("span", "skills-card-meta-label", "Last run");
  lastRun.append(card.lastRunLabel, " ", card.runState, card.timeSep, card.time);
  footer.append(lastRun);
  card.paintSchedule = ui.buildSkillScheduleCard?.(root, footer, trigger, addItem);
  root.append(card.description, card.model, footer);
  return card;
}

export function content(node, value) { if (node.textContent !== value) node.textContent = value; }
export function paintCard(card, job, writable, project) {
  card.job = job;
  content(card.heading, job.title);
  card.trigger.setAttribute("aria-label", "Actions for " + job.title);
  content(card.description, job.description);
  card.description.hidden = !job.description;
  content(card.model, job.model || "Choose a model");
  const run = job.latest_run;
  const when = run ? new Date(run.updated) : null;
  content(card.runState, RUN_LABELS[run?.state] || "Never run");
  card.runState.dataset.runState = run?.state || "";
  card.lastRunLabel.hidden = !run;
  card.timeSep.hidden = card.time.hidden = !when || !Number.isFinite(+when);
  if (!card.time.hidden) {
    card.time.dateTime = run.updated;
    content(card.time, dateTime.format(when));
  }
  const locked = OPEN_STATES.has(run?.state);
  for (const action of ["Edit", "Delete"]) {
    const item = card.items.get(action);
    item.setAttribute("aria-disabled", String(locked));
    item.title = locked ? job.run_disabled_reason || "" : "";
  }
  const builtin = card.items.get("Copy built-in version");
  for (const action of ["Edit", "Copy", "History", "Delete", "Copy built-in version"]) {
    const item = card.items.get(action);
    item.hidden = action !== "History" && (!writable ||
      (item === builtin && job.builtin?.available_version == null));
    if (item.hidden && document.activeElement === item) card.items.get("History").focus();
  }
  card.paintSchedule?.(job, writable, project);
}
