// PM local board: job-filtered schedule attempts and their linked runs.
import { api, el, enc, feature, state } from "/core.js";
import { openUrl } from "/kb-events.js";
import { announce } from "/keys.js";
import { syncChildren } from "/reconcile.js";
import { openResult } from "/skill-runs.js";
import { OPEN_STATES, content } from "/skills-card.js";
import { skillButton } from "/skills-editor.js";
import { runCost, runLabel, runReason, runUrl } from "/skill-run-detail.js";
import {
  attemptLabel, scheduleEndpoint, scheduleUrl, triageTriggerAvailable, triggerControl, utcTime,
} from "/skill-schedule-display.js";
import { onSkillList } from "/skills.js";

let snapshot, panel, listing, opener, parked;

function build() {
  const root = el("section", "skill-schedule-history");
  root.setAttribute("aria-labelledby", "skill-schedule-history-title");
  const head = el("div", "skills-history-head");
  const heading = el("h3");
  heading.id = "skill-schedule-history-title";
  heading.tabIndex = -1;
  const back = skillButton("Back to saved jobs");
  back.addEventListener("click", () => {
    if (history.state?.scheduleHistoryOpener) history.back();
    else openUrl("/skills?project=" + enc(snapshot.project));
  });
  head.append(heading, back);
  const status = el("p", "muted");
  status.setAttribute("role", "status");
  const rows = el("ul", "skill-schedule-attempts");
  const more = skillButton("Load more");
  more.addEventListener("click", () => {
    if (listing?.next) fetchAttempts(listing, listing.next);
  });
  root.append(head, status, rows, more);
  snapshot.grid.before(root);
  return { root, heading, status, rows, more };
}

function showCurrent(refresh = false) {
  if (document.hidden && state.view === "skills") return;
  const project = snapshot?.visible && snapshot.project;
  const slug = project && new URLSearchParams(location.hash.slice(1)).get("schedule");
  const key = slug && scheduleUrl(project, slug);
  if (!panel && !key) return;
  panel ||= build();
  const view = panel.root.parentElement;
  if (!key) {
    if (!listing) return;
    parked = snapshot.visible && location.hash.startsWith("#run=") ? listing : null;
    listing = null;
    panel.root.hidden = true;
    view.classList.remove("skill-schedule-open");
    if (snapshot.visible && !location.hash) {
      const focus = opener?.focus;
      window.scrollTo(0, opener?.scroll || 0);
      (focus?.getClientRects().length ? focus : view.querySelector("h2")).focus({ preventScroll: true });
    }
    if (!location.hash || !snapshot.visible) opener = null;
    return;
  }
  const job = snapshot.data?.jobs.find(item => item.slug === slug);
  content(panel.heading, job ? "Schedule history for " + job.title : "Schedule history");
  if (listing?.key === key) {
    if (refresh) fetchAttempts(listing);
    return;
  }
  if (parked?.key === key) {
    listing = parked;
    parked = null;
    panel.root.hidden = false;
    view.classList.add("skill-schedule-open");
    window.scrollTo(0, listing.returnScroll || 0);
    (listing.returnLink || panel.heading).focus({ preventScroll: true });
    fetchAttempts(listing);
    return;
  }
  parked = null;
  const card = [...snapshot.grid.children].find(root => root.dataset.slug === slug);
  opener = { focus: card?.querySelector(".skills-card-actions"), scroll: window.scrollY };
  listing = { key, project, slug, rows: new Map() };
  panel.root.hidden = false;
  view.classList.add("skill-schedule-open");
  panel.rows.replaceChildren();
  panel.more.hidden = true;
  content(panel.status, "Loading…");
  window.scrollTo(0, 0);
  panel.heading.focus({ preventScroll: true });
  fetchAttempts(listing);
}

function makeRow(list, attempt) {
  const root = el("li", "skill-schedule-attempt");
  root.tabIndex = -1;
  const trigger = el("div", "skill-attempt-trigger");
  const occurred = el("div", "muted skill-attempt-occurred");
  const observed = el("div", "muted skill-attempt-observed");
  observed.append("Observed ", utcTime(attempt.observed));
  const outcome = el("div", "skill-attempt-outcome");
  const label = el("strong", null, attemptLabel(attempt));
  const usage = el("span", "muted");
  const reason = el("span", "muted");
  const started = el("div", "muted");
  root.dataset.outcome = attempt.outcome;
  trigger.append(triggerControl(list.project, attempt, false));
  if (attempt.due_utc != null) occurred.append("Due ", utcTime(attempt.due_utc));
  outcome.append(label, usage, reason, started);
  root.append(trigger, occurred, observed, outcome);
  let result;
  if (attempt.run_id != null) {
    result = el("a", "skill-schedule-link", "Run #" + attempt.run_id);
    result.href = runUrl(list.project, attempt.run_id);
    result.addEventListener("click", event => {
      list.returnLink = result;
      list.returnScroll = window.scrollY;
      openResult(event, result);
    });
    root.append(result);
  }
  return { root, trigger, occurred, label, usage, reason, started, result };
}

