// PM local board: Skill board navigation, saved-job cards and list reconciliation.
import { $, ALL, api, el, enc, feature, go, routeUrl, state } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { bindCardMenus, buildCard, closeCardMenu, closeMenu, content, OPEN_STATES, paintCard } from "/skills-card.js";
import { loadModels } from "/settings-models.js";
import { announce } from "/keys.js";
import { closeSkillEditor, FULL_ACCESS, openSkillEditor, skillButton } from "/skills-editor.js";
import { closeDescribe, openDescribe } from "/skills-describe.js";

pageRoute("skills", "/skills");

let view, title, sub, status, empty, emptyAdd, grid, access, add, historyButton, desktop, phone;
let historyPanel, historyTitle, historyJob, showDeleted, copyBuiltin, historyBody;
let project, data, pending, dirty, failed, wasOn = false, timer;
const cards = new Map(), subscribers = new Set();

// Task 4 can subscribe to the reconciled list (including deleted definitions)
// and read the active history filter and mount point from the same snapshot.
export function skillList() {
  return {
    project, data, visible: visible(), grid, access, historyBody,
    historyOpen: !!historyPanel && !historyPanel.hidden,
    historySlug: historyJob?.value || null, showDeleted: !!showDeleted?.checked,
  };
}
export function onSkillList(listener) {
  subscribers.add(listener);
  if (view) listener(skillList());
  return () => subscribers.delete(listener);
}
function publish() {
  for (const listener of subscribers) listener(skillList());
}
function visible() {
  return state.view === "skills" && document.visibilityState !== "hidden";
}
function base() { return "/api/skills/" + enc(project); }

export function acceptSkillRun(run, previous) {
  if (!data || project !== run.project) return;
  const job = data.jobs.find(item => item.slug === run.slug);
  const current = job?.latest_run;
  if (!job || current?.id > run.id ||
      (current?.id === run.id && current.state !== previous?.state && current.state !== run.state)) return;
  pending = null; // Discard a list read that could predate the mutation.
  const latest = { id: run.id, state: run.state, updated: run.updated };
  const updated = {
    ...job, latest_run: latest, revision: Math.max(job.revision, run.job_revision),
    run_disabled_reason: OPEN_STATES.has(run.state) ? "This saved job already has an open run." : null,
  };
  data = { ...data, jobs: data.jobs.map(item => item === job ? updated : item) };
  if (visible()) paint();
  return true;
}

export function acceptSkillSchedule(scope, slug, schedule, revision) {
  const job = scope === project && data?.jobs.find(item => item.slug === slug);
  if (!job || job.schedule_revision >= revision) return;
  pending = null; // Discard a list read that could predate the mutation.
  const updated = { ...job, schedule, schedule_revision: revision };
  if (updated.schedule?.state === "active" && updated.schedule.approved_job_revision !== job.revision) {
    updated.schedule = { ...schedule, state: "review", next_due: null };
  }
  data = { ...data, jobs: data.jobs.map(item => item === job ? updated : item) };
  if (visible()) paint();
}

export function reconcileSkills() {
  dirty = true;
  if (!visible() || project == null || pending) return;
  dirty = false;
  const request = pending = {};
  const access = loadModels().catch(() => ({ this_computer: false }));
  Promise.all([api("GET", base() + "?deleted=1"), access]).then(([result, access]) => {
    if (pending !== request || result.project !== project) return;
    data = { ...result, this_computer: access.this_computer };
    failed = null;
  }, err => {
    if (pending === request) failed = err;
  }).finally(() => {
    if (pending !== request) return;
    pending = null;
    if (visible()) paint();
    if (dirty) reconcileSkills();
  });
}

function navLink(id) {
  const link = el("a", null, "Skill board");
  link.id = id;
  link.href = "/skills";
  link.dataset.route = "";
  link.setAttribute("aria-current", "false");
  return link;
}

