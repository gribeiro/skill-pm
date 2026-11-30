// PM local board: archiving squads on the Squads page (README_AGENTS.md
// "Archiving a squad"; the data and words are squad-archive-data.js, the
// confirm squad-archive-confirm.js).
//   - each squad's row ends its action group with a quiet Archive button;
//     Archive opens the confirm in place under the row. After archiving,
//     the toast says so with Undo (which restores the squad);
//   - the page head says how many squads are archived, with a "Show
//     archived" checkbox (remembered by this browser). With it on, the
//     archived squads list after the live ones under "Archived", as rows
//     like the live ones (squads.js): the state "Archived", "Archived
//     <when>", what that means, and Restore then Messages (the thread stays
//     readable); the name opens its board. A restore that another squad's
//     scope blocks says which squad owns which glob and what to do, in the row;
//   - when every squad is archived the page says so, not "No squads".
// squads.js updates its rows in place; the nodes added here are kept and
// put back after each render (render order 832, after the Messages button
// of squad-thread-entry.js), and focus inside them comes back.
import { $, ALL, ago, el, feature, hasSquads, refresh, routeUrl, state, ui, when } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";
import { undoable } from "/undo.js";
import { confirmPanel } from "/squad-archive-confirm.js";
import { archivedNames, archivedRows, loadRows, onRows, restoreSquad, setShowArchived, showArchived } from "/squad-archive-data.js";
import { openThread } from "/squad-thread.js";

var feet = {}, cards = {}, notes = {}, lastFocus = null, head = null, allBox = null, section = null;

function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

function routeLink(text, url, cls) {
  var a = el("a", cls, text);
  a.href = url;
  a.dataset.route = "";
  return a;
}

function stamp(iso) {
  var s = el("span", "sq-arch-when");
  var t = el("time", null, ago(iso));
  t.dateTime = iso || "";
  t.dataset.ts = iso || "";
  t.title = when(iso);
  s.append("Archived ", t);
  return s;
}

// ------------------------------------------------------------ live cards

function noteNode(name) {
  var box = el("p", "sq-arch-note");
  box.hidden = true;
  var text = el("span", "sq-arch-note-text"), x = el("button", "quiet sq-arch-dismiss", "Dismiss");
  x.type = "button";
  x.addEventListener("click", function () {
    delete notes[name];
    box.hidden = true;
    var b = feet[name] && feet[name].btn;
    if (b) b.focus();
  });
  box.append(text, x);
  return box;
}

// Squad `name`'s Archive button and, in f.node, its note and confirm: one
// per squad, placed in its row here and in its page's head by
// squad-page-head.js.
export function archiveFoot(name) { return foot(name); }

function foot(name) {
  if (feet[name]) return feet[name];
  var f = { node: el("div", "sq-arch-foot"), btn: el("button", "quiet sq-arch-btn", "Archive") };
  f.btn.type = "button";
  f.btn.dataset.squad = name;
  f.btn.setAttribute("aria-label", "Archive squad " + name);
  f.btn.setAttribute("aria-expanded", "false");
  f.note = noteNode(name);
  f.confirm = confirmPanel({
    name: name, from: f.btn,
    closed: function () { f.btn.setAttribute("aria-expanded", "false"); },
    done: function (res, items) { archived(name, res, items); }
  });
  f.btn.setAttribute("aria-controls", f.confirm.node.id = "sq-arch-panel-" + name.replace(/[^\w-]/g, "_"));
  f.btn.addEventListener("click", function () {
    f.btn.setAttribute("aria-expanded", "true");
    f.confirm.open();
  });
  f.node.append(f.note, f.confirm.node);
  feet[name] = f;
  return f;
}

function archived(name, res, items) {
  delete feet[name];
  if (!res) { refresh(); return; }
  var all = document.querySelectorAll("#squads-grid .squad-card[data-squad]:not(.supervisor)");
  var next = null;
  for (var i = 0; i < all.length; i++) {
    if (all[i].dataset.squad === name) { next = all[i + 1] || all[i - 1] || null; break; }
  }
  var nextName = next && next.dataset.squad;
  var msg = "Archived squad " + name + (res.stopped ? " and stopped its lead" : "") +
            ". Its tasks, runs and thread stay readable.";
  undoable(msg, function () {
    return restoreSquad(name, true).then(function (r) {
      if (r.ok && res.stopped) announce("Its lead stays stopped: pm squad resume " + name + " starts it again.");
    });
  });
  refresh().then(function () { landFocus(nextName); }, function () { landFocus(nextName); });
}

