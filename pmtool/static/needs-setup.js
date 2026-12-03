// PM local board: a Needs you row that is not a question (kind "setup":
// pmtool/squad_setup.py, docs/needs-you.md). A squad whose type waits for
// your acceptance, or asks for a tool you haven't granted it, can't start
// until you run one command in a terminal. The row says which squad and
// why, and gives that command with Copy. Nothing here accepts or grants:
// the row has no choices and nothing to send, and it goes away by itself
// once you accepted the type or granted the tool (the next read after the
// event). The row itself opens the squad's thread, as a squad's question
// does.
import { el } from "/core.js";
import { command } from "/squad-lead-actions.js";

export function isSetup(item) { return !!(item && item.kind !== "skill" && item.read_only); }

// The row's sentence, for its name and the strip's label.
export function setupLine(item) {
  return item.question + " Run: " + item.command;
}

export function fillSetup(li, b, item) {
  var row = el("div", "needs-line needs-setup");
  var line = el("span", "needs-row-ask");
  line.append(el("span", "needs-q", item.question));
  row.append(line, command(item.command, "needs-setup-cmd"));
  li.append(row);
  li.classList.add("needs-setup-row");
  b.dataset.key = item.key;
  b.removeAttribute("aria-haspopup");
  b.removeAttribute("aria-expanded");
  b.addEventListener("click", function () {
    import("/squad-thread.js").then(function (m) { m.openThread(item.squad, { from: b }); });
  });
}
