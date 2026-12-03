// PM local board: read-only Needs you row for a schedule paused on failure.
import { el, feature, state } from "/core.js";
import { openUrl } from "/kb-events.js";
import { command } from "/squad-lead-actions.js";
import { scheduleUrl } from "/skill-schedule-display.js";

export function fillScheduleNeed(li, button, item) {
  const row = el("div", "needs-line needs-setup");
  const line = el("span", "needs-row-ask");
  line.append(el("span", "needs-q", item.body));
  row.append(line, command(item.command, "needs-setup-cmd"));
  li.append(row);
  li.classList.add("needs-setup-row");
  button.dataset.key = item.key;
  button.removeAttribute("aria-haspopup");
  button.addEventListener("click", () => {
    const href = scheduleUrl(item.project, item.job);
    if (state.project === item.project) openUrl(href);
    else location.assign(href);
  });
}

feature({ name: "skill-schedule-need", order: 157 });
