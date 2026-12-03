// PM local board: shared schedule wording, timestamps and trigger links.
import { api, el, enc, feature } from "/core.js";
import { openUrl } from "/kb-events.js";

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const EVENTS = {
  sprint_close: "When a sprint closes",
  triage_add: "When a new triage item arrives",
};
export const ZONE_UNAVAILABLE = "The schedule’s time zone is unavailable.";
export const REVIEW = "Saved job changed. Review it and resume its schedule.";
export const SKIP_ARMED = "Next run will be skipped";

const PREFLIGHT = {
  model_unavailable: "Choose an available model.",
  price_unavailable: "Set a spend limit and choose a model with a known cost.",
  runner_unavailable: "The selected runner is not installed on this computer.",
  login_required: "Sign in to the selected runner and try again.",
  folders_unavailable: "The saved job’s folders are unavailable.",
  prerequisite_missing: "A saved job requirement is missing.",
  zone_unavailable: ZONE_UNAVAILABLE,
  agent_guard: "The selected runner was refused by the agent guard.",
};
const TIMERS = {
  absent: "Install the scheduler with pm skill schedule install",
  starting: "Scheduler starting",
  active: "Scheduler active",
  stopped: "Scheduler stopped",
  error: "Scheduler could not start",
};

export function scheduleEndpoint(project, slug) {
  return "/api/skills/" + enc(project) + "/jobs/" + enc(slug) + "/schedule";
}
export function scheduleUrl(project, slug) {
  return "/skills?project=" + enc(project) + "#schedule=" + enc(slug);
}
export function triggerLabel(trigger) {
  if (trigger.event?.kind === "sprint_close") return "Sprint closed " + trigger.event.sprint;
  if (trigger.event?.kind === "triage_add") return "New triage item #" + trigger.event.item;
  return { clock: "Scheduled", event: "Event", now: "Run now" }[trigger.source];
}
export function triggerControl(project, trigger, available, follow) {
  const label = triggerLabel(trigger);
  if (!available) return el("span", null, label);
  const link = el("a", "skill-schedule-link", label);
  link.href = "/triage?project=" + enc(project) + "#item=" + trigger.event.item;
  link.addEventListener("click", event => {
    if (follow) { follow(event, link.href); return; }
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openUrl(link.href);
  });
  return link;
}
export function triageTriggerAvailable(project, trigger) {
  const event = trigger.event;
  if (event?.kind !== "triage_add") return Promise.resolve(false);
  return api("GET", "/api/triage/" + enc(project) + "/" + event.item).then(() => true, () => false);
}
export function preflightReason(attempt) {
  return attempt?.outcome === "preflight_failed" ? PREFLIGHT[attempt.reason] : null;
}
export function attemptLabel(attempt) {
  if (attempt.outcome === "preflight_failed") {
    const reason = preflightReason(attempt);
    return reason ? "Could not start. " + reason : "Could not start";
  }
  return {
    claimed: "Started run #" + attempt.run_id,
    skipped: "Skipped",
    busy: "Skipped because the job was already open",
    daily_limit: "Daily schedule limit reached",
  }[attempt.outcome];
}
export function cadence(rule) {
  if (rule.kind === "interval") return "Every " + rule.hours + (rule.hours === 1 ? " hour" : " hours");
  if (rule.kind === "event") return EVENTS[rule.event];
  const day = rule.kind === "daily" ? "day" : WEEKDAYS[rule.weekday - 1];
  return "Every " + day + " at " + rule.time + " (" + rule.zone + ")";
}
export function timerLabel(scheduler) {
  return scheduler.timer_error === "Scheduler has missed a check" ?
    scheduler.timer_error : TIMERS[scheduler.timer_state];
}
export function scheduleState(schedule, scheduler) {
  const label = { failed: "Paused after 3 failures", review: REVIEW, paused: "Schedule paused" }[schedule.state];
  if (label || !scheduler) return label || "";
  if (scheduler.paused) return "All schedules paused";
  const timer = timerLabel(scheduler);
  return timer === TIMERS.active ? "" : timer;
}

export function utc(seconds) {
  return new Date(seconds * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

export function utcTime(seconds) {
  const time = el("time", null, utc(seconds));
  time.dateTime = new Date(seconds * 1000).toISOString();
  return time;
}

export function dueText(schedule, lastTick) {
  if (schedule.state !== "active") return "";
  if (schedule.rule.kind === "event") return "Waiting for an event";
  const due = schedule.next_due;
  if (due == null) return ZONE_UNAVAILABLE;
  let stamp = utc(due);
  const zone = schedule.rule.zone;
  if (zone) {
    try {
      const format = new Intl.DateTimeFormat("en-CA", {
        timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "longOffset",
      });
      const p = Object.fromEntries(format.formatToParts(due * 1000).map(part => [part.type, part.value]));
      stamp = p.year + "-" + p.month + "-" + p.day + " " + p.hour + ":" + p.minute +
        " " + zone + " " + (p.timeZoneName.slice(3) || "+00:00");
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
      stamp += " (" + zone + ")";
    }
  }
  return (lastTick != null && due <= lastTick ? "Due " : "Next run ") + stamp;
}

export function dollars(cents) { return "$" + (cents / 100).toFixed(2); }

feature({ name: "skill-schedule-display", order: 553 });
