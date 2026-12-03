// PM local board: saved job run detail, cost labels and attributed references.
import { api, el, enc, feature, state, ui } from "/core.js";
import { openLinkedTask } from "/detail.js";
import { entryUrl, openUrl } from "/kb-events.js";
import { announce } from "/keys.js";
import { RUN_LABELS } from "/skills-card.js";
import { skillButton } from "/skills-editor.js";
import { triageTriggerAvailable, triggerControl, utcTime } from "/skill-schedule-display.js";

const REASONS = {
  launch_lost: "The runner did not start in time.",
  runner_lost: "The runner disappeared.",
  spawn_failed: "The runner could not start.",
  runner_error: "The agent exited with an error.",
  no_result: "The agent did not send a result.",
  stream_limit: "The agent output exceeded the limit.",
  source_read: "A source could not be read.",
  source_partial: "The source could not be read in full.",
  source_nondeterministic: "A source could not be read.",
  source_profile: "This model runner cannot read sources with tools disabled.",
  source_output: "The model returned an invalid set of additions.",
};
const TYPES = {
  task: "Task", triage: "Triage", knowledge: "Knowledge",
  sprint_update: "Sprint update", file: "File",
};
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const count = new Intl.NumberFormat();

export function runLabel(run) {
  return run?.reason === "answer_expired" ? "Question expired" : RUN_LABELS[run?.state] || "Never run";
}
export function runReason(run) {
  return run.state === "stopping" ? "Waiting for the runner to stop." : REASONS[run.reason];
}
function money(amount) {
  return "$" + amount.toFixed(6).replace(/(\.\d{2}\d*?)0+$/, "$1");
}
export function runCost(usage) {
  const cost = usage?.cost_usd;
  const label = cost == null ? "Cost not known" :
    (usage.cost_source === "claude_reported" ? "Runner reported " : "Estimated ") + money(cost);
  return usage?.partial ? "Recorded so far: " + label : label;
}
export function runTime(ts) {
  if (!ts || !Number.isFinite(Date.parse(ts))) return el("span", "muted", "—");
  const time = el("time", null, dateTime.format(new Date(ts)));
  time.dateTime = ts;
  return time;
}
export function runUrl(project, id) {
  return "/skills?project=" + enc(project) + "#run=" + id;
}

export function followLink(event, href) {
  if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (event.currentTarget.closest(".skill-run-detail")) {
    history.replaceState({ ...history.state,
      skillRunReturn: { focus: event.currentTarget.dataset.focus, scroll: window.scrollY } }, "");
  }
  openUrl(href);
}

function safeSlug(ref) {
  return typeof ref === "string" && ref !== "." && ref !== ".." && !/[\/\\\u0000-\u001f]/.test(ref) && !!ref;
}
function refHref(link, project) {
  const query = "?project=" + enc(project);
  if (link.kind === "knowledge" && safeSlug(link.ref)) return entryUrl(project, link.ref);
  if (!Number.isSafeInteger(link.ref) || link.ref < 1) return null;
  if (link.kind === "triage") return "/triage" + query + "#item=" + link.ref;
  if (link.kind === "sprint_update") return "/" + query + "#update=" + link.ref;
  return null;
}

function taskControl(project, ref, label) {
  const button = skillButton(label, "link");
  button.addEventListener("click", async () => {
    if (button.getAttribute("aria-disabled") === "true") return;
    button.setAttribute("aria-disabled", "true");
    try {
      const { task } = await api("GET", "/api/tasks/" + enc(project) + "/" + enc(ref));
      if (button.isConnected && state.view === "skills" && state.project === project) openLinkedTask(task, button);
    } catch (error) {
      if (button.isConnected) announce(error.status === 404 ? "Unavailable" : error.message);
    } finally {
      button.removeAttribute("aria-disabled");
    }
  });
  return button;
}

