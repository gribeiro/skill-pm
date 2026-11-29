// PM local board: asking the analyst about an insight (the Insights page,
// docs/design/insights-2.md, section 7 "Asking"; the store and the route:
// docs/insights-store.md, section 14). "Ask about this" opens a short thread
// under the insight: each question you asked, the analyst's answer with its
// cited figures (each one opens its receipt, as the insight's do: the
// insight's own in its evidence, a new one in the answer's), and a field to
// ask the next one (POST /api/insights/<project>/<insight>/ask {text}).
//   askButton(ins, art, ctx)  the foot's "Ask about this"
//   talk(ins, art, ctx)       the thread box, or null when it has nothing
//                             to show and wasn't opened
// An answer is checked by pm before it shows; one the check refused twice
// is not shown, and the thread says the analyst could not support it. A
// question that is being answered keeps the page reading the insights
// every few seconds, so the answer (or why there is none) shows by itself.
// What a poll must not lose: the open thread, the question being typed,
// an answer's evidence that is open and the figure followed in it.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { say } from "/undo.js";
import { dayTime, receiptList, showReceipt } from "/insights-receipts.js";
import { drafts as whyDrafts, pushBack } from "/insights-react.js";

var POLL_MS = 4000;
var CITE = /\{\{([^{}|]+)\|([^{}|]+)\}\}/g;
var HINT = "Answers cite the same evidence. Up to 5 questions per insight; then file a task or ask the PM.";
var BUSY = "The analyst is answering your last question; ask the next one when its answer shows.";
var REFUSED = "The analyst could not support its answer with the project's records: pm's check refused it twice, so it is not shown.";

// insight id -> {open, text}: the thread opened and the question typed.
export var asks = new Map();
var openAns = new Set(), hitAns = { q: null, rcpt: null }, seen = new Map();
var waiting = new Map(), timer = null;

function button(text, cls, onClick) {
  var b = el("button", cls, text);
  b.type = "button";
  if (onClick) b.addEventListener("click", onClick);
  return b;
}

function draft(id) {
  var d = asks.get(id);
  if (!d) { d = { open: false, text: "" }; asks.set(id, d); }
  return d;
}

// While a question is being answered, read the insights again now and then:
// the read settles a session that died, and shows the answer once checked.
function watch(ins, art, reload) {
  var busy = (ins.thread || []).some(function (q) { return q.state === "running"; });
  if (busy) waiting.set(ins.id, { art: art, reload: reload }); else waiting.delete(ins.id);
  if (waiting.size && !timer) {
    timer = setInterval(function () {
      var any = null;
      waiting.forEach(function (w, id) { if (!w.art.isConnected) waiting.delete(id); else any = w; });
      if (!any) { clearInterval(timer); timer = null; return; }
      if (state.view === "insights") any.reload();
    }, POLL_MS);
  }
}

// What changed since the thread was last drawn, for a screen reader.
function tell(ins) {
  (ins.thread || []).forEach(function (q) {
    var was = seen.get(q.id);
    seen.set(q.id, q.state);
    if (was !== "running" || q.state === "running") return;
    if (q.state === "answered") announce("The analyst answered your question about “" + ins.headline + "”");
    else announce(q.failure && q.failure.kind === "refused" ? REFUSED : "The analyst stopped before it answered");
  });
}

export function askButton(ins, art, ctx) {
  var b = button("Ask about this", "ins-ask-open", function () {
    draft(ins.id).open = true;
    var box = art.querySelector(".ins-talk");
    if (!box) {
      box = talk(ins, art, ctx);
      var ev = art.querySelector(":scope > .ins-ev");
      if (ev) ev.before(box); else art.append(box);
    }
    var f = box.querySelector(".ins-ask-input") || box.querySelector(".ins-ask-cap");
    if (f) f.focus();
  });
  b.setAttribute("aria-controls", "talk-" + ins.id);
  b.setAttribute("aria-describedby", "ins-h-" + ins.id + (ctx.react ? "" : " ins-off"));
  b.disabled = !ctx.react;
  return b;
}

// ------------------------------------------------------------ an answer

// The answer's prose: a cited figure opens its receipt, the insight's own
// (showReceipt) or one the answer brought (in the answer's evidence).
function answerProse(p, text, ins, q, art, msg) {
  var mine = {}, theirs = {}, last = 0, m;
  ((q.answer && q.answer.receipts) || []).forEach(function (r) { mine[r.id] = true; });
  (ins.receipts || []).forEach(function (r) { theirs[r.id] = true; });
  text = String(text || "");
  CITE.lastIndex = 0;
  while ((m = CITE.exec(text))) {
    p.append(text.slice(last, m.index));
    var rid = m[2].trim();
    if (mine[rid] || theirs[rid]) {
      var a = el("a", "ins-cite", m[1]);
      a.dataset.rcpt = rid;
      a.dataset.q = q.id;
      a.href = "#rcpt-" + (mine[rid] ? "q" + q.id : ins.id) + "-" + rid.replace(/[^A-Za-z0-9_-]/g, "_");
      a.addEventListener("click", (function (rid2, own) {
        return function (e) {
          e.preventDefault();
          if (own) showOwn(msg, q, rid2, this);
          else showReceipt(art, rid2, this);
        };
      })(rid, !!mine[rid]));
      p.append(a);
    } else p.append(m[1]);
    last = CITE.lastIndex;
  }
  p.append(text.slice(last));
  return p;
}

