// PM local board: the in-place confirm for archiving a squad (the Squads
// page's Archive button, squad-archive.js). It asks the guard first (GET
// .../archive) and then says, in place under the card's actions:
//   - nothing open: one sentence on what archiving does, Cancel, Archive;
//   - something open: each open item in plain words (a running lead is
//     stopped first, tasks in progress, unmerged commits, unread messages,
//     an open question) and a button that says what it does ("Stop the
//     lead and archive", "Archive anyway");
//   - refused (the QA squad while QA is on, already archived): the reason
//     and Close, no confirm;
//   - pm couldn't check the lead: the reason and Check again.
// The warning comes first in the panel and takes focus when it opens, so a
// screen reader hears it before the buttons. Esc or Cancel closes it and
// focus goes back to the card's Archive button. A refusal from the POST
// (busy, or the state changed since the guard) shows in place and asks the
// guard again. The panel is a node the caller keeps across polls.
import { el, errorText, feature } from "/core.js";
import { announce } from "/keys.js";
import { WHAT_IT_DOES, archive, confirmLabel, guard, itemText, refusedText } from "/squad-archive-data.js";

var seq = 0;

// opts: {name, from (the button to focus after), done(res, items), closed()}.
// Returns {node, open(), close(), busy()}.
export function confirmPanel(opts) {
  var id = "sq-arch-c" + (++seq), name = opts.name;
  var node = el("div", "sq-arch-confirm");
  node.setAttribute("role", "group");
  node.setAttribute("aria-labelledby", id + "-msg");
  node.hidden = true;
  var msg = el("p", "sq-arch-msg");
  msg.id = id + "-msg";
  msg.tabIndex = -1;
  var err = el("p", "sq-arch-err");
  err.hidden = true;
  var list = el("ul", "sq-arch-items");
  var after = el("p", "sq-arch-after");
  var acts = el("div", "sq-arch-acts");
  node.append(msg, err, list, after, acts);
  var items = [], posting = false, n = 0;

  function button(text, cls, fn) {
    var b = el("button", cls || null, text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  function close(silent) {
    n++;
    posting = false;
    node.hidden = true;
    node.dataset.state = "";
    if (opts.closed) opts.closed();
    if (!silent && opts.from && opts.from.isConnected) opts.from.focus();
  }
  function fail(text) {
    err.textContent = text;
    err.hidden = !text;
  }
  function paint(g, focus) {
    var refused = g.refused, unknown = g.open.some(function (i) { return i.kind === "lead_unknown"; });
    var real = g.open.filter(function (i) { return i.kind !== "branch_unchecked"; });
    items = g.open;
    list.replaceChildren.apply(list, (refused ? [] : g.open).map(function (i) {
      var li = el("li", null, itemText(i));
      li.dataset.kind = i.kind;
      return li;
    }));
    list.hidden = refused || !g.open.length;
    node.dataset.state = refused ? "refused" : unknown ? "unknown" : real.length ? "open" : "clear";
    var cancel = button(refused ? "Close" : "Cancel", null, function () { close(); });
    if (refused) {
      msg.textContent = refusedText(name, refused);
      after.hidden = true;
      acts.replaceChildren(cancel);
    } else if (unknown) {
      msg.textContent = "Squad " + name + " can't be archived yet:";
      after.hidden = true;
      acts.replaceChildren(cancel, button("Check again", "primary", function () { ask(true); }));
    } else {
      msg.textContent = real.length ? "Archive squad " + name + "? It still has open work:" : "Archive squad " + name + "?";
      after.textContent = WHAT_IT_DOES;
      after.hidden = false;
      var go = button(confirmLabel(g.open), "danger sq-arch-go", send);
      acts.replaceChildren(cancel, go);
    }
    if (focus) msg.focus({ preventScroll: true });
  }
  function ask(focus, why) {
    var at = ++n;
    node.dataset.state = "loading";
    msg.textContent = "Checking what is still open in squad " + name + "…";
    list.hidden = after.hidden = true;
    acts.replaceChildren();
    if (!why) fail("");
    return guard(name).then(function (g) {
      if (at !== n) return;
      paint(g, focus);
      if (why) announce(why + " " + msg.textContent);
    }, function (x) {
      if (at !== n) return;
      node.dataset.state = "error";
      msg.textContent = errorText("Couldn't check squad " + name + ": ", x);
      acts.replaceChildren(button("Cancel", null, function () { close(); }),
                           button("Try again", "primary", function () { ask(true); }));
      if (focus) msg.focus({ preventScroll: true });
    });
  }
  function send() {
    if (posting) return;
    posting = true;
    var at = n, go = acts.querySelector(".sq-arch-go");
    if (go) { go.disabled = true; go.textContent = "Archiving…"; }
    archive(name, items.length > 0).then(function (res) {
      posting = false;
      if (at !== n) return;
      var had = items;
      close(true);
      opts.done(res, had);
    }, function (x) {
      posting = false;
      if (at !== n) return;
      var b = x && x.body, reason = b && b.reason;
      var why = reason === "busy" ? "Squad " + name + " is busy: a launch, resume or wake is under way. Try again in a moment."
        : reason === "open" ? "Something changed since pm checked: here is what is open now."
        : reason === "archived" ? "Squad " + name + " was archived already."
        : errorText("Couldn't archive squad " + name + ": ", x);
      if (reason === "archived") { close(true); opts.done(null, []); announce(why); return; }
      fail(why);
      if (x && x.status === 409) ask(true, why);
      else {
        if (go) { go.disabled = false; go.textContent = confirmLabel(items); }
        announce(why);
        msg.focus({ preventScroll: true });
      }
    });
  }
  node.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    e.preventDefault();
    e.stopPropagation();
    close();
  });
  return {
    node: node,
    open: function () {
      if (!node.hidden) { msg.focus({ preventScroll: true }); return; }
      node.hidden = false;
      fail("");
      ask(true);
      msg.focus({ preventScroll: true });
    },
    close: close,
    isOpen: function () { return !node.hidden; }
  };
}

feature({ name: "squad-archive-confirm", order: 834 });
