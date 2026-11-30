// PM local board: moving a Roadmap goal (roadmap-list.js's drag, keys and
// Move menu all end here; docs/roadmap.md, section 15).
//   - A planned goal's move changes which sprint runs when, so it is
//     previewed first (POST .../items/<id>/move/preview): with warnings
//     (its sprint has tasks that depend on a sprint it would now run
//     before) the in-place confirm lists them (roadmap-move-confirm.js),
//     Move anyway / Cancel; without, it applies at once.
//   - Proposed and approved goals change no sprint: they apply at once.
//   - Applied: the board's sprints take the run order the move returns
//     (state.sprints, so the Planned group, the sprint picker and the strip
//     follow without a reload), then the full refetch confirms it; the
//     Undo toast says what changed in the store's own words (pairs[].text)
//     and "Next sprint: X" when it changed. Undo (or Ctrl+Z) posts the
//     move's event to .../moves/undo; a refusal shows the server's
//     sentence. Nothing here says a move is safe: with no dependency
//     recorded, it says nothing about it.
//   - Refused: a 400's sentence shows in place under the goal; a 409 (lost
//     a race) reloads the roadmap and the sprints and says so.
//   - Esc while a preview is on its way cancels the move.
import { api, el, enc, feature, refresh, state } from "/core.js";
import { announce } from "/keys.js";
import { say, undoable } from "/undo.js";
import { sprintLabel } from "/sprint-label.js";
import { findItem, load, write } from "/roadmap-data.js";
import { confirmMove } from "/roadmap-move-confirm.js";

var list = { repaint: function () {}, want: function () {} };
var pending = null, seq = 0;

// roadmap-list.js: repaint() draws the page again, want(id, sel) asks it
// to focus `sel` in goal `id`'s row on its next paint.
export function bindMoves(hooks) { list = hooks; }

export function busy() { return !!pending; }

function cap(s) { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1); }
function q(t) { return "“" + t + "”"; }

// ------------------------------------------------------------ words

// What a move changed: "Moved “X” ahead of “Y”. Sprint 25 runs before
// Sprint 21. Next sprint: Sprint 25." (at most three pairs, then a count).
export function changeText(mv, title) {
  var head = mv.ahead_of ? "Moved " + q(title) + " ahead of " + q(mv.ahead_of.title)
    : mv.behind ? "Moved " + q(title) + " behind " + q(mv.behind.title) : "Moved " + q(title);
  var t = sprintText(mv);
  return head + "." + (t ? " " + t : "");
}

// The sprints' part: the pairs, then "Next sprint: X", or "".
export function sprintText(mv) {
  var bits = [], pairs = (mv.pairs || []).map(function (p) { return p.text; });
  if (pairs.length) {
    var shown = pairs.slice(0, 3).join("; ");
    if (pairs.length > 3) shown += "; and " + (pairs.length - 3) + " more";
    bits.push(shown);
  }
  if (mv.next_sprint && mv.next_sprint !== mv.next_sprint_before) bits.push("Next sprint: " + sprintLabel(mv.next_sprint));
  return bits.length ? bits.join(". ") + "." : "";
}

// "position 3 of 9 in Planned", from the page as painted.
function where(id) {
  var li = document.querySelector('.rm-seq .rm-item[data-id="' + id + '"]'), g = li && li.closest(".rm-group");
  if (!g) return "";
  var rows = Array.prototype.slice.call(li.parentNode.children);
  return " to position " + (rows.indexOf(li) + 1) + " of " + rows.length + " in " + g.querySelector(".rm-group-title").textContent;
}

// ------------------------------------------------------------ errors in place

function errBox(li) {
  var n = li && li.querySelector(":scope > .rm-move-err");
  if (!n && li) {
    n = el("p", "rm-move-err");
    n.setAttribute("role", "alert");
    li.append(n);
  }
  return n;
}

export function clearError(li) {
  var n = li && li.querySelector(":scope > .rm-move-err");
  if (n) n.remove();
}

function refused(err, ctx, what) {
  var li = ctx.li && ctx.li.isConnected ? ctx.li : null, text;
  if (err && err.status === 409) {
    text = "Someone else changed the roadmap while you were moving " + q(what) +
           ": this is the order now. Move it again if you still want to.";
    load();
    refresh();
  } else text = err && err.network ? err.message : cap((err && err.message) || String(err));
  var box = errBox(li);
  if (box) box.textContent = text;
  else say(text);
  announce(text);
}

// ------------------------------------------------------------ the sprints

// The board's sprints in the run order a move returns, before the page
// paints (the refetch that follows confirms it).
function runOrder(mv) {
  if (!mv || !Array.isArray(mv.sprints_after)) return;
  var at = {};
  mv.sprints_after.forEach(function (n, i) { at[n] = i; });
  state.sprints = state.sprints.slice().sort(function (a, b) {
    var x = a.name in at ? at[a.name] : 1e6, y = b.name in at ? at[b.name] : 1e6;
    return x - y;
  });
  state.sprints.forEach(function (s, i) { if (s.name in at) s.position = i + 1; });
}

