// PM local board: a read-only Needs you setup row for a squad or source.
// It gives the reason and a terminal command with Copy. The row opens
// the squad's thread or Sources settings.
import { el } from "/core.js";
import { command } from "/squad-lead-actions.js";

export function isSetup(item) { return !!(item && item.kind !== "skill" && item.read_only); }

// The row's sentence, for its name and the strip's label.
export function setupLine(item) {
  return item.source ? item.question : item.question + " Run: " + item.command;
}

export function fillSetup(li, b, item) {
  var row = el("div", "needs-line needs-setup");
  var line = el("span", "needs-row-ask");
  line.append(el("span", "needs-q", item.source ? item.context : item.question));
  row.append(line, command(item.command, "needs-setup-cmd"));
  li.append(row);
  li.classList.add("needs-setup-row");
  b.dataset.key = item.key;
  b.removeAttribute("aria-haspopup");
  b.removeAttribute("aria-expanded");
  b.addEventListener("click", function () {
    if (item.source) import("/settings.js").then(function (m) { m.openSettings("sources"); });
    else import("/squad-thread.js").then(function (m) { m.openThread(item.squad, { from: b }); });
  });
}
