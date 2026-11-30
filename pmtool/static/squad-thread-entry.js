// PM local board: where a squad's message thread (squad-thread.js) is
// reached, with its counts where you already look:
//   - in each squad's row (Squads view), in its action group after the
//     state's action: "Messages" and your unread count ("2 new"); the
//     lead's open question is the row's state ("Waiting for you", with
//     Answer: squad-state.js), so it is not repeated on this button;
//   - on a squad's board, beside its name in the crumb: the same button,
//     with "Question for you" while its lead's question waits;
//   - a lead's open question is a row of Needs you (needs-rows.js).
// The counts come from GET /api/squad-messages/<project> (every squad in
// brief), fetched when the project changes, on squad_message events, after
// your read mark is saved and when the tab is shown or focused again. A
// new message from a lead whose thread isn't open is announced politely.
// Movable on purpose: nothing here is in squads.js; the row's button is
// added after each render of the rows, and the rows are drawn again when the
// counts or the question change (the row's state reads questionFor()).
import { $, ALL, SUPERVISOR, el, feature, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { brief, loadBrief, onRead, questionFor, unreadFor } from "/squad-thread-data.js";
import { isOpen, onThreadChange, openThread } from "/squad-thread.js";

var loadedFor = null, loading = null, again = false, cardFocus = null, crumbBtn = null;

function load() {
  var p = state.project;
  if (!p || p === ALL) return;
  if (loading) { again = true; return; }
  loading = loadBrief(p).then(function () {
    loadedFor = p;
    repaint();
  }, function () { loadedFor = p; /* no thread API (or a network blip): no counts */ }).then(function () {
    loading = null;
    if (again) { again = false; load(); }
  });
}

function realSquad(name) { return !!name && name !== ALL && name !== SUPERVISOR; }

// "Messages", "2 new" (and "Question for you" in the crumb); named for
// screen readers.
function fill(btn, name) {
  var n = unreadFor(name), q = btn.classList.contains("sq-crumb-btn") && !!questionFor(name);
  var s = [n, q].join("/");
  if (btn.dataset.sig !== s) {
    btn.dataset.sig = s;
    var parts = [el("span", "sq-btn-word", "Messages")];
    if (n) {
      var c = el("span", "count", n + " new");
      c.dataset.tone = "accent";
      parts.push(c);
    }
    if (q) {
      var b = el("span", "badge", "Question for you");
      b.dataset.tone = "you";
      parts.push(b);
    }
    btn.replaceChildren.apply(btn, parts);
  }
  var label = "Messages with squad " + name + (n ? ", " + n + " new" : "") + (q ? ", its lead asks you a question" : "");
  if (btn.getAttribute("aria-label") !== label) btn.setAttribute("aria-label", label);
  btn.dataset.unread = String(n);
}

function button(name, cls) {
  var b = el("button", "sq-btn " + cls);
  b.type = "button";
  b.dataset.squad = name;
  b.setAttribute("aria-haspopup", "dialog");
  b.addEventListener("click", function () { openThread(b.dataset.squad, { from: b, question: !!questionFor(b.dataset.squad) }); });
  b.addEventListener("focus", function () { cardFocus = cls === "sq-card-btn" ? b.dataset.squad : null; });
  b.addEventListener("focusout", function (e) { if (e.relatedTarget) cardFocus = null; });
  fill(b, name);
  return b;
}

// ------------------------------------------------------------ squad cards

function paintCards() {
  if (state.view !== "squads") return;
  var refocus = null;
  document.querySelectorAll("#squads-grid .squad-card[data-squad]:not(.supervisor)").forEach(function (card) {
    var name = card.dataset.squad, b = card.querySelector(".sq-card-btn");
    if (!b) {
      b = button(name, "sq-card-btn");
      // After the state's action, before Stop and Archive.
      var acts = card.querySelector(".sq-acts") || card, act = acts.querySelector(":scope > .sq-act");
      if (act) act.after(b); else acts.prepend(b);
    }
    fill(b, name);
    if (cardFocus === name) refocus = b;
  });
  if (refocus && (document.activeElement === document.body || !document.activeElement)) refocus.focus({ preventScroll: true });
}

// ------------------------------------------------------------ the crumb

function paintCrumb() {
  var crumb = $("crumb"), show = state.view === "board" && realSquad(state.squad) && !state.squadMissing;
  if (!crumbBtn && show) {
    crumbBtn = button(state.squad, "sq-crumb-btn");
    crumb.append(crumbBtn);
  }
  if (!crumbBtn) return;
  crumbBtn.hidden = !show;
  if (!show) return;
  crumbBtn.dataset.squad = state.squad;
  fill(crumbBtn, state.squad);
}

// ------------------------------------------------------------ lead questions
// A lead's open question is one row of Needs you (needs.js, docs/needs-you.md),
// answered there in place like every other question; no separate strip.

// ------------------------------------------------------------ hooks

function paint() {
  paintCards();
  paintCrumb();
}

// The counts or a question changed: on the Squads page the rows' states
// too (a full render, which paints the buttons again), else the buttons.
function repaint() {
  if (state.view === "squads" && ui.render) ui.render(); else paint();
}

function render() {
  if (!state.ready) return;
  if (state.project === ALL) { brief.project = null; brief.by = {}; brief.questions = []; loadedFor = null; paint(); return; }
  if (loadedFor !== state.project && !loading) load();
  paint();
}

function onEvents(events) {
  var msgs = events.filter(function (e) { return e.kind === "squad_message"; });
  if (!msgs.length) return;
  load();
  msgs.forEach(function (e) {
    var d = e.data || {};
    if (d.author !== "lead" || isOpen(d.squad)) return;
    announce(d.kind === "question" ? "The lead of squad " + d.squad + " asks you a question"
                                   : "The lead of squad " + d.squad + " replied");
  });
}

onThreadChange(function () { repaint(); });
// Your read mark saved (this tab): the counts again, now that the server
// has it. Read marks log no event, so another tab's mark is caught when
// this tab is shown or focused again.
onRead(function (project) { if (project === state.project) load(); });
function back() { if (!document.hidden && state.ready && loadedFor === state.project) load(); }
document.addEventListener("visibilitychange", back);
window.addEventListener("focus", back);

feature({ name: "squad-thread-entry", order: 831, onEvents: onEvents, render: render });