function build() {
  view = el("section", "page");
  view.id = "skills-view";
  view.hidden = true;
  title = el("h2", null, "Skill board");
  title.id = "skills-title";
  title.tabIndex = -1;
  view.setAttribute("aria-labelledby", title.id);
  sub = el("p", "page-head-sub");
  const head = el("div", "page-head");
  const titles = el("div", "page-head-titles"), actions = el("div", "page-head-acts");
  add = skillButton("New saved job", "primary");
  add.id = "skills-new";
  add.addEventListener("click", () => describe(add)); // the words window first; the form is one link away
  historyButton = skillButton("History");
  historyButton.id = "skills-history-button";
  historyButton.addEventListener("click", () => openHistory(null, historyButton));
  titles.append(title, sub);
  actions.append(historyButton, add);
  head.append(titles, actions);
  status = el("p", "muted skills-status");
  status.setAttribute("role", "status");
  empty = el("div", "skills-empty");
  empty.append(el("h3", null, "No saved jobs yet."),
    el("p", "muted", "Create a saved job to reuse its instructions, model, and limits."));
  emptyAdd = skillButton("New saved job", "primary skills-empty-add");
  emptyAdd.addEventListener("click", () => describe(emptyAdd));
  empty.append(emptyAdd);
  grid = el("section", "skills-grid");
  grid.setAttribute("aria-label", "Saved jobs");
  access = el("div", "skills-board-access");
  const disclosure = el("p", null, FULL_ACCESS);
  disclosure.id = "skills-board-access";
  access.append(el("strong", null, "Run access"), disclosure);
  buildHistory();
  view.append(head, status, empty, access, grid, historyPanel);
  document.querySelector("main .wrap").append(view);

  desktop = navLink("nav-skills");
  desktop.dataset.navFit = "end";
  $("nav-insights").after(desktop);
  phone = navLink("skills-open");
  // The shared disclosure moves these rows together to preserve tab order.
  phone.classList.add("plugin-nav-row");
  $("insights-open").after(phone);
  phone.addEventListener("click", event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const toggle = $("filters-toggle");
    if (toggle.getAttribute("aria-expanded") === "true") toggle.click();
  });
  bindCardMenus();
  document.addEventListener("visibilitychange", () => {
    if (visible()) reconcileSkills();
    else { clearTimeout(timer); publish(); }
  });
}

function buildHistory() {
  historyPanel = el("section", "skills-history");
  historyPanel.hidden = true;
  historyTitle = el("h3", null, "History");
  historyTitle.id = "skills-history-title";
  historyTitle.tabIndex = -1;
  historyPanel.setAttribute("aria-labelledby", historyTitle.id);
  const head = el("div", "skills-history-head");
  const back = skillButton("Back to saved jobs");
  back.addEventListener("click", () => closeHistory(true));
  head.append(historyTitle, back);

  const filters = el("div", "skills-history-filters");
  const jobLabel = el("label", "field");
  historyJob = el("select");
  jobLabel.append(el("span", "field-label", "Saved job"), historyJob);
  historyJob.addEventListener("change", () => { paintHistory(); publish(); });
  const deletedLabel = el("label", "skills-check");
  showDeleted = el("input");
  showDeleted.type = "checkbox";
  showDeleted.addEventListener("change", () => { paintHistory(); publish(); });
  deletedLabel.append(showDeleted, "Show deleted");
  copyBuiltin = skillButton("Copy built-in version");
  copyBuiltin.addEventListener("click", () => {
    const job = data?.jobs.find(job => job.slug === historyJob.value);
    if (job?.builtin?.available_version != null) edit("Copy", job, copyBuiltin, true);
  });
  filters.append(jobLabel, deletedLabel, copyBuiltin);
  historyBody = el("div");
  historyPanel.append(head, filters, historyBody);
}

let historyTrigger, historyScroll;
export function openHistory(slug, trigger = historyButton) {
  if (!data) return;
  if (historyPanel.hidden) {
    historyTrigger = trigger;
    historyScroll = window.scrollY;
  }
  historyPanel.hidden = false;
  if (data.jobs.find(job => job.slug === slug)?.deleted) showDeleted.checked = true;
  paintHistory(slug || "");
  paint();
  window.scrollTo(0, 0);
  historyTitle.focus({ preventScroll: true });
}

function closeHistory(restore) {
  historyPanel.hidden = true;
  showDeleted.checked = false;
  historyJob.value = "";
  if (!restore) return;
  paint();
  window.scrollTo(0, historyScroll);
  focus(historyTrigger);
}

let historyChoices;
function paintHistory(selected = historyJob.value) {
  const choices = (data?.jobs || []).filter(job => showDeleted.checked || !job.deleted);
  const options = [["", "All saved jobs"], ...choices.map(job =>
    [job.slug, job.title + (job.deleted ? " (deleted)" : "")])];
  const signature = JSON.stringify(options);
  if (signature !== historyChoices) {
    historyJob.replaceChildren(...options.map(([value, text]) => new Option(text, value)));
    historyChoices = signature;
  }
  historyJob.value = choices.some(job => job.slug === selected) ? selected : "";
  const job = choices.find(job => job.slug === historyJob.value);
  const hadFocus = document.activeElement === copyBuiltin;
  copyBuiltin.hidden = !(data?.this_computer && job?.deleted && job.builtin?.available_version != null);
  if (copyBuiltin.hidden && hadFocus) historyJob.focus();
}

function focus(node) {
  const target = node?.isConnected && node.getClientRects().length ? node : title;
  target.focus({ preventScroll: true });
}
function paintCards(jobs) {
  const focused = document.activeElement;
  const old = [...grid.children];
  const focusedIndex = old.findIndex(card => card.contains(focused));
  const seen = new Set(jobs.map(job => job.slug));
  for (const [slug, card] of cards) {
    if (seen.has(slug)) continue;
    closeCardMenu(card);
    card.root.remove();
    cards.delete(slug);
  }
  jobs.forEach((job, index) => {
    const card = cards.get(job.slug) || buildCard(job, edit, openHistory);
    cards.set(job.slug, card);
    paintCard(card, job, data.this_computer, project);
    const before = grid.children[index];
    if (before !== card.root) grid.insertBefore(card.root, before || null);
  });
  if (focusedIndex !== -1 && document.activeElement === document.body) {
    const index = Math.min(focusedIndex, jobs.length - 1);
    focus(focused.isConnected ? focused : grid.children[index]?.querySelector("h3") || add);
  }
}

