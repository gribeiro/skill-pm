// PM local board: what one Needs you row says and does (needs.js keeps the
// strip: its 3 rows, "Show all", the roving Tab stop). Every row is a
// question: who asks, the question, and its choices as quick buttons.
// The row opens its question in place (Enter, a click, or a number key
// that also picks that choice) with the full form (needs-ask.js); sending
// it takes the row out of the list, and the answer shows under the list
// ("Sent to the PM: Merge it ... Not read yet", Undo) until its reader
// has read it. Also the empty and done lines. One kind is not a question:
// "setup", a squad only you can unblock in a terminal (needs-setup.js).
import { ALL, ago, el, errorText, state, ui, when } from "/core.js";
import { announce } from "/keys.js";
import { readLocal, writeLocal } from "/prefs.js";
import { askForm } from "/needs-ask.js";
import { undoAnswer } from "/needs-ask-data.js";
import { fillScheduleNeed } from "/skill-schedule-need.js";
import { fillSetup, isSetup, setupLine } from "/needs-setup.js";

export var openKey = { key: null };

var KIND_BADGE = { skill_schedule: "Saved job schedule paused", squad: "Question", request: "Your request", skill: "Saved job needs you", ask: null, setup: "In a terminal" };

// The text of the row's second line: "The PM asks: Merge this?".
export function askLine(item) {
  if (item?.kind === "skill_schedule") return item.body;
  if (isSetup(item)) return setupLine(item);
  return item.kind === "skill" ? item.question : item.asker.label + " asks: " + item.question;
}

function choiceLabels(item) {
  if (item.kind === "skill" || item.questions.length !== 1) return [];
  var q = item.questions[0];
  return q.options.filter(function (o) { return !o.open; }).map(function (o) { return o.label; })
    .concat(q.other ? ["Other"] : []);
}