// After a card left: the next card's Archive button, else the toggle.
function landFocus(name) {
  if (document.activeElement && document.activeElement !== document.body) return;
  // Archived from its own page: the page stays (now with the archived
  // banner); focus goes to its Messages button.
  if (state.view !== "squads") {
    var m = document.querySelector("#crumb .sq-crumb-btn");
    if (m && !m.hidden) m.focus();
    return;
  }
  var f = name && feet[name];
  if (f && f.btn.isConnected) f.btn.focus();
  else if (head && !head.hidden) head.querySelector("input").focus();
  else $("squads-title").focus();
}

function paintLive() {
  var seen = {};
  document.querySelectorAll("#squads-grid .squad-card[data-squad]:not(.supervisor)").forEach(function (card) {
    var name = card.dataset.squad, f = foot(name);
    var acts = card.querySelector(":scope > .sq-acts") || card, under = card.querySelector(":scope > .sq-conf") || card;
    seen[name] = true;
    // Archive last in the action group; its note and confirm under the row.
    if (f.btn.parentNode !== acts || acts.lastElementChild !== f.btn) acts.append(f.btn);
    if (f.node.parentNode !== under) under.append(f.node);
    f.note.hidden = !notes[name];
    f.note.firstChild.textContent = notes[name] || "";
  });
  Object.keys(feet).forEach(function (n) { if (!seen[n] && !feet[n].confirm.isOpen()) delete feet[n]; });
}

// ------------------------------------------------------------ archived cards

function archivedCard(r) {
  var name = r.name, sig = JSON.stringify([r.archived_at, r.goal, r.done, r.total]);
  var c = cards[name];
  if (c && c.sig === sig) return c.node;
  if (c) { c.sig = sig; fillCard(c, r); return c.node; }
  // A row like the live ones (squads.js, css/876-squads-list.css).
  c = cards[name] = { sig: sig, node: el("article", "squad-card sq-row sq-archived sq-arch-card") };
  c.node.dataset.archivedSquad = name;
  c.node.dataset.state = "archived";
  var id = name.replace(/[^\w-]/g, "_"), h = el("h3", "sq-name"), a = routeLink(name, routeUrl("board", name));
  a.id = "sq-arch-name-" + id;
  h.append(a);
  c.node.setAttribute("aria-labelledby", a.id);
  var st = el("div", "sq-state"), word = el("span", "badge sq-word", "Archived");
  word.dataset.tone = "neutral";
  c.when = el("span", "sq-since sq-arch-status");
  st.append(word, c.when);
  c.goal = el("p", "sq-goal");
  var said = el("p", "sq-say", "Its tasks, runs and thread stay readable. Its lead isn't started or woken until you restore it.");
  said.id = "sq-arch-said-" + id;
  c.node.setAttribute("aria-describedby", said.id);
  c.done = el("p", "sq-meta meta-line sq-arch-done");
  var row = el("div", "sq-acts");
  var msgs = el("button", "sq-btn sq-arch-msgs", "Messages");
  msgs.type = "button";
  msgs.setAttribute("aria-label", "Messages with squad " + name + " (archived: read only)");
  msgs.setAttribute("aria-haspopup", "dialog");
  msgs.addEventListener("click", function () { openThread(name, { from: msgs }); });
  c.restore = el("button", "sq-act sq-arch-restore", "Restore");
  c.restore.type = "button";
  c.restore.setAttribute("aria-label", "Restore squad " + name);
  c.problem = el("p", "sq-arch-problem");
  c.problem.id = "sq-arch-problem-" + id;
  c.problem.hidden = true;
  c.restore.setAttribute("aria-describedby", c.problem.id);
  c.restore.addEventListener("click", function () { restoreCard(name, c); });
  row.append(c.restore, msgs);
  var under = el("div", "sq-conf");
  under.append(c.problem);
  c.node.append(h, st, c.goal, said, c.done, row, under);
  fillCard(c, r);
  return c.node;
}

function fillCard(c, r) {
  c.when.replaceChildren(stamp(r.archived_at));
  c.goal.textContent = r.goal || "No goal set";
  c.goal.classList.toggle("muted", !r.goal);
  c.done.textContent = (r.done || 0) + " of " + (r.total || 0) + " tasks done";
}

