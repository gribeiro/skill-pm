// PM local board: run controls, live outcomes and bookmarked run history.
import { api, el, enc, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { openUrl } from "/kb-events.js";
import { load as loadNeeds } from "/needs-ask-data.js";
import { openSkillQuestion } from "/needs.js";
import { syncChildren } from "/reconcile.js";
import { acceptSkillRun, onSkillList, reconcileSkills } from "/skills.js";
import { content, OPEN_STATES } from "/skills-card.js";
import { skillButton } from "/skills-editor.js";
import { sourceDisclosure } from "/skill-source-editor.js";
import { followLink, paintRunDetail, runChanges, runCost, runLabel, runReason, runTime, runUrl } from "/skill-run-detail.js";

const RUN_ATTENTION = {
  failed: ["Failed", "danger", "The last run failed."],
  waiting: ["Needs you", "you", "The job is waiting for an answer."],
  timed_out: ["Time limit reached", "amber", "The last run ran out of time."],
  answer_expired: ["Question expired", "amber", "The job stopped waiting for an answer."],
  budget_reached: ["Spend limit reached", "amber", "The last run reached its spend limit."],
};
const cardNodes = new WeakMap();
let view, detail, listing, list, detailKey, detailRead, detailDirty, detailPainted;
let opener, waitingOpener;

function endpoint(project) { return "/api/skills/" + enc(project); }

function resultLink(run) {
  const a = el("a", "skill-result-link", "Result");
  a.addEventListener("click", event => openResult(event, a));
  updateLink(a, run);
  return a;
}
function updateLink(link, run) {
  link.href = runUrl(run.project, run.id);
  link.setAttribute("aria-label", "Result for " + run.title + ", run #" + run.id);
}

function buildCardRuns(root) {
  const box = el("div", "skill-card-run");
  const sources = el("p");
  sources.id = "skill-run-sources-" + root.dataset.slug;
  const attention = root.querySelector(".skills-run-attention");
  const badge = el("span", "badge"), hint = el("p");
  attention.append(badge, hint);
  const actions = el("div", "row skill-run-actions");
  const control = skillButton("Run", "primary");
  const reason = el("p", "skills-help");
  const error = el("p", "field-error");
  const summary = el("div", "skill-card-outcome");
  const needs = skillButton("Needs you");
  const result = resultLink({ project: "", id: 0, title: "" });
  const card = { root, control, reason, error, attention, badge, hint, summary, needs, result, sources };
  cardNodes.set(root, card);
  actions.append(result, needs, control);
  box.append(summary, sources, reason, error, actions);
  control.addEventListener("click", () => mutate(card));
  needs.addEventListener("click", async () => {
    const { id } = card.job.latest_run;
    waitingOpener = needs;
    openUrl("/?project=" + enc(card.project));
    const stillHere = () => state.view === "board" && state.project === card.project;
    await loadNeeds();
    if (!stillHere() || openSkillQuestion(id)) return;
    await loadNeeds(); // The first read may already have been in flight.
    if (stillHere() && !openSkillQuestion(id)) announce("This question has changed.");
  });
  root.append(box);
  return card;
}
function updateCard(card, job, snapshot) {
  const latest = job.latest_run;
  const old = card.job?.latest_run;
  const status = latest?.state;
  if (old?.id === latest?.id && old?.state !== status && latest && !card.writing) {
    const message = status === "waiting" ? "Saved job needs you" :
      status === "succeeded" ? "Saved job finished" :
      status === "failed" ? "Saved job failed" : status === "stopped" ? "Saved job stopped" : "";
    if (message) announce(message);
  }
  card.job = job;
  card.project = snapshot.project;
  card.writable = snapshot.data.this_computer;
  paintControls(card);
  const signature = JSON.stringify(latest);
  if (signature !== card.signature) {
    if (old?.id !== latest?.id || !latest) paintOutcome(card, null);
    card.signature = signature;
    card.run = null;
    card.read = null;
    if (latest) readCardRun(card);
  } else if (latest && OPEN_STATES.has(status)) readCardRun(card);
  paintRunStatus(card, card.run || latest);
}

export function lockManualStart(root, locked) {
  const card = cardNodes.get(root);
  if (!card) return;
  card.scheduleStarting = locked;
  paintControls(card);
}
function paintRunStatus(card, run) {
  content(card.root.querySelector("[data-run-state]"), runLabel(run));
  const issue = RUN_ATTENTION[run?.reason === "answer_expired" ? run.reason : run?.state];
  card.attention.hidden = !issue;
  if (!issue) return;
  const [label, tone, hint] = issue;
  card.badge.dataset.tone = tone;
  content(card.badge, label);
  content(card.hint, (run.state === "failed" && runReason(run)) || hint);
}
function paintControls(card) {
  const { job, control, sources, reason, needs, result, project } = card;
  const status = job.latest_run?.state;
  const open = OPEN_STATES.has(status), stopping = status === "stopping";
  const local = card.writable;
  sources.hidden = open || !local || !job.source_ids?.length;
  sources.classList.toggle("skills-access", !sources.hidden);
  if (!sources.hidden) content(sources, sourceDisclosure(job.model));
  const unavailable = !open && job.run_disabled_reason;
  control.hidden = !local;
  control.className = open ? "skill-stop" : "primary";
  content(control, stopping || card.writing === "stop" ? "Stopping…" : open ? "Stop" : "Run");
  control.setAttribute("aria-disabled", String(!!(card.writing || stopping || unavailable || (!open && card.scheduleStarting))));
  control.setAttribute("aria-describedby", [
    !open && job.builtin?.key !== "stand-up" && "skills-board-access",
    !sources.hidden && sources.id, unavailable && reason.id,
  ].filter(Boolean).join(" "));
  reason.hidden = !local || !unavailable;
  content(reason, unavailable || "");
  needs.hidden = !local || status !== "waiting";
  result.hidden = !job.latest_run;
  if (!result.hidden) updateLink(result, { ...job, project, id: job.latest_run.id });
  if (needs.hidden && document.activeElement === needs) (result.hidden ? control : result).focus({ preventScroll: true });
}
function paintOutcome(card, run) {
  if (run) paintRunStatus(card, run);
  const key = JSON.stringify(run && [run.id, run.result?.summary, run.reason, run.state, run.diagnostic, run.usage, run.links]);
  if (card.outcomeKey === key) return;
  card.outcomeKey = key;
  const focused = card.summary.contains(document.activeElement) && document.activeElement.dataset.focus;
  card.summary.replaceChildren();
  if (run) {
    const headline = run.result?.summary || (run.state !== "failed" && runReason(run));
    if (headline) card.summary.append(el("p", "skill-run-text", headline));
    if (run.diagnostic) card.summary.append(el("p", "skill-run-text muted", run.diagnostic));
    if (run.links.length) card.summary.append(runChanges(run));
    if (!OPEN_STATES.has(run.state) || run.usage) card.summary.append(el("p", "muted skill-run-cost", runCost(run.usage)));
  }
  if (focused) {
    const target = [...card.summary.querySelectorAll("[data-focus]")].find(node => node.dataset.focus === focused);
    (target || card.result).focus({ preventScroll: true });
  }
}

async function readCardRun(card) {
  if (card.read || !card.job.latest_run) return;
  const { id } = card.job.latest_run;
  const request = card.read = {};
  try {
    const { run } = await api("GET", endpoint(card.project) + "/runs/" + id);
    if (card.read !== request || !card.root.isConnected || skillProject() !== run.project) return;
    card.run = run;
    paintOutcome(card, run);
    if (run.state !== card.job.latest_run.state) reconcileSkills();
  } catch {
    // The list's Result link can still open the run and show the fetch error.
  } finally {
    if (card.read === request) card.read = null;
  }
}

async function mutate(card) {
  const { job, control, project, error } = card;
  if (control.getAttribute("aria-disabled") === "true" || !card.writable) return;
  const stop = OPEN_STATES.has(job.latest_run?.state);
  const path = stop ? "/runs/" + job.latest_run.id + "/stop" : "/jobs/" + enc(job.slug) + "/run";
  card.writing = stop ? "stop" : "run";
  content(error, "");
  if (stop) announce("Stopping saved job");
  paintControls(card);
  try {
    const { run } = await api("POST", endpoint(project) + path, stop ? {} : { revision: job.revision });
    if (skillProject() !== project || !card.root.isConnected) return;
    if (acceptSkillRun(run, job.latest_run)) {
      card.read = null;
      card.run = run;
      paintOutcome(card, run);
    }
    if (!stop) announce("Saved job started");
    if (run.state === "stopped") announce("Saved job stopped");
  } catch (err) {
    if (skillProject() === project && card.root.isConnected) {
      content(error, err.message);
      announce(err.message);
    }
  } finally {
    card.writing = null;
    paintControls(card);
    reconcileSkills();
  }
}

function buildDetail(grid) {
  view = grid.closest("#skills-view");
  const panel = el("section", "skill-run-detail");
  panel.hidden = true;
  panel.setAttribute("aria-labelledby", "skill-run-title");
  const head = el("div", "skills-history-head");
  const heading = el("h3");
  heading.id = "skill-run-title";
  heading.tabIndex = -1;
  const back = skillButton("Back");
  back.addEventListener("click", () => {
    if (history.state?.skillRunOpener) history.back();
    else openUrl("/skills?project=" + enc(skillProject()));
  });
  head.append(heading, back);
  const body = el("div", "skill-run-detail-body");
  panel.append(head, body);
  grid.before(panel);
  return { panel, heading, body };
}

export function openResult(event, link) {
  if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const from = { link, scroll: window.scrollY };
  opener = from;
  followLink(event, link.href);
  history.replaceState({ ...history.state, skillRunOpener: true }, "");
}
function selectedRun(snapshot) {
  if (!snapshot?.visible || !snapshot.project || state.view !== "skills") return null;
  const hash = new URLSearchParams(location.hash.slice(1)).get("run");
  return /^[1-9]\d*$/.test(hash || "") && Number.isSafeInteger(Number(hash)) ? Number(hash) : null;
}
function skillProject() { return state.view === "skills" ? state.project : null; }

function syncDetail(snapshot, changed) {
  const id = selectedRun(snapshot);
  if (!detail && !id) return;
  detail ||= buildDetail(snapshot.grid);
  const key = id ? runUrl(snapshot.project, id) : null;
  if (detailKey !== key) {
    detailKey = key;
    detailRead = detailPainted = null;
    detailDirty = false;
    detail.panel.hidden = !id;
    view.classList.toggle("skill-run-open", !!id);
    if (!id && snapshot.visible && opener) {
      window.scrollTo(0, opener.scroll);
      (opener.link.getClientRects().length ? opener.link : view.querySelector("h2")).focus({ preventScroll: true });
      opener = null;
    }
    if (!id) return;
    content(detail.heading, "Run #" + id);
    detail.body.replaceChildren(el("p", "muted", "Loading…"));
    window.scrollTo(0, 0);
    detail.heading.focus({ preventScroll: true });
    changed = true;
  }
  if (!id || !changed) return;
  if (detailRead) { detailDirty = true; return; }
  detailDirty = false;
  const request = detailRead = {};
  api("GET", endpoint(snapshot.project) + "/runs/" + id).then(({ run }) => {
    if (detailRead !== request) return;
    const signature = JSON.stringify(run);
    if (signature === detailPainted) return;
    detailPainted = signature;
    content(detail.heading, run.title + " (Run #" + run.id + ")");
    paintRunDetail(detail.body, run, () => syncDetail(listing, true));
    const restore = history.state?.skillRunReturn;
    if (restore && detail.heading === document.activeElement) {
      const target = [...detail.body.querySelectorAll("[data-focus]")]
        .find(node => node.dataset.focus === restore.focus);
      window.scrollTo(0, restore.scroll);
      if (restore.focus === "schedule-trigger") {
        const trigger = detail.body.querySelector("[data-schedule-trigger]");
        if (trigger) trigger.dataset.restore = "true";
      }
      target?.focus({ preventScroll: true });
    }
  }, err => {
    if (detailRead === request && !detailPainted) content(detail.body, err.message);
  }).finally(() => {
    if (detailRead !== request) return;
    detailRead = null;
    if (detailDirty) syncDetail(listing, true);
  });
}

function historyList(snapshot) {
  const root = snapshot.historyBody;
  const rows = el("ul", "skill-history-rows");
  const status = el("p", "muted", "Loading…");
  status.setAttribute("role", "status");
  const more = skillButton("Load more");
  more.hidden = true;
  root.replaceChildren(status, rows, more);
  const base = endpoint(snapshot.project) + "/runs" + (snapshot.historySlug ? "?slug=" + enc(snapshot.historySlug) : "");
  const h = { base, runs: new Map(), nodes: new Map(), next: null, rows, status, more };
  more.addEventListener("click", () => { if (h.next) fetchHistory(h, h.next); });
  return h;
}
function paintHistory(h) {
  const focused = document.activeElement;
  const rows = [...h.runs.values()].sort((a, b) => b.id - a.id).map(run => {
    let row = h.nodes.get(run.id);
    if (!row) {
      row = el("li", "skill-history-row");
      row.append(el("strong"), el("span"), el("span"), el("span"), el("span"), resultLink(run));
      h.nodes.set(run.id, row);
    }
    const [title, status, model, times, cost] = row.children;
    content(title, run.title);
    content(status, runLabel(run));
    content(model, run.model || "—");
    const dates = run.started + "/" + run.ended;
    if (times.dataset.dates !== dates) {
      times.dataset.dates = dates;
      times.replaceChildren("Started ", runTime(run.started), el("br"), "Ended ", runTime(run.ended));
    }
    content(cost, runCost(run.usage));
    return row;
  });
  syncChildren(h.rows, rows);
  h.more.hidden = !h.next;
  if (document.activeElement === document.body && focused.isConnected && !focused.hidden) focused.focus({ preventScroll: true });
  if (focused === h.more && h.more.hidden) rows.at(-1)?.lastChild.focus({ preventScroll: true });
  content(h.status, rows.length ? "" : "No runs yet.");
}
async function fetchHistory(h, before = null) {
  if (h.busy) { if (!before) h.refresh = true; return; }
  h.busy = true;
  h.more.setAttribute("aria-disabled", "true");
  try {
    const url = h.base + (before ? (h.base.includes("?") ? "&" : "?") + "before=" + before : "");
    const { runs, next_before: next } = await api("GET", url);
    if (list !== h) return;
    // Refresh loaded rows in place; keep older pages and their cursor.
    for (const run of runs) h.runs.set(run.id, run);
    if (!h.paged || before) h.next = next;
    if (before) h.paged = true;
    paintHistory(h);
  } catch (err) {
    if (list === h) content(h.status, err.message);
  } finally {
    h.busy = false;
    h.more.removeAttribute("aria-disabled");
    if (list === h && h.refresh) { h.refresh = false; fetchHistory(h); }
  }
}

function update(snapshot) {
  const fresh = listing?.data !== snapshot.data;
  listing = snapshot;
  if (!snapshot.visible) {
    if (document.hidden && state.view === "skills") return;
    syncDetail(snapshot, false);
    return;
  }
  if (waitingOpener) {
    if (waitingOpener.isConnected) waitingOpener.focus({ preventScroll: true });
    waitingOpener = null;
  }
  if (snapshot.data) {
    const jobs = new Map(snapshot.data.jobs.map(job => [job.slug, job]));
    for (const root of snapshot.grid.children) {
      const card = cardNodes.get(root) || buildCardRuns(root);
      card.reason.id = "skill-run-unavailable-" + root.dataset.slug;
      updateCard(card, jobs.get(root.dataset.slug), snapshot);
    }
  }
  syncDetail(snapshot, fresh);
  const key = snapshot.historyOpen ? JSON.stringify([snapshot.project, snapshot.historySlug]) : null;
  if (list?.key !== key) {
    list = key ? Object.assign(historyList(snapshot), { key }) : null;
    if (list) fetchHistory(list);
  } else if (list && fresh) fetchHistory(list);
}

function onEvents(events) {
  if (!listing?.visible || document.hidden || skillProject() !== listing.project) return;
  // A result's references can change independently of its run.
  if (!events.some(e => e.project === listing.project &&
      /^(triage_|task_delete$|kb_|sprint_update|skill_export$|skill_source_undo$)/.test(e.kind))) return;
  for (const root of listing.grid.children) {
    const card = cardNodes.get(root);
    if (card) readCardRun(card);
  }
  if (events.some(e => e.project === listing.project && e.kind.startsWith("triage_"))) detailPainted = null;
  syncDetail(listing, true);
}

feature({ name: "skill-runs", order: 552, bind: () => {
  onSkillList(update);
  window.addEventListener("kb-route", () => syncDetail(listing, false));
  window.addEventListener("popstate", () => syncDetail(listing, false));
  window.addEventListener("hashchange", () => syncDetail(listing, false));
}, onEvents });
