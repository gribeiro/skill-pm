// PM local board: where a squad's message thread (squad-thread.js) is
// reached, with its counts where you already look:
//   - on each squad's card (Squads view): "Messages", your unread count
//     ("2 new") and "Question for you" while its lead's question waits;
//   - on a squad's board, beside its name in the crumb: the same button;
//   - above the lanes, under Needs you: each lead's open question ("Squad
//     leads ask you"), on the board of all squads and on the squad's own.
// The counts come from GET /api/squad-messages/<project> (every squad in
// brief), fetched when the project changes and on squad_message events. A
// new message from a lead whose thread isn't open is announced politely.
// Movable on purpose: nothing here is in squads.js (the Squads page will
// be redesigned); the card button is added after each render of the card.
import { $, ALL, SUPERVISOR, ago, el, feature, state, when } from "/core.js";
import { announce } from "/keys.js";
import { brief, loadBrief, questionFor, unreadFor } from "/squad-thread-data.js";
import { isOpen, onThreadChange, openThread } from "/squad-thread.js";

var loadedFor = null, loading = null, again = false, cardFocus = null, asks = null, crumbBtn = null;

function load() {
  var p = state.project;
  if (!p || p === ALL) return;
  if (loading) { again = true; return; }
  loading = loadBrief(p).then(function () {
    loadedFor = p;
    paint();
  }, function () { loadedFor = p; /* no thread API (or a network blip): no counts */ }).then(function () {
    loading = null;
    if (again) { again = false; load(); }
  });
}

function realSquad(name) { return !!name && name !== ALL && name !== SUPERVISOR; }

// "Messages", "2 new", "Question for you"; named for screen readers.
function fill(btn, name) {
  var n = unreadFor(name), q = !!questionFor(name);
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
      var at = card.querySelector(".open-board");
      if (at) card.insertBefore(b, at); else card.append(b);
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

function buildAsks() {
  asks = el("section", "sq-asks");
  asks.id = "sq-asks";
  asks.setAttribute("aria-labelledby", "sq-asks-title");
  asks.hidden = true;
  var strip = $("needs-strip");
  strip.parentNode.insertBefore(asks, strip.nextSibling);
}

function askRow(item) {
  var q = item.question, qs = q.questions || [], li = el("li");
  var b = el("button", "sq-ask-row");
  b.type = "button";
  b.dataset.squad = item.squad;
  b.setAttribute("aria-haspopup", "dialog");
  var text = qs.length ? qs[0].question + (qs.length > 1 ? " (and " + (qs.length - 1) + " more)" : "") : "A question";
  var tag = el("span", "sq-ask-squad", "Squad " + item.squad);
  var time = el("time", "sq-ask-age", ago(q.created));
  time.dateTime = q.created;
  time.dataset.ts = q.created;
  time.title = "Asked " + when(q.created);
  b.append(tag, el("span", "sq-ask-text", text), time, el("span", "sq-ask-go", "Answer"));
  b.setAttribute("aria-label", "The lead of squad " + item.squad + " asks you: " + text + ". Answer");
  b.addEventListener("click", function () { openThread(item.squad, { from: b, question: true }); });
  li.append(b);
  return li;
}

function paintAsks() {
  if (!asks) buildAsks();
  var on = state.view === "board" && state.project !== ALL && brief.project === state.project && !state.squadMissing;
  var items = on ? brief.questions.filter(function (i) { return state.squad === ALL || i.squad === state.squad; }) : [];
  var s = JSON.stringify(items.map(function (i) { return [i.squad, i.question.message]; }));
  if (asks.dataset.sig === s) { asks.hidden = !items.length; return; }
  asks.dataset.sig = s;
  asks.hidden = !items.length;
  var had = asks.contains(document.activeElement) ? document.activeElement.dataset.squad : null;
  var h = el("h2", "sq-asks-title", items.length === 1 ? "A squad lead asks you" : "Squad leads ask you");
  h.id = "sq-asks-title";
  var ol = el("ol", "sq-asks-list");
  items.forEach(function (i) { ol.append(askRow(i)); });
  asks.replaceChildren(h, ol);
  if (had) {
    var back = asks.querySelector('.sq-ask-row[data-squad="' + had + '"]') || asks.querySelector(".sq-ask-row");
    if (back) back.focus({ preventScroll: true });
  }
}

// ------------------------------------------------------------ hooks

function paint() {
  paintCards();
  paintCrumb();
  paintAsks();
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

onThreadChange(function () { paint(); });

feature({ name: "squad-thread-entry", order: 831, onEvents: onEvents, render: render });