function restoreCard(name, c) {
  if (c.restore.disabled) return;
  c.restore.disabled = true;
  c.restore.textContent = "Restoring…";
  c.problem.hidden = true;
  restoreSquad(name, false).then(function (r) {
    c.restore.disabled = false;
    c.restore.textContent = "Restore";
    if (!r.ok) {
      c.problem.textContent = r.text;
      c.problem.hidden = false;
      if (c.restore.isConnected) c.restore.focus();
      return;
    }
    delete cards[name];
    if (r.note) notes[name] = r.note;
    ui.render();
    var f = feet[name] || null;
    var link = document.querySelector('#squads-grid .squad-card[data-squad="' + CSS.escape(name) + '"] .sq-name a');
    if (f && f.note && !f.note.hidden) f.btn.focus();
    else if (link) link.focus();
  });
}

function paintArchived(names) {
  var grid = $("squads-grid"), on = showArchived() && names.length > 0;
  if (!on) return;
  loadRows();
  var rows = archivedRows();
  grid.hidden = false;
  if (!section) {
    section = el("h3", "sq-arch-head", "Archived");
    section.id = "sq-arch-head";
  }
  grid.append(section);
  if (!rows.length) return;
  rows.forEach(function (r) { grid.append(archivedCard(r)); });
}

// ------------------------------------------------------------ the page head

function headLine() {
  if (head) return head;
  head = el("div", "page-head-acts sq-arch-line");
  var count = el("span", "sq-arch-count"), lab = el("label", "sq-arch-toggle"), box = el("input");
  count.id = "sq-arch-count";
  box.type = "checkbox";
  box.id = "sq-arch-toggle";
  box.setAttribute("aria-describedby", "sq-arch-count");
  box.addEventListener("change", function () {
    setShowArchived(box.checked);
    ui.render();
    var n = archivedNames().length;
    announce(box.checked ? "Showing " + plural(n, "archived squad", "archived squads") + " after the others"
                         : "Archived squads hidden");
  });
  lab.append(box, " Show archived");
  head.append(count, lab);
  document.querySelector("#squads-view .page-head").append(head);
  return head;
}

function allArchived(n) {
  if (!allBox) {
    allBox = el("div", "empty sq-arch-all");
    allBox.id = "sq-arch-all";
    allBox.append(el("h2"), el("p"));
    $("squads-grid").before(allBox);
  }
  var t = n === 1 ? "The one squad in this project is archived" : "All " + n + " squads in this project are archived";
  var p = "Their tasks, runs and message threads stay readable. " +
    (showArchived() ? "They are listed below, with Restore." : "Turn on Show archived to list them, with Restore.");
  if (allBox.firstChild.textContent !== t) allBox.firstChild.textContent = t;
  if (allBox.lastChild.textContent !== p) allBox.lastChild.textContent = p;
  return allBox;
}

// ------------------------------------------------------------ render

function render() {
  var on = state.view === "squads" && state.project !== ALL && state.squadsFor === state.project;
  var names = on ? archivedNames() : [];
  var h = headLine();
  h.hidden = !names.length;
  if (allBox) allBox.hidden = true;
  if (!on) return;
  var n = names.length, box = h.querySelector("input");
  var text = plural(n, "archived squad", "archived squads") + (showArchived() ? "" : " not shown");
  if (h.firstChild.textContent !== text) h.firstChild.textContent = text;
  box.checked = showArchived();
  paintLive();
  if (n && !hasSquads()) {
    $("squads-empty").hidden = true;
    allArchived(n).hidden = false;
  }
  paintArchived(names);
  if (lastFocus && lastFocus.isConnected && (!document.activeElement || document.activeElement === document.body)) {
    lastFocus.focus({ preventScroll: true });
  }
}

function bind() {
  var view = $("squads-view");
  view.addEventListener("focusin", function (e) {
    lastFocus = e.target.closest(".sq-arch-foot, .sq-arch-card, .sq-arch-line") ? e.target : null;
  });
  view.addEventListener("focusout", function (e) { if (e.relatedTarget) lastFocus = null; });
  onRows(function () { if (state.view === "squads" && showArchived()) ui.render(); });
}

function onEvents(events) {
  if (events.some(function (e) { return e.kind === "squad_archive" || e.kind === "squad_restore"; })) loadRows(true);
}

registerCommand(function () {
  var n = archivedNames().length;
  if (state.view !== "squads" || !n) return [];
  return [{ id: "squads:archived", title: showArchived() ? "Hide archived squads" : "Show archived squads",
            group: "Squads", keywords: "archive restore toggle",
            run: function () { var b = $("sq-arch-toggle"); b.checked = !b.checked; b.dispatchEvent(new Event("change")); } }];
});

feature({ name: "squad-archive", order: 832, bind: bind, render: render, onEvents: onEvents });
