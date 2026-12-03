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
import {
  attemptLabel, cadence, dollars, dueText, scheduleEndpoint, scheduleState, scheduleUrl,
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

function makeCard(root, trigger, addItem) {
  const row = el("div", "skill-schedule-row");
  const rule = el("strong"), status = el("strong", "skill-schedule-state");
  const review = el("p", "muted", "Review the saved job and choose Resume schedule.");
  const due = el("p", "skill-schedule-due"), skip = el("p", "skill-schedule-skip", SKIP_ARMED), attempt = el("p");
  row.append(rule, status, review, due, skip, attempt);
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
    row.hidden = !schedule;
    if (schedule) {
      content(rule, cadence(schedule.rule));
      row.dataset.state = schedule.state;
      row.dataset.timerStatus = String(schedule.state === "active" && !scheduler?.paused);
      content(status, scheduleState(schedule, scheduler));
      review.hidden = schedule.state !== "paused" || schedule.approved_job_revision != null;
      content(due, dueText(schedule, scheduler?.last_tick));
      skip.hidden = !schedule.skip_next;
      content(attempt, schedule.last_attempt ? attemptLabel(schedule.last_attempt) : "");
      attempt.dataset.outcome = schedule.last_attempt?.outcome || "";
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

function buildToolbar(grid) {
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
  grid.before(root);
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
    toolbar ||= buildToolbar(next.grid);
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
