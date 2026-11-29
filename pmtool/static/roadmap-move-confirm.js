// PM local board: the in-place confirm before a planned goal's move that
// warns (roadmap-move.js; docs/roadmap.md, section 15). It opens under the
// goal's card, as the squad archive confirm does (squad-archive-confirm.js):
//   "Sprint 25 would run before work it builds on:"
//   - “Codex run” (Sprint 25) depends on “Squads API” (Sprint 22), which
//     would now run after it
//   "If you move it: Sprint 25 runs before Sprint 22. Next sprint: Sprint 25."
//   Cancel, Move anyway (last).
// The warning comes first and takes focus, so a screen reader hears it
// before the buttons; Esc or Cancel closes it and nothing moves (a dragged
// goal is still in its place: nothing moved while it was dragged). The
// row keeps the panel across polls (roadmap-list.js doesn't rebuild a row
// that holds one, .rm-hold).
import { el, feature } from "/core.js";
import { sprintLabel } from "/sprint-label.js";

var open = null;

function q(t) { return "“" + t + "”"; }

// The warning's lines, with the tasks' titles (`tasks`: slug -> title).
export function warningLines(mv, tasks) {
  var out = [];
  (mv.warnings || []).forEach(function (w) {
    (w.tasks || []).forEach(function (t) {
      out.push(q(tasks[t.task] || t.task) + " (" + sprintLabel(w.sprint) + ") depends on " +
               q(tasks[t.depends_on] || t.depends_on) + " (" + sprintLabel(w.builds_on) + "), which would now run after it");
    });
  });
  return out;
}

function lead(mv) {
  var who = [];
  (mv.warnings || []).forEach(function (w) { if (who.indexOf(w.sprint) < 0) who.push(w.sprint); });
  return who.map(function (s) { return sprintLabel(s); }).join(" and ") + " would run before work " +
         (who.length > 1 ? "they build" : "it builds") + " on:";
}

function summary(mv) {
  var bits = (mv.pairs || []).map(function (p) { return p.text; });
  var s = bits.length ? "If you move it: " + bits.slice(0, 3).join("; ") + (bits.length > 3 ? "; and " + (bits.length - 3) + " more" : "") + "." : "";
  if (mv.next_sprint && mv.next_sprint !== mv.next_sprint_before) s += (s ? " " : "") + "Next sprint: " + sprintLabel(mv.next_sprint) + ".";
  return s;
}

export function closeConfirm(silent) {
  if (!open) return;
  var o = open;
  open = null;
  o.node.remove();
  if (o.li) o.li.classList.remove("rm-hold");
  if (!silent) o.cancel();
}

export function confirmOpen() { return !!open; }

// opts: {li, item, move, tasks, go() (a promise), cancel()}.
export function confirmMove(opts) {
  closeConfirm(true);
  var li = opts.li, node = el("div", "rm-move-confirm");
  node.setAttribute("role", "group");
  var msg = el("p", "rm-move-msg", lead(opts.move));
  msg.id = "rm-move-msg";
  msg.tabIndex = -1;
  node.setAttribute("aria-labelledby", msg.id);
  var ul = el("ul", "rm-move-items");
  warningLines(opts.move, opts.tasks || {}).forEach(function (t) { ul.append(el("li", null, t)); });
  var after = el("p", "rm-move-after", summary(opts.move));
  after.hidden = !after.textContent;
  var acts = el("div", "rm-move-acts");
  var cancel = el("button", "rm-move-cancel", "Cancel"), go = el("button", "primary rm-move-go", "Move anyway");
  cancel.type = go.type = "button";
  cancel.addEventListener("click", function () { closeConfirm(false); });
  go.addEventListener("click", function () {
    if (go.disabled) return;
    go.disabled = true;
    go.textContent = "Moving…";
    var o = open;
    closeConfirm(true);
    Promise.resolve(opts.go()).catch(function () { /* roadmap-move.js shows it */ });
    return o;
  });
  acts.append(cancel, go);
  node.append(msg, ul, after, acts);
  node.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    e.preventDefault();
    e.stopPropagation();
    closeConfirm(false);
  });
  open = { node: node, li: li, cancel: opts.cancel };
  if (li && li.isConnected) {
    li.classList.add("rm-hold");
    li.append(node);
  } else document.querySelector(".rm-seq").prepend(node);
  msg.focus({ preventScroll: false });
  return node;
}

feature({ name: "roadmap-move-confirm", order: 803 });
