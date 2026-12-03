// PM local board: schedule controls on saved jobs and global scheduler status.
import { api, el, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { openUrl } from "/kb-events.js";
import { reload } from "/needs-ask-data.js";
import { loadModels } from "/settings-models.js";
import { acceptSkillRun, acceptSkillSchedule, onSkillList, reconcileSkills } from "/skills.js";
import { content } from "/skills-card.js";
import { lockManualStart } from "/skill-runs.js";
import { skillButton } from "/skills-editor.js";
import { metaSep } from "/meta-line.js";
import {
  attemptLabel, cadence, dollars, dueText, preflightReason, REVIEW, scheduleEndpoint, scheduleState, scheduleUrl,
  SKIP_ARMED, timerLabel, utc,
} from "/skill-schedule-display.js";
import { closeScheduleDialog, openScheduleDialog } from "/skill-schedule-dialog.js";

const GLOBAL = "/api/skill-scheduler";
const MESSAGES = {
  save: "Schedule saved", pause: "Schedule paused", resume: "Schedule resumed",
  "skip-next": SKIP_ARMED, remove: "Schedule removed",
};
const SCHEDULE_EVENT = /^skill_schedule_(change|attempt)$/;

let snapshot, toolbar, scheduler, statusError, statusRead, statusDirty, statusTimer, globalBusy;
let local = false;
const cards = new WeakMap();

function scheduleAttention(schedule, scheduler, writable) {
  const state = scheduleState(schedule, scheduler);
  if (schedule.state === "failed") {
    return [state, "danger", preflightReason(schedule.last_attempt) || "This schedule stopped after repeated failures."];
  }
  if (schedule.state === "review") return ["Needs review", "you", REVIEW];
  if (schedule.state === "paused") {
    const hint = !writable ? "Automatic runs are paused." : schedule.approved_job_revision == null ?
      "Review the saved job and choose Resume schedule." : "Resume the schedule when you’re ready.";
    return [state, "amber", hint];
  }
  if (scheduler?.paused) return [state, "amber", "Automatic runs are paused across all projects."];
  return ["", "", ""];
}

function makeCard(root, footer, trigger, addItem) {
  const row = el("div", "skill-schedule-row");
  const attention = el("div", "skills-card-attention");
  const badge = el("span", "badge skill-schedule-state"), hint = el("p");
  attention.append(badge, hint);
  const due = el("p", "skill-schedule-due"), rule = el("p", "skill-schedule-rule");
  const timer = el("p", "skill-schedule-timer"), skip = el("p", "skill-schedule-skip", SKIP_ARMED);
  const attempt = el("div", "skills-card-fact meta-line skill-schedule-attempt-label");
  const attemptLabelNode = el("span"), observed = el("time");
  attempt.append(el("span", "skills-card-meta-label", "Last schedule attempt"), " ", attemptLabelNode, metaSep(), observed);
  row.append(attention, due, rule, timer, skip);
  footer.append(attempt);
  root.append(row);
  let entry, busy = false;
  const items = {
    edit: addItem("Schedule…", () => openDialog("save")),
    toggle: addItem("Pause schedule", () => {
      if (entry.job.schedule.state === "active") write("pause", entry.job).catch(() => {});
      else openDialog("resume");
    }),
    now: addItem("Run now", () => openDialog("run-now")),
    skip: addItem("Skip next run", () => write("skip-next", entry.job).catch(() => {})),
    history: addItem("Schedule history", () => {
      openUrl(scheduleUrl(entry.project, entry.job.slug));
      history.replaceState({ ...history.state, scheduleHistoryOpener: true }, "");
    }),
  };
  function openDialog(action) {
    openScheduleDialog({ action, job: entry.job, trigger, write });
  }
  function paint() {
    const { job, writable } = entry;
    const schedule = job.schedule;
    const [label, tone, guidance] = schedule ? scheduleAttention(schedule, scheduler, writable) : [];
    content(badge, label || "");
    badge.dataset.tone = tone || "";
    content(hint, guidance || "");
    attention.hidden = !label;
    content(due, schedule ? dueText(schedule, scheduler?.last_tick) || "No upcoming run" : "Not scheduled");
    content(rule, schedule ? cadence(schedule.rule) : "");
    content(timer, schedule && !label ? scheduleState(schedule, scheduler) || "" : "");
    skip.hidden = !schedule?.skip_next;
    const last = schedule?.last_attempt;
    attempt.hidden = !last;
    if (last) {
      const concise = schedule.state === "failed" && preflightReason(last);
      content(attemptLabelNode, concise ? "Could not start" : attemptLabel(last));
      observed.dateTime = new Date(last.observed * 1000).toISOString();
      content(observed, utc(last.observed));
    }
    items.edit.hidden = !writable;
    for (const key of ["toggle", "now", "skip"]) items[key].hidden = !writable || !schedule;
    items.history.hidden = !schedule && !job.schedule_revision;
    content(items.toggle, schedule?.state === "active" ? "Pause schedule" : "Resume schedule");
    content(items.skip, schedule?.skip_next ? SKIP_ARMED : "Skip next run");
    const unavailable = scheduler?.paused ? "All schedules are paused." : job.run_disabled_reason;
    for (const [key, button] of Object.entries(items)) {
      const reason = key === "now" ? unavailable : "";
      button.setAttribute("aria-disabled", String(!!(
        (key !== "history" && busy) || reason || (key === "skip" && schedule?.skip_next)
      )));
      button.title = reason || "";
      if (button.hidden && document.activeElement === button) {
        const fallback = items.edit.hidden ? (items.history.hidden ?
          root.querySelector('[role="menuitem"]:not([hidden])') : items.history) : items.edit;
        (fallback || trigger).focus({ preventScroll: true });
      }
    }
  }

  async function write(action, job, rule) {
    const scope = entry.project;
    const base = scheduleEndpoint(scope, job.slug);
    const revision = job.schedule_revision;
    const body = { revision };
    if (["save", "resume", "run-now"].includes(action)) body.job_revision = job.revision;
    if (rule) body.rule = rule;
    busy = true;
    if (action === "run-now") lockManualStart(root, true);
    paint();
    try {
      let result;
      if (action === "save") result = await api("PUT", base, body);
      else if (action === "remove") result = await api("DELETE", base + "?revision=" + revision);
      else result = await api("POST", base + "/" + action, body);
      if (result.run) {
        acceptSkillSchedule(scope, job.slug, { ...job.schedule, revision: revision + 1 }, revision + 1);
        acceptSkillRun(result.run, job.latest_run);
      } else {
        acceptSkillSchedule(scope, job.slug, result.schedule, result.schedule?.revision ?? revision + 1);
      }
      announce(result.run ? "Started run #" + result.run.id : MESSAGES[action]);
    } catch (error) {
      announce(error.message);
      throw error;
    } finally {
      busy = false;
      if (action === "run-now") lockManualStart(root, false);
      if (root.isConnected) paint();
      reconcileSkills();
      readStatus();
    }
  }

  cards.set(root, paint);
  return (job, writable, project) => { entry = { job, writable, project }; paint(); };
}

function buildToolbar(access) {
  const root = el("section", "skill-scheduler");
  root.setAttribute("aria-labelledby", "skill-scheduler-title");
  const heading = el("h3", null, "Schedule allowance");
  heading.id = "skill-scheduler-title";
  heading.tabIndex = -1;
  const total = el("strong"), accounting = el("p"), reset = el("p");
  const absent = el("strong", null, "Scheduler is not installed.");
  const last = el("p"), timer = el("p"), paused = el("p", null, "New scheduled runs are paused. Open runs can finish.");
  const status = el("p");
  status.setAttribute("role", "status");
  const button = skillButton("Pause all schedules");
  button.hidden = true;
  button.addEventListener("click", changeGlobal);
  const facts = el("div", "skill-scheduler-facts");
  facts.append(heading, total, accounting, reset);
  const controls = el("div", "skill-scheduler-controls");
  controls.append(absent, timer, last, paused, button);
  root.append(facts, controls, status);
  access.before(root);
  return { heading, total, accounting, reset, absent, last, timer, paused, status, button };
}

function paintStatus() {
  if (!toolbar) return;
  const { heading, total, accounting, reset, absent, last, timer, paused, status, button } = toolbar;
  content(status, statusError || (scheduler ? "" : "Loading scheduler…"));
  if (scheduler) {
    const { charged_cents: charged, reserved_cents: reserved, daily_cap_cents: cap } = scheduler;
    content(total, dollars(charged + reserved) + " / " + dollars(cap));
    content(accounting, dollars(charged) + " charged, " + dollars(reserved) + " reserved");
    content(reset, "Resets at " + utc(scheduler.reset_at));
    content(timer, timerLabel(scheduler));
    content(last, scheduler.last_tick == null ? "" : "Last check " + utc(scheduler.last_tick));
    content(button, scheduler.paused ? "Resume all schedules" : "Pause all schedules");
  }
  absent.hidden = scheduler?.timer_state !== "absent";
  paused.hidden = !scheduler?.paused;
  const focused = document.activeElement === button;
  button.hidden = !local || !scheduler;
  button.setAttribute("aria-disabled", String(!!globalBusy));
  if (button.hidden && focused) heading.focus({ preventScroll: true });
  for (const root of snapshot.grid.children) cards.get(root)?.();
}

async function readStatus() {
  if (!snapshot?.visible) return;
  if (statusRead || globalBusy) { statusDirty = true; return; }
  const request = statusRead = {};
  statusDirty = false;
  try {
    const { scheduler: next } = await api("GET", GLOBAL);
    if (statusRead !== request) return;
    scheduler = next;
    statusError = "";
  } catch (error) {
    if (statusRead === request) statusError = error.message;
  } finally {
    if (statusRead === request) {
      statusRead = null;
      paintStatus();
      if (statusDirty) readStatus();
    }
  }
}

async function changeGlobal() {
  if (!local || !scheduler || globalBusy) return;
  globalBusy = true;
  statusRead = null;
  paintStatus();
  const resume = scheduler.paused;
  try {
    const result = await api("POST", GLOBAL + (resume ? "/resume" : "/pause"), { revision: scheduler.revision });
    scheduler = result.scheduler;
    statusError = "";
    announce(resume ? "All schedules resumed" : "All schedules paused");
  } catch (error) {
    announce(error.message);
  } finally {
    globalBusy = false;
    paintStatus();
    reconcileSkills();
    readStatus();
  }
}

function update(next) {
  const opened = next.visible && !snapshot?.visible;
  const changedProject = snapshot?.project !== next.project;
  if (snapshot && (snapshot.project !== next.project || state.view !== "skills")) closeScheduleDialog();
  snapshot = next;
  if (!next.visible) {
    clearInterval(statusTimer);
    return;
  }
  if (opened) {
    toolbar ||= buildToolbar(next.access);
    loadModels().then(access => { local = access.this_computer; paintStatus(); }).catch(() => {});
    readStatus();
    statusTimer = setInterval(readStatus, 60_000);
  }
  if (!opened && changedProject) readStatus();
  if (next.data) local = next.data.this_computer;
  paintStatus();
}

function onEvents(events) {
  if (events.some(event => SCHEDULE_EVENT.test(event.kind))) {
    reload();
    readStatus();
  }
}

feature({
  name: "skill-schedules", order: 553, bind: () => onSkillList(update), onEvents,
  ui: { buildSkillScheduleCard: makeCard },
});