// The write's answer is the job's new state (pm kb show
// board-counts-overwritten-by-stale-fetch); returns its card's heading.
function acceptSaved(saved, said) {
  pending = null; // An earlier GET may have read before the write committed.
  const old = data.jobs.find(item => item.slug === saved.slug);
  const updated = { latest_run: null, ...old, ...saved };
  const jobs = old ? data.jobs.map(item => item === old ? updated : item) : [...data.jobs, updated];
  data = { ...data, jobs };
  if (visible()) paint();
  announce(said);
  reconcileSkills();
  return cards.get(saved.slug)?.heading;
}

// New saved job: the window that drafts a job from the user's words
// (skills-describe.js); Edit in form and Fill in the form instead open the form.
function describe(trigger) {
  if (!data?.this_computer) return;
  const describing = project;
  openDescribe({ project, base: base(), local: true, trigger,
    saved: job => project === describing ? acceptSaved(job, "Saved " + job.title + ". It's on the Skill board now.") : null,
    editInForm: (job, back, after) => edit("New", null, back || add, false, job, after),
    fillForm: back => edit("New", null, back || add),
  });
}

function edit(action, job, trigger, builtinVersion = false, prefill = null, after = null) {
  const editingProject = project;
  const next = job && (cards.get(job.slug)?.root.nextElementSibling ||
    cards.get(job.slug)?.root.previousElementSibling)?.querySelector("h3");
  openSkillEditor({ action, base: base(), job, models: data.models, builtinVersion, prefill,
    saved: saved => {
      if (after) after(saved);
      if (project !== editingProject) return;
      acceptSaved(saved, (action === "Delete" ? "Deleted " : action === "Copy" ? "Copied " : "Saved ") + saved.title);
    },
    closed: saved => {
      if (state.view === "skills" && project === editingProject) {
        focus(action === "Delete" && saved ? next?.isConnected ? next : add : trigger);
      }
    },
  });
}

function paint() {
  const jobs = (data?.jobs || []).filter(job => !job.deleted);
  content(sub, project == null ? "Choose a project to see its saved jobs." :
    data ? jobs.length + (jobs.length === 1 ? " saved job" : " saved jobs") : "");
  content(status, project == null ? "" : failed ? failed.message : data ? "" : "Loading…");
  for (const button of [add, historyButton]) button.setAttribute("aria-disabled", String(!data));
  add.hidden = !!data && !data.this_computer;
  paintCards(jobs);
  empty.hidden = !data || !!jobs.length || !historyPanel.hidden;
  emptyAdd.hidden = !data?.this_computer;
  grid.hidden = !jobs.length || !historyPanel.hidden;
  access.hidden = grid.hidden || !data?.this_computer;
  if (!historyPanel.hidden) paintHistory();
  clearTimeout(timer);
  if (visible() && jobs.some(job => OPEN_STATES.has(job.latest_run?.state))) {
    timer = setTimeout(reconcileSkills, 2000);
  }
  publish();
}

function render() {
  const on = state.view === "skills";
  document.documentElement.classList.toggle("view-skills", on);
  view.hidden = !on;
  for (const link of [desktop, phone]) {
    const href = routeUrl("skills"), current = on ? "page" : "false";
    if (link.getAttribute("href") !== href) link.href = href;
    if (link.getAttribute("aria-current") !== current) link.setAttribute("aria-current", current);
  }
  if (!on) {
    if (wasOn) { closeMenu(false); closeSkillEditor(); closeDescribe(); publish(); }
    clearTimeout(timer);
    wasOn = false;
    return;
  }
  document.title = "Skill board · SkillPM";
  const selected = state.ready && state.project !== ALL ? state.project : null;
  if (selected !== project || !wasOn) {
    if (selected !== project) {
      project = selected;
      pending = data = failed = null;
      closeHistory(false);
      closeMenu(false);
      closeSkillEditor();
      closeDescribe();
      grid.replaceChildren();
      cards.clear();
    }
    if (!wasOn) title.focus({ preventScroll: true });
    wasOn = true;
    paint();
    reconcileSkills();
  }
}

function onEvents(events) {
  if (visible() && events.some(event => event.kind.startsWith("model_") ||
      event.kind === "skill_source_change" ||
      (event.project === project && (event.kind.startsWith("skill_") ||
        /^(sprint_|plugin_)/.test(event.kind))))) reconcileSkills();
}

registerCommand({
  id: "go:skills", title: "Go to Skill board", group: "Go to", keywords: "saved jobs",
  when: () => state.ready && state.view !== "skills",
  run: () => go(routeUrl("skills")),
});

feature({ name: "skills", order: 550, bind: build, render, onEvents });