function after(res) {
  runOrder(res && res.move);
}

function synced() {
  return refresh().catch(function () { /* the next poll tries again */ });
}

// ------------------------------------------------------------ moving

function path(id, tail) { return "/api/roadmap/" + enc(state.project) + "/items/" + id + "/move" + (tail || ""); }

// Move goal `id` by `body` ({to}, {by}, {top}, {before} or {after}).
// ctx: {li (its row), sel (what to focus after), how ("drag", "key",
// "menu")}. Resolves when it is done or cancelled.
export function moveGoal(id, body, ctx) {
  var it = findItem(id);
  ctx = ctx || {};
  if (!it) return Promise.resolve();
  if (!body) { announce(q(it.title) + " is already there"); return Promise.resolve(); }
  clearError(ctx.li);
  if (it.state !== "planned") return apply(it, body, ctx, null);
  var mine = pending = { id: id, n: ++seq, ctx: ctx };
  return api("POST", path(id, "/preview"), body).then(function (res) {
    if (pending !== mine) return;
    var mv = res && res.move;
    if (!mv || !mv.changed) { pending = null; announce(q(it.title) + " is already there"); return; }
    if (!(mv.warnings || []).length) { pending = null; return apply(it, body, ctx, mv); }
    confirmMove({ li: ctx.li, item: it, move: mv, tasks: titles(),
      go: function () { pending = null; return apply(it, body, ctx, mv); },
      cancel: function () {
        pending = null;
        list.want(id, ctx.sel || ".rm-grip");
        list.repaint();
        announce("Move cancelled: " + q(it.title) + " stays where it was");
      } });
  }, function (err) {
    if (pending !== mine) return;
    pending = null;
    refused(err, ctx, it.title);
  });
}

// The task titles the confirm names, by slug.
function titles() {
  var out = {};
  state.tasks.forEach(function (t) { if (!t.project || t.project === state.project) out[t.slug] = t.title; });
  return out;
}

function apply(it, body, ctx, preview) {
  list.want(it.id, ctx.sel || ".rm-grip");
  return write("POST", "/items/" + it.id + "/move", body, after).then(function (res) {
    var mv = res && res.move;
    list.want(it.id, ctx.sel || ".rm-grip");
    list.repaint();
    if (!mv || !mv.changed) { announce(q(it.title) + " is already there"); return; }
    flash(it.id);
    var msg = changeText(mv, it.title), event = mv.event;
    undoable(msg, function () { return undoMove(it, event, ctx); });
    var t = sprintText(mv);
    announce("Moved " + q(it.title) + where(it.id) + "." + (t ? " " + t : ""));
    if (it.state === "planned" || (mv.pairs || []).length) synced();
  }, function (err) { refused(err, ctx, it.title); });
}

function undoMove(it, event, ctx) {
  list.want(it.id, ctx.sel || ".rm-grip");
  return write("POST", "/moves/undo", event ? { event: event } : {}, after).then(function (res) {
    var mv = res && res.move;
    list.repaint();
    var words = (mv && mv.pairs || []).map(function (p) { return p.text; }).slice(0, 3).join("; ");
    say("Put back the order from before the move of " + q(it.title) + (words ? ". " + words : "") + ".");
    synced();
  }, function (err) {
    if (err && err.status === 409) { load(); synced(); }
    say(err && err.network ? err.message : cap((err && err.message) || String(err)));
  });
}

// The moved goal's row takes a short accent edge (css/805-roadmap-move.css).
function flash(id) {
  var li = document.querySelector('.rm-seq .rm-item[data-id="' + id + '"]');
  if (!li) return;
  li.classList.remove("is-moved");
  void li.offsetWidth;
  li.classList.add("is-moved");
  setTimeout(function () { li.classList.remove("is-moved"); }, 1600);
}

// Esc while a preview is on its way: the move doesn't happen.
document.addEventListener("keydown", function (e) {
  if (e.key !== "Escape" || !pending || e.defaultPrevented) return;
  if (document.querySelector(".rm-move-confirm:not([hidden])")) return; // the confirm handles its own
  var it = findItem(pending.id);
  pending = null;
  e.preventDefault();
  announce("Move cancelled" + (it ? ": " + q(it.title) + " stays where it was" : ""));
}, true);

// Another tab, the CLI or an undo moved goals: the sprints' run order
// changed too, and roadmap_item events don't refetch the board's lists
// (board: false), so refetch them here.
function onEvents(events) {
  var moved = events.some(function (e) {
    var d = e.data || {};
    return e.kind === "roadmap_item" && (!d.action || d.action === "move" || d.action === "planned" || d.action === "unplan");
  });
  if (moved && state.project) synced();
}

feature({ name: "roadmap-move", order: 802, onEvents: onEvents });