export function runChanges(run) {
  const list = el("ul", "skill-run-changes");
  for (const link of run.links) {
    if (!Object.hasOwn(TYPES, link.kind)) continue;
    const label = TYPES[link.kind] + " " + link.ref;
    const action = link.action;
    const href = link.available && refHref(link, run.project);
    const li = el("li");
    if (href) {
      const anchor = el("a", null, label);
      anchor.href = href;
      anchor.addEventListener("click", event => followLink(event, href));
      li.append(anchor);
    } else if (link.available && link.kind === "task" && safeSlug(link.ref)) {
      li.append(taskControl(run.project, link.ref, label));
    } else {
      li.append(label);
    }
    const control = li.firstElementChild;
    li.append(" (" + action + ")");
    if (!control && (!link.available || link.kind !== "file")) li.append(" Unavailable");
    if (control) control.dataset.focus = [link.event_id, link.kind, link.ref, link.action].join("/");
    list.append(li);
  }
  return list.childElementCount ? list : el("p", "muted", "No changes recorded.");
}

function facts(run) {
  const box = el("dl", "skill-run-facts");
  function fact(label, value) {
    const pair = el("div");
    const dd = el("dd");
    dd.append(value);
    pair.append(el("dt", null, label), dd);
    box.append(pair);
  }
  fact("State", runLabel(run));
  fact("Model", run.model || "—");
  const trigger = run.schedule_trigger;
  if (trigger) {
    const node = el("span");
    node.append(triggerControl(run.project, trigger, false));
    if (trigger.event?.kind === "triage_add") {
      triageTriggerAvailable(run.project, trigger).then(available => {
        if (!available || !node.isConnected) return;
        const link = triggerControl(run.project, trigger, true, followLink);
        link.dataset.focus = "schedule-trigger";
        node.replaceChildren(link);
        if (node.dataset.restore && document.activeElement === box.closest("section")?.querySelector("h3")) {
          link.focus({ preventScroll: true });
        }
      });
    }
    node.dataset.scheduleTrigger = "";
    fact("Trigger", node);
    if (trigger.due_utc != null) fact("Due", utcTime(trigger.due_utc));
  }
  const start = Date.parse(run.started) / 1000;
  fact("Started", trigger && Number.isFinite(start) ? utcTime(start) : runTime(run.started));
  fact("Ended", runTime(run.ended));
  fact("Time limit", run.max_minutes + (run.max_minutes === 1 ? " minute" : " minutes"));
  fact("Spend limit", run.budget_cents == null ? "No spend limit" : money(run.budget_cents / 100));
  for (const [key, label] of [
    ["input_tokens", "Input"], ["cached_input_tokens", "Cached input"],
    ["cache_creation_input_tokens", "Cache creation input"], ["output_tokens", "Output"],
  ]) {
    if (run.usage?.[key] != null) fact(label + " tokens", count.format(run.usage[key]));
  }
  if (!run.usage || ["input_tokens", "cached_input_tokens", "cache_creation_input_tokens", "output_tokens"]
      .every(key => run.usage[key] == null)) fact("Tokens", "Tokens not recorded");
  fact("Cost", runCost(run.usage));
  return box;
}

export function paintRunDetail(box, run, refresh) {
  const focused = box.contains(document.activeElement) && document.activeElement.dataset.focus;
  box.replaceChildren(facts(run));
  const reason = runReason(run);
  if (reason) box.append(el("p", "skill-run-reason", reason));
  if (run.diagnostic) box.append(el("p", "skill-run-text muted", run.diagnostic));
  if (run.result) {
    box.append(el("h4", null, "Result"), el("p", "skill-run-text", run.result.summary));
    if (run.result.detail) box.append(el("p", "skill-run-text", run.result.detail));
  }
  if (run.question) box.append(el("h4", null, "Question"), el("p", "skill-run-text", run.question.text));
  if (run.answer) box.append(el("h4", null, "Answer"), el("p", "skill-run-text", run.answer.text));
  box.append(el("h4", null, "Changes"), runChanges(run));
  const undo = ui.undoSourceAdditions?.(run, refresh);
  if (undo) box.append(undo);
  if (focused) {
    const target = [...box.querySelectorAll("[data-focus]")].find(node => node.dataset.focus === focused);
    if (focused === "schedule-trigger") {
      const trigger = box.querySelector("[data-schedule-trigger]");
      if (trigger) trigger.dataset.restore = "true";
    }
    (target || box.parentElement.querySelector("h3")).focus({ preventScroll: true });
  }
}

feature({ name: "skill-run-detail", order: 551 });
