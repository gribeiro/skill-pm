// PM local board: the Triage page's item pane and wording (triage.js): the
// selected item's facts (status, who reported it, the task it was found
// during, suggested priority, labels, the task it became or duplicates),
// its detail and its action buttons (triage-forms.js handles them).
import { ui, ALL, el, feature, state, when } from "/core.js";
import { isOpen } from "/triage.js";
import { keepFitting } from "/word-fit.js";
import { sprintText } from "/sprint-label.js";

export var SOURCE = { worker: "A worker", pm: "The PM", you: "You", qa: "QA", assistant: "The PM assistant" };
var paneSig = "";

export function resetPane() { paneSig = ""; }

export function taskLink(prefix, project, slug, title) {
  var b = el("button", "link triage-task");
  b.type = "button";
  b.dataset.task = project + "--" + slug;
  if (prefix) b.append(el("span", "triage-task-pre", prefix));
  // The name ends at a word where it doesn't fit (word-fit.js); the
  // button's name keeps it whole.
  var name = el("span", "triage-task-name");
  b.append(name);
  keepFitting(name, title || slug, { named: b, label: (prefix || "") + (title || slug) });
  return b;
}

export function statusText(it) {
  if (it.status === "accepted") return it.task ? "Accepted as a task" : "Accepted (the task was dropped)";
  if (it.status === "declined") return "Declined: " + it.reason;
  if (it.status === "duplicate") return it.task ? "Marked as a duplicate" : "Duplicate (the task was dropped)";
  if (it.status === "snoozed") return "Snoozed until " + untilText(it);
  return it.woke ? "New, back from snooze" : "New";
}

export function untilText(it) {
  var u = it.snoozed_until || "";
  if (u.indexOf("sprint:") === 0) return sprintText(u.slice(7)) + " starts";
  return when(u);
}

function sigOf(it) { return it ? JSON.stringify(it) + (state.project === ALL) : ""; }

// The selected item `it` (key `k`) in `pane`, rebuilt only when it changed
// and no form is open (`busy`): the form keeps what was typed.
export function paintPane(pane, it, k, busy) {
  if (busy) return;
  var sig = (k || "") + "\u0002" + sigOf(it);
  if (sig === paneSig) return;
  paneSig = sig;
  pane.replaceChildren();
  pane.hidden = !it;
  if (!it) return;
  var h = el("h3", "triage-pane-title", it.title);
  h.id = "triage-pane-title";
  h.tabIndex = -1;
  var dl = el("dl", "triage-facts");
  function fact(k, v) { dl.append(el("dt", null, k)); var dd = el("dd"); dd.append(v); dl.append(dd); }
  fact("Status", statusText(it));
  fact("Reported by", (SOURCE[it.source] || it.source) + ", " + when(it.created));
  if (it.from_task) fact("Found during", taskLink("", it.project, it.from_task, it.from_task_title));
  fact("Suggested priority", it.suggested_priority || "None");
  if (it.labels.length) fact("Labels", it.labels.join(", "));
  if (it.task) fact(it.status === "duplicate" ? "Duplicate of" : "Task", taskLink("", it.project, it.task, it.task_title));
  if (state.project === ALL) fact("Project", it.project);
  var detail = el("p", "triage-detail", it.detail || "No detail.");
  var actions = el("div", "triage-actions");
  actions.setAttribute("role", "group");
  actions.setAttribute("aria-label", "Actions");
  if (isOpen(it)) {
    [["accept", "Accept", "1"], ["decline", "Decline", "2"], ["duplicate", "Duplicate", "3"], ["snooze", "Snooze", "H"]]
      .forEach(function (a, i) {
        var b = el("button", i === 0 ? "primary" : null, a[1]);
        b.type = "button";
        b.dataset.action = a[0];
        b.setAttribute("aria-keyshortcuts", a[2].toLowerCase());
        b.append(el("kbd", null, a[2]));
        actions.append(b);
      });
  }
  if (it.status === "snoozed" || it.status === "declined" || it.status === "duplicate" || (it.status === "accepted" && !it.task)) {
    var r = el("button", null, it.status === "snoozed" ? "Wake now" : "Reopen");
    r.type = "button";
    r.dataset.action = "reopen";
    actions.append(r);
  }
  pane.append(h, dl, detail);
  const sources = it.sources_used && ui.sourceCredit?.(it.sources_used, it.project);
  if (sources) pane.append(sources);
  pane.append(actions, el("div", "triage-form-slot"));
}

feature({ name: "triage-pane", order: 322 });