// The parts of a row after its title and meta: the question line (inside
// the row button), the quick choices and the panel (after it, in the li).
export function fillRow(li, b, item, ctx) {
  if (item?.kind === "skill_schedule") { fillScheduleNeed(li, b, item); return; }
  if (isSetup(item)) { fillSetup(li, b, item); return; }
  var row = el("div", "needs-line"), line = el("span", "needs-row-ask");
  if (item) {
    if (item.kind !== "skill") line.append(el("span", "needs-asker", item.asker.label + " asks:"), " ");
    line.append(el("span", "needs-q", item.question));
    var note = ui.questionImagesNote && ui.questionImagesNote(item); // question-images.js
    if (note) line.append(" ", note);
  } else {
    line.append(el("span", "needs-asker", "Getting the question…"));
  }
  row.append(line);
  li.append(row);
  b.setAttribute("aria-expanded", "false");
  b.removeAttribute("aria-haspopup");
  if (!item) return;
  b.dataset.key = item.key;
  var panel = el("div", "needs-ask");
  panel.id = "needs-ask-" + item.key.replace(/[^a-zA-Z0-9_-]/g, "_");
  panel.hidden = true;
  b.setAttribute("aria-controls", panel.id);
  var choices = el("span", "needs-choices");
  choiceLabels(item).forEach(function (label, i) {
    var c = el("button", "needs-choice", label);
    c.type = "button";
    c.tabIndex = -1; // the row is the Tab stop; its number keys pick these
    c.setAttribute("aria-label", "Answer “" + item.question + "”: " + label);
    c.addEventListener("click", function () { openPanel(li, b, item, ctx, i + 1); });
    choices.append(c);
  });
  row.append(choices);
  li.append(panel);
  // The question's words open it too (the row button is the keyboard path).
  line.addEventListener("click", function () { if (panel.hidden) openPanel(li, b, item, ctx, 0); });
  b.addEventListener("click", function () {
    if (panel.hidden) openPanel(li, b, item, ctx, 0); else closePanel(li, b, true);
  });
  b.addEventListener("keydown", function (e) {
    if (item.kind === "skill") return;
    var n = Number(e.key);
    if (!(n >= 1 && n <= 9) || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    e.stopPropagation();
    openPanel(li, b, item, ctx, n);
  });
  if (openKey.key === item.key) openPanel(li, b, item, ctx, 0, true);
}

function openPanel(li, b, item, ctx, pick, quiet) {
  var panel = li.querySelector(".needs-ask");
  // One open at a time.
  document.querySelectorAll("#needs-list .needs-ask:not([hidden])").forEach(function (p) {
    if (p !== panel) closePanel(p.parentNode, p.parentNode.querySelector(".needs-row"), false);
  });
  if (!panel.firstChild) {
    panel.append(askForm(item, {
      openTask: function (it, from) { ctx.openItem(it, from); },
      sent: function (res, it) { sent(res, it, ctx); },
      close: function () { closePanel(li, b, true); }
    }));
  }
  panel.hidden = false;
  li.classList.add("is-open");
  b.setAttribute("aria-expanded", "true");
  openKey.key = item.key;
  var form = panel.firstChild;
  if (quiet) return;
  if (pick) { if (!form.pick(pick)) focusFirst(form); } else focusFirst(form);
}

function focusFirst(form) {
  var inp = form.querySelector("input[name]:checked") || form.querySelector("input[name]");
  (inp || form.querySelector(".skill-answer-field, [tabindex]"))?.focus({ preventScroll: false });
}

export function closePanel(li, b, refocus) {
  var panel = li && li.querySelector(".needs-ask");
  if (!panel) return;
  panel.hidden = true;
  li.classList.remove("is-open");
  b.setAttribute("aria-expanded", "false");
  if (openKey.key === b.dataset.key) openKey.key = null;
  if (refocus) b.focus({ preventScroll: true });
}

function sent(res, item, ctx) {
  openKey.key = null;
  if (item.kind === "skill") { announce(res.said); ctx.afterSend(item); return; }
  // To a lead stopped by you: stored, not woken (the POST's `held`).
  announce("Sent: " + (res.choice || "your answer") + (res.images ? ", " + imageCount(res.images) : "") + ". " +
           (res.held || res.said || "") +
           (item.task ? " You can take it back under the list until it's read." : ""));
  ctx.afterSend(item);
}

// "1 image", "2 images": how many went with an answer.
export function imageCount(n) { return n + (n === 1 ? " image" : " images"); }

export function badgeFor(item, fallback) {
  var text = KIND_BADGE[item.kind];
  if (!text) return fallback;
  var s = el("span", "needs-badge", text);
  s.dataset.reason = "you";
  return s;
}

// ------------------------------------------------------------ receipts

var SENT_KEY = "pm-needs-sent-collapsed";
var sentCollapsed = readLocal(SENT_KEY) === true;

function receipt(r, ctx) {
  var li = el("li", "needs-sent-row");
  li.dataset.key = r.key;
  li.dataset.task = r.task.id; // needs-focus.js finds this answer's Undo by it
  var who = r.reader_label;
  var p = el("p", "needs-sent-text");
  p.append(el("span", "needs-sent-what", "Sent to " + (who === "The PM" ? "the PM" : who) + ": " + (r.words || r.choice)));
  if (r.images) p.append(" ", el("span", "needs-sent-images", "(" + imageCount(r.images) + ")"));
  p.append(" on ", el("span", "needs-sent-task", r.task.title), ". ");
  // Not read because you stopped its squad's lead: the thread's own line.
  var st = el("span", "needs-sent-state", r.read ? "Read" : r.held || "Not read yet");
  st.dataset.read = r.read ? "1" : "";
  if (r.time) st.title = "Sent " + when(r.time) + (r.time ? ", " + ago(r.time) : "");
  p.append(st);
  li.append(p);
  if (r.can_undo) {
    var u = el("button", "needs-undo", "Undo");
    u.type = "button";
    u.setAttribute("aria-label", "Take back your answer on " + r.task.title);
    u.addEventListener("click", function () {
      u.disabled = true;
      undoAnswer(r).then(function () {
        announce("Took back your answer on " + r.task.title + ". It waits on you again.");
        ctx.afterUndo(r);
      }, function (x) {
        u.disabled = false;
        announce(errorText("Couldn't take it back: ", x));
      });
    });
    li.append(u);
  }
  return li;
}

// The answers you sent, under the list; null when there are none.
export function receiptList(answered, ctx) {
  var mine = answered.filter(function (r) { return state.project === ALL || r.project === state.project; });
  if (!mine.length) return null;
  var box = el("section", "needs-sent");
  box.setAttribute("aria-label", "Answers you sent");
  var header = el("div", "needs-sent-head");
  var toggle = el("button", "needs-sent-toggle");
  toggle.type = "button";
  var ul = el("ul", "needs-sent-list");
  ul.id = "needs-sent-list";
  toggle.setAttribute("aria-controls", ul.id);
  var show = "Show " + mine.length + (mine.length === 1 ? " answer" : " answers");
  function updateVisibility() {
    ul.hidden = sentCollapsed;
    toggle.textContent = sentCollapsed ? show : "Hide answers";
    toggle.setAttribute("aria-expanded", String(!sentCollapsed));
  }
  toggle.addEventListener("click", function () {
    sentCollapsed = !sentCollapsed;
    writeLocal(SENT_KEY, sentCollapsed);
    if (sentCollapsed && ul.contains(document.activeElement)) toggle.focus({ preventScroll: true });
    updateVisibility();
  });
  updateVisibility();
  header.append(el("span", "needs-sent-label", "Answers you sent"), toggle);
  mine.forEach(function (r) { ul.append(receipt(r, ctx)); });
  box.append(header, ul);
  return box;
}

// "Nothing else needs you." when every question is answered.
export function doneLine() {
  var p = el("p", "needs-done", "Nothing else needs you. Your answers are on their way.");
  return p;
}