function readEvent(list, attempt, row) {
  if (!attempt.event_id || row.eventChecked) return;
  row.eventChecked = true;
  api("GET", "/api/events?project=" + enc(list.project) + "&since=" + (attempt.event_id - 1) + "&limit=1")
    .then(({ events }) => {
      const event = events[0];
      const time = Date.parse(event?.ts) / 1000;
      if (event?.id === attempt.event_id && event.project === list.project &&
          event.kind === attempt.event?.kind && Number.isFinite(time)) {
        row.occurred.append("Event ", utcTime(time));
      } else {
        content(row.occurred, "Event time unavailable");
      }
    }).catch(() => {});
}

function readTriage(list, attempt, row, recheckTriage) {
  if (attempt.event?.kind !== "triage_add" || (row.triageChecked && !recheckTriage)) return;
  row.triageChecked = true;
  const request = row.triageRead = {};
  triageTriggerAvailable(list.project, attempt).then(available => {
    if (row.triageRead !== request || row.triageAvailable === available) return;
    row.triageAvailable = available;
    const focused = row.trigger.contains(document.activeElement);
    const node = triggerControl(list.project, attempt, available);
    row.trigger.replaceChildren(node);
    if (focused) (available ? node : row.root).focus({ preventScroll: true });
  });
}

function readRun(list, attempt, row) {
  if (!row.result || row.reading || row.settled) return;
  row.reading = true;
  api("GET", "/api/skills/" + enc(list.project) + "/runs/" + attempt.run_id).then(({ run }) => {
    content(row.label, runLabel(run));
    content(row.usage, runCost(run.usage));
    content(row.reason, runReason(run) || "");
    if (row.startTime !== run.started) {
      row.startTime = run.started;
      const time = Date.parse(run.started) / 1000;
      row.started.replaceChildren(...(Number.isFinite(time) ? ["Started ", utcTime(time)] : []));
    }
    row.settled = !OPEN_STATES.has(run.state) && attempt.charged_cents != null;
  }, error => {
    if (error.status === 404) content(row.label, "Run unavailable");
  }).finally(() => { row.reading = false; });
}

async function fetchAttempts(list, before = null) {
  if (list.busy) { if (!before) list.refresh = true; return; }
  list.busy = true;
  panel.more.setAttribute("aria-disabled", "true");
  try {
    const { attempts, next_before: next } = await api("GET",
      scheduleEndpoint(list.project, list.slug) + "/history" + (before ? "?before=" + before : ""));
    if (listing !== list) return;
    for (const attempt of attempts) {
      const row = list.rows.get(attempt.id) || makeRow(list, attempt);
      list.rows.set(attempt.id, row);
      row.attempt = attempt;
    }
    for (const row of list.rows.values()) {
      readEvent(list, row.attempt, row);
      readTriage(list, row.attempt, row, false);
      readRun(list, row.attempt, row);
    }
    if (!list.paged || before) list.next = next;
    if (before) list.paged = true;
    const rows = [...list.rows].sort(([a], [b]) => b - a).map(([, row]) => row.root);
    const focused = document.activeElement;
    syncChildren(panel.rows, rows);
    panel.more.hidden = !list.next;
    if (focused === panel.more && panel.more.hidden) (rows.at(-1) || panel.heading).focus();
    else if (document.activeElement === document.body && focused.getClientRects().length) focused.focus({ preventScroll: true });
    content(panel.status, rows.length ? "" : "No schedule attempts yet.");
  } catch (error) {
    if (listing === list) {
      content(panel.status, error.message);
      if (before) announce(error.message);
    }
  } finally {
    list.busy = false;
    if (listing === list) {
      panel.more.removeAttribute("aria-disabled");
      if (list.refresh) { list.refresh = false; fetchAttempts(list); }
    }
  }
}

function update(next) {
  const fresh = snapshot?.data !== next.data;
  snapshot = next;
  showCurrent(fresh);
}

function onEvents(events) {
  if (!listing || !snapshot?.visible) return;
  if (events.some(event => event.project === listing.project && event.kind.startsWith("triage_"))) {
    for (const row of listing.rows.values()) readTriage(listing, row.attempt, row, true);
  }
}

feature({ name: "skill-schedule-history", order: 554, onEvents, bind: () => {
  onSkillList(update);
  for (const name of ["kb-route", "popstate", "hashchange"]) {
    window.addEventListener(name, () => showCurrent());
  }
} });