function openOwn(msg, q, open) {
  var box = msg.querySelector(".ins-msg-ev"), b = msg.querySelector(".ins-msg-ev-toggle");
  if (!box) return;
  box.hidden = !open;
  if (b) b.setAttribute("aria-expanded", String(open));
  if (open) openAns.add(q.id); else openAns.delete(q.id);
}

function showOwn(msg, q, rid, cite) {
  var target = msg.querySelector('.rcpt[data-rcpt="' + rid.replace(/"/g, "") + '"]');
  if (!target) return;
  openOwn(msg, q, true);
  var page = msg.closest(".ins-page") || document;
  page.querySelectorAll(".rcpt[data-hit]").forEach(function (r) { r.removeAttribute("data-hit"); });
  page.querySelectorAll("a.ins-cite[aria-current]").forEach(function (c) { c.removeAttribute("aria-current"); });
  target.dataset.hit = "true";
  if (cite) cite.setAttribute("aria-current", "true");
  hitAns.q = q.id;
  hitAns.rcpt = rid;
  target.focus({ preventScroll: true });
  var still = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
}

function who(name, at, tail) {
  var p = el("p", "ins-msg-who");
  p.append(el("strong", null, name), ", " + dayTime(at) + (tail || ""));
  return p;
}

function reply(ins, q, art, ctx) {
  var li = el("li", "ins-msg");
  li.dataset.who = "analyst";
  li.dataset.state = q.state;
  if (q.state === "running") {
    var w = el("p", "ins-msg-who");
    w.append(el("span", "ins-pulse"), el("strong", null, "Analyst"));
    li.append(w, el("p", "ins-msg-text ins-msg-wait", "Answering, from the same evidence. The answer shows here once pm has checked its figures."));
    return li;
  }
  if (q.state === "answered") {
    li.append(who("Analyst", q.answer.at, ", from the same evidence"));
    li.append(answerProse(el("p", "ins-msg-text"), q.answer.text, ins, q, art, li));
    var own = q.answer.receipts || [];
    if (own.length) {
      var t = button("Its new evidence (" + own.length + ")", "quiet ins-msg-ev-toggle", function () {
        openOwn(li, q, t.getAttribute("aria-expanded") !== "true");
      });
      t.setAttribute("aria-expanded", "false");
      t.setAttribute("aria-controls", "ans-ev-" + q.id);
      var box = el("div", "ins-msg-ev");
      box.id = "ans-ev-" + q.id;
      box.hidden = true;
      box.append(receiptList({ id: "q" + q.id, receipts: own }),
        el("p", "ins-msg-ev-foot", "Records the analyst added for this answer; pm checked each figure in it, as for the insight."));
      li.append(t, box);
      if (openAns.has(q.id)) openOwn(li, q, true);
      if (hitAns.q === q.id) {
        var r = li.querySelector('.rcpt[data-rcpt="' + hitAns.rcpt + '"]');
        if (r) r.dataset.hit = "true";
      }
    }
    return li;
  }
  var f = q.failure || {}, line = el("p", "ins-msg-text ins-msg-fail");
  line.textContent = f.kind === "refused" ? REFUSED
    : "The analyst stopped before it answered: " + String(f.reason || "no reason was given").replace(/\.$/, "") + ".";
  li.append(who("Analyst", q.asked, ""), line);
  if (f.kind === "refused" && (f.problems || []).length) {
    var d = el("details", "ins-msg-why"), s = el("summary", null, "What the check found");
    var ul = el("ul");
    f.problems.forEach(function (p) { ul.append(el("li", null, p)); });
    d.append(s, ul);
    li.append(d);
  }
  // Ask again: the same question once more, under the last one only.
  var thread = ins.thread || [];
  if (thread[thread.length - 1] === q) {
    var again = button("Ask again", "ins-ask-again", function () { send(ins, q.text, again, ctx); });
    again.disabled = !ctx.react || !(ins.ask && ins.ask.left > 0) || !!(ins.ask && ins.ask.running);
    li.append(again);
  }
  return li;
}

// ------------------------------------------------------------ the thread

function send(ins, text, from, ctx, input, err) {
  from.disabled = true;
  api("POST", "/api/insights/" + enc(state.project) + "/" + ins.id + "/ask", { text: text }).then(function () {
    var d = draft(ins.id);
    d.open = true;
    if (input && input.value === text) { d.text = ""; input.value = ""; }
    say("The analyst is answering your question");
    ctx.reload();
  }, function (e) {
    from.disabled = false;
    var msg = errorText("Couldn't ask: ", e);
    if (err) { err.textContent = msg; err.hidden = false; if (input) input.focus(); } else say(msg);
  });
}

function form(ins, art, ctx) {
  var ask = ins.ask || { max: 5, used: 0, left: 5, running: null };
  if (ask.left <= 0) {
    var cap = el("p", "ins-ask-cap", "You have asked the " + ask.max + " questions an insight allows. To dig further, file a task from it or ask the PM.");
    cap.tabIndex = -1;
    return [cap];
  }
  var d = draft(ins.id), id = "ask-" + ins.id;
  var f = el("form", "ins-ask"), input = el("input", "ins-ask-input");
  f.noValidate = true;
  input.type = "text";
  input.id = id;
  input.maxLength = 1000;
  input.value = d.text;
  input.placeholder = "Ask the analyst about this insight";
  input.setAttribute("aria-label", "Ask the analyst about this insight");
  input.autocomplete = "off";
  var go = el("button", "ins-ask-send", "Ask");
  go.type = "submit";
  go.disabled = !ctx.react || !!ask.running;
  var err = el("p", "field-error"), hint = el("p", "hint");
  err.id = id + "-err";
  err.hidden = true;
  hint.id = id + "-hint";
  hint.textContent = (ask.running ? BUSY + " " : "") + HINT + " " + (ask.left === 1 ? "1 question left." : ask.left + " questions left.");
  input.setAttribute("aria-describedby", hint.id + " " + err.id);
  input.addEventListener("input", function () { d.text = input.value; err.hidden = true; input.removeAttribute("aria-invalid"); });
  f.append(input, go);
  f.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !input.value) { e.preventDefault(); e.stopPropagation(); close(ins, art); }
  });
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text) {
      err.textContent = "Write your question first.";
      err.hidden = false;
      input.setAttribute("aria-invalid", "true");
      input.focus();
      return;
    }
    if (go.disabled) return;
    send(ins, text, go, ctx, input, err);
  });
  return [f, err, hint];
}

