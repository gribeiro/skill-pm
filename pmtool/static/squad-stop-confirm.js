// PM local board: the confirm in place before stopping a squad's lead from
// its row or its page's head (docs/design/squads.md section 7), with the archive confirm's
// look (css/860-squad-archive.css): the warning first and focused, what
// stopping loses, then Cancel and "Stop the lead" (the primary, last). Esc
// or Cancel closes it and focus goes back to Stop. One confirm per squad,
// kept across polls; squad-lead-actions.js places it and posts the stop.
import { el, feature } from "/core.js";

var confirms = {};
var stopper = null;   // squad-lead-actions.js run(), set by setStopper()

export function setStopper(fn) { stopper = fn; }

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

function and(list) {
  if (list.length < 2) return list.join("");
  return list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
}

function words(r) {
  var run = (r.running || []).map(function (t) { return t.title || t.slug; });
  if (run.length) {
    return { state: "open",
             item: "It is working on " + plural(run.length, "task", "tasks") + ": " + and(run) +
                   ". Their workers stop too, and work they haven't committed is lost.",
             after: "The tasks stay In progress. Resume starts the lead again and tells it to pick them up." };
  }
  return { state: "clear", item: "Nothing is in progress, so no work is lost.",
           after: "Resume, or a message to the squad, starts it again." };
}

function build(name) {
  var c = { name: name, from: null, shown: false, sig: "" };
  var id = "sq-stop-" + String(name).replace(/[^\w-]/g, "_");
  var node = c.node = el("div", "sq-arch-confirm sq-stop-confirm");
  node.id = id;
  node.setAttribute("role", "group");
  var msg = el("p", "sq-arch-msg", "Stop the lead of squad " + name + "?");
  msg.id = id + "-msg";
  msg.tabIndex = -1;
  node.setAttribute("aria-labelledby", msg.id);
  var list = el("ul", "sq-arch-items"), li = el("li"), after = el("p", "sq-arch-after");
  list.append(li);
  var row = el("div", "sq-arch-acts");
  var cancel = el("button", null, "Cancel"), go = el("button", "primary sq-stop-go", "Stop the lead");
  cancel.type = go.type = "button";
  row.append(cancel, go);
  node.append(msg, list, after, row);
  c.update = function (r) {
    var w = words(r), sig = JSON.stringify(w);
    if (sig === c.sig) return;
    c.sig = sig;
    node.dataset.state = w.state;
    li.textContent = w.item;
    after.textContent = w.after;
  };
  // `hold`: where it opens (a row's .sq-conf, or the squad page's lead
  // panel); else under the row of the button that opened it.
  c.show = function (from, hold) {
    c.from = from || c.from;
    c.shown = true;
    if (c.from) c.from.setAttribute("aria-expanded", "true");
    var row = c.from && c.from.closest(".sq-row");
    var holder = hold || (row && row.querySelector(".sq-conf"));
    if (holder && node.parentNode !== holder) holder.append(node);
    msg.focus({ preventScroll: true });
    node.scrollIntoView({ block: "nearest" });
  };
  c.close = function (refocus) {
    c.shown = false;
    node.remove();
    if (c.from && c.from.isConnected) {
      c.from.setAttribute("aria-expanded", "false");
      if (refocus) c.from.focus();
    }
  };
  cancel.addEventListener("click", function () { c.close(true); });
  node.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); c.close(true); }
  });
  go.addEventListener("click", function () {
    var from = c.from;
    c.close(false);
    if (from && from.isConnected) from.focus();
    if (stopper) stopper(name, "stop");
  });
  return c;
}

// The confirm of squad `name` (made once), filled for row `r`.
export function stopConfirm(name, r) {
  var c = confirms[name] || (confirms[name] = build(name));
  c.update(r);
  return {
    node: c.node,
    open: function (from, hold) { c.show(from, hold); },
    close: function (refocus) { c.close(refocus); },
    isOpen: function () { return c.shown; },
    update: function (row) { c.update(row); }
  };
}

feature({ name: "squad-stop-confirm", order: 834 });