function close(ins, art) {
  var d = draft(ins.id);
  if ((ins.thread || []).length || (ins.earlier || []).length) return;
  d.open = false;
  var box = art.querySelector(".ins-talk");
  if (box) box.remove();
  var b = art.querySelector(".ins-ask-open");
  if (b) b.focus();
}

function earlier(ins) {
  var e = ins.earlier || [];
  if (!e.length) return null;
  var d = el("details", "ins-earlier"), ul = el("ul");
  d.append(el("summary", null, "Asked about this conclusion before (" + e.length + ")"));
  e.forEach(function (x) {
    var li = el("li");
    li.append(who("You", x.asked, ""), el("p", "ins-msg-text", x.text));
    li.append(el("p", "ins-msg-text ins-earlier-a", x.answer ? "Analyst: " + x.answer : "No answer was shown."));
    ul.append(li);
  });
  d.append(ul, el("p", "hint", "Asked under an earlier run's version of this insight; their figures were checked against that run's records."));
  return d;
}

export function talk(ins, art, ctx) {
  var thread = ins.thread || [], d = asks.get(ins.id);
  tell(ins);
  watch(ins, art, ctx.reload);
  if (!thread.length && !(ins.earlier || []).length && !(d && d.open)) return null;
  var box = el("section", "ins-talk"), hid = "talk-h-" + ins.id;
  box.id = "talk-" + ins.id;
  box.setAttribute("aria-labelledby", hid);
  var h = el("h4", "sr-only", "Questions about this insight");
  h.id = hid;
  box.append(h);
  var e = earlier(ins);
  if (e) box.append(e);
  if (thread.length) {
    var ol = el("ol");
    thread.forEach(function (q) {
      var mine = el("li", "ins-msg");
      mine.dataset.who = "you";
      mine.append(who("You", q.asked, ""), el("p", "ins-msg-text", q.text));
      ol.append(mine, reply(ins, q, art, ctx));
    });
    box.append(ol);
    var last = thread[thread.length - 1];
    if (last.state !== "running") {
      // Your question may show the insight is wrong: one click to say so,
      // starting from your own words (the analyst reads it on every run).
      var w = button("Mark it wrong, from my question", "quiet ins-ask-wrong", function () {
        whyDrafts.set(ins.id, { kind: "wrong", text: last.text });
        pushBack(art, ins, "wrong", ctx.reload);
      });
      w.disabled = !ctx.react;
      box.append(w);
    }
  }
  form(ins, art, ctx).forEach(function (n) { box.append(n); });
  return box;
}

feature({ name: "insights-ask", order: 543 });
