// PM local board: the Roadmap's dialogue with the product owner ("Plan
// future sprints", roadmap.js). A panel beside the goals from 1024 px, under
// them on narrower screens:
//   - the thread, oldest first: your messages, the owner's replies, its
//     multiple-choice questions and your answers (docs/roadmap.md: the same
//     kinds as Ask the PM's request thread). The latest exchange shows;
//     earlier messages fold behind "Show N earlier messages". Long replies
//     are plain text read as paragraphs and lists (msgBody);
//   - the next step while goals wait on your review: "Review proposed
//     goals" takes you to them;
//   - the owner's pending round as a form (ask-view.js's markup and
//     readAnswers(); "Other" takes your own words; number keys pick, Enter
//     sends); answering in words in the box below also answers it;
//   - the run's state: working (with its time), or failed with Retry;
//   - a box to write to the owner (Ctrl/Cmd+Enter sends). Sending, or
//     answering, starts or resumes the owner (roadmap-data.js startRun()).
// The boxes are built once and kept through polls; the thread is redrawn
// only when its messages change, and new owner messages are announced.
import { el, errorText, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { OTHER, readAnswers } from "/ask-view.js";
import { message } from "/roadmap-thread.js";
import { current, rm, runState, startRun } from "/roadmap-data.js";

var DRAFT_KEY = "pm-roadmap-say", TICK_MS = 1000;
var panel, thread, runLine, qBox, compose, box, err, sendBtn, unavailable, nextBox, nextText;
var threadSig = "", qSig = "", lastSeen = null, lastProject = null, tick = null, drafts = {}, busy = false, unfolded = {};

function draftKey() { return DRAFT_KEY + ":" + state.project; }
function readDraft() { try { return sessionStorage.getItem(draftKey()) || ""; } catch (e) { return ""; } }
function writeDraft(v) { try { sessionStorage.setItem(draftKey(), v); } catch (e) { /* ignore */ } }

function build() {
  panel = el("aside", "rm-dialogue");
  panel.id = "rm-dialogue";
  panel.setAttribute("aria-labelledby", "rm-dlg-h");
  var head = el("div", "rm-dlg-head"), h = el("h3", "rm-sec-title", "Product owner");
  h.id = "rm-dlg-h";
  h.tabIndex = -1;
  head.append(h, el("p", "muted small", "An AI product owner proposes sprint goals from your vision. " +
    "You decide which ones go to the PM."));
  thread = el("ol", "rm-thread");
  thread.setAttribute("aria-label", "Messages with the product owner");
  nextBox = el("div", "rm-next");
  nextBox.hidden = true;
  nextText = el("p", "rm-next-text");
  var review = el("button", "rm-next-go", "Review proposed goals");
  review.type = "button";
  review.id = "rm-review";
  review.addEventListener("click", reviewGoals);
  nextBox.append(nextText, review);
  runLine = el("div", "rm-run");
  runLine.id = "rm-run";
  qBox = el("div", "rm-q-box");
  unavailable = el("p", "muted small rm-unavailable",
    "The product owner can't be started from this board yet: your messages are kept, and it reads them when it runs.");
  unavailable.hidden = true;
  compose = el("form", "rm-compose");
  compose.noValidate = true;
  var lab = el("label", "field-label", "Write to the product owner");
  lab.htmlFor = "rm-say";
  box = el("textarea");
  box.id = "rm-say";
  box.rows = 3;
  box.maxLength = 16000;
  box.dataset.draft = "kept";
  box.placeholder = "For example: phones matter more than offline this quarter";
  box.setAttribute("aria-describedby", "rm-say-err");
  box.addEventListener("input", function () { writeDraft(box.value); err.hidden = true; });
  err = el("p", "field-error");
  err.id = "rm-say-err";
  err.hidden = true;
  var row = el("div", "row rm-actions"), hint = el("span", "muted small rm-hint");
  hint.append(el("kbd", null, "Ctrl"), "+", el("kbd", null, "Enter"), " sends");
  sendBtn = el("button", "primary", "Send");
  sendBtn.type = "submit";
  sendBtn.id = "rm-send";
  row.append(hint, sendBtn);
  compose.append(lab, box, err, row);
  compose.addEventListener("submit", function (e) { e.preventDefault(); send(); });
  box.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); }
  });
  panel.append(head, thread, nextBox, runLine, qBox, unavailable, compose);
}

// To the proposed goals' group: its title takes focus (and the page
// scrolls to it, smoothly unless motion is reduced).
function reviewGoals() {
  var t = document.getElementById("rm-g-proposed");
  if (!t) return;
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  t.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
  t.focus({ preventScroll: true });
}

// "2 proposed goals wait for your review": shown while goals are proposed
// and nothing else is asked of you here (no open round, no run going).
function paintNext(d, running) {
  var n = d.items.filter(function (i) { return i.state === "proposed"; }).length;
  var show = n > 0 && !d.questions && !running;
  var t = !show ? "" : n === 1 ? "1 proposed goal waits for your review: approve, edit or remove it."
    : n + " proposed goals wait for your review: approve, edit or remove each one.";
  if (nextText.textContent !== t) nextText.textContent = t;
  if (nextBox.contains(document.activeElement) && !show) box.focus({ preventScroll: true });
  nextBox.hidden = !show;
}

// ------------------------------------------------------------ the thread

// Where the shown thread starts: the message you sent before the owner's
// latest reply (so the latest exchange shows), or the start once unfolded.
function firstShown(msgs) {
  if (unfolded[state.project]) return 0;
  for (var i = msgs.length - 1; i >= 0; i--) if (msgs[i].author === "owner") return Math.max(0, i - 1);
  return Math.max(0, msgs.length - 2);
}

function foldRow(n) {
  var li = el("li", "rm-msg-fold"), b = el("button", "link rm-unfold",
    "Show " + n + " earlier message" + (n === 1 ? "" : "s"));
  b.type = "button";
  b.id = "rm-unfold";
  b.addEventListener("click", function () {
    unfolded[state.project] = true;
    var d = current();
    if (d) paintThread(d);
    var first = thread.querySelector(".rm-msg");
    if (first) { first.tabIndex = -1; first.focus(); }
  });
  li.append(b);
  return li;
}

function paintThread(d) {
  var pend = d.questions ? d.questions.message : null;
  var from = firstShown(d.messages);
  var sig = JSON.stringify([d.messages.map(function (m) { return [m.id, m.created]; }), pend, from]);
  if (sig === threadSig) return;
  threadSig = sig;
  var near = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 48;
  var newest0 = d.messages.length ? d.messages[d.messages.length - 1].id : 0, grew = lastSeen !== null && newest0 > lastSeen;
  var shown = d.messages.slice(from).map(function (m) { return message(m, m.id === pend); });
  thread.replaceChildren.apply(thread, (from ? [foldRow(from)] : []).concat(shown));
  if (!d.messages.length) {
    var li = el("li", "rm-msg rm-msg-empty");
    li.append(el("p", "muted", d.vision ? "Nothing said yet. “Plan future sprints” asks the product owner to " +
      "propose goals from your vision; you can also write to it first." : "Write the vision first: the product owner plans from it."));
    thread.append(li);
  }
  // The latest message from its first line: a long reply reads from its
  // start, not its end.
  if ((near || grew || lastSeen === null) && shown.length) {
    var last = shown[shown.length - 1];
    thread.scrollTop = Math.min(last.offsetTop, thread.scrollHeight);
  }
  // New owner messages since the last paint: say so (not on the first load).
  var newest = d.messages.length ? d.messages[d.messages.length - 1].id : 0;
  if (lastSeen !== null && lastProject === state.project) {
    var fresh = d.messages.filter(function (m) { return m.id > lastSeen && m.author === "owner"; });
    if (fresh.length) announce(fresh.some(function (m) { return m.kind === "questions"; })
      ? "The product owner has questions for you" : "The product owner replied");
  }
  lastSeen = newest;
  lastProject = state.project;
}

// ------------------------------------------------------------ questions

function questionsForm(pq) {
  var form = el("form", "ask-q-form rm-q-form"), qs = pq.questions;
  form.noValidate = true;
  form.append(el("p", "ask-round", qs.length === 1 ? "The product owner has a question" :
                                     "The product owner has " + qs.length + " questions"));
  var draft = drafts[state.project + "/" + pq.round] || {};
  qs.forEach(function (q, i) {
    var fs = el("fieldset", "ask-q"), lg = el("legend"), d = draft[i] || { sel: [], other: "" };
    lg.append(el("span", "ask-q-head", q.header), el("span", "ask-q-text", q.question));
    fs.append(lg);
    if (q.multi_select) fs.append(el("p", "muted small ask-q-hint", "Pick any that apply."));
    q.options.concat([{ label: "Other", other: true }]).forEach(function (o, j) {
      var lab = el("label", "ask-opt"), inp = el("input"), txt = el("span", "ask-opt-text"), top = el("span", "ask-opt-label");
      inp.type = q.multi_select ? "checkbox" : "radio";
      inp.name = "rm-q" + i;
      inp.value = o.other ? OTHER : o.label;
      inp.checked = d.sel.indexOf(inp.value) >= 0;
      top.append(el("kbd", null, String(j + 1)), document.createTextNode(" " + o.label));
      txt.append(top);
      if (o.description) txt.append(el("span", "ask-opt-desc", o.description));
      lab.append(inp, txt);
      fs.append(lab);
      if (o.other) {
        var other = el("input", "ask-other");
        other.type = "text";
        other.maxLength = 1000;
        other.autocomplete = "off";
        other.placeholder = "Your own answer";
        other.setAttribute("aria-label", "Other answer: " + q.header);
        other.value = d.other || "";
        other.addEventListener("input", function () { if (other.value.trim()) inp.checked = true; });
        fs.append(other);
      }
    });
    form.append(fs);
  });
  var e = el("p", "field-error");
  e.setAttribute("role", "alert");
  e.hidden = true;
  var row = el("div", "row rm-actions"), go = el("button", "primary", "Send answers");
  go.type = "submit";
  go.id = "rm-answer";
  row.append(go);
  form.append(e, row);
  form.addEventListener("change", function () { drafts[state.project + "/" + pq.round] = readAnswers(form).draft; });
  form.addEventListener("input", function () { drafts[state.project + "/" + pq.round] = readAnswers(form).draft; });
  form.addEventListener("keydown", function (ev) { pick(form, ev); });
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var got = readAnswers(form);
    if (got.missing >= 0) {
      e.textContent = "Pick an answer for “" + qs[got.missing].header + "”, or write your own.";
      e.hidden = false;
      form.querySelectorAll("fieldset.ask-q")[got.missing].querySelector("input").focus();
      return;
    }
    go.disabled = true;
    resume({ answers: got.answers }).then(function () {
      delete drafts[state.project + "/" + pq.round];
      announce("Answers sent to the product owner");
      box.focus();
    }).catch(function (x) { go.disabled = false; e.textContent = errorText("Couldn't send the answers: ", x); e.hidden = false; });
  });
  return form;
}

// Number keys pick the n-th choice of the focused question.
function pick(form, e) {
  var n = Number(e.key);
  if (!(n >= 1 && n <= 9) || e.ctrlKey || e.metaKey || e.altKey || e.target.classList.contains("ask-other")) return;
  var fs = e.target.closest && e.target.closest("fieldset.ask-q");
  var inp = fs && fs.querySelectorAll("input[name]")[n - 1];
  if (!inp) return;
  e.preventDefault();
  inp.checked = inp.type === "radio" ? true : !inp.checked;
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  if (inp.value === OTHER) fs.querySelector(".ask-other").focus(); else inp.focus();
}

function paintQuestions(d) {
  var pq = d.questions, sig = pq ? [state.project, pq.message, pq.round].join("/") : "";
  if (sig === qSig) return;
  var had = qBox.contains(document.activeElement);
  qSig = sig;
  qBox.replaceChildren(pq ? questionsForm(pq) : "");
  if (had) (qBox.querySelector("input") || box).focus();
}

// ------------------------------------------------------------ the run

function clock(since) {
  var s = Math.max(0, Math.round((Date.now() - Date.parse(since)) / 1000));
  if (s >= 3600) return Math.floor(s / 3600) + " h " + Math.floor(s % 3600 / 60) + " min";
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

function paintRun() {
  var r = runState(), sig = JSON.stringify(r) + busy;
  if (tick) { clearInterval(tick); tick = null; }
  if (r.state === "running" || busy) {
    if (runLine.dataset.sig !== sig) {
      runLine.dataset.sig = sig;
      var p = el("p", "ask-status rm-run-status");
      p.dataset.tone = "running";
      p.append(el("span", "ask-dot"), el("span", "rm-run-text"));
      runLine.replaceChildren(p);
    }
    var t = runLine.querySelector(".rm-run-text"), update = function () {
      t.textContent = busy && r.state !== "running" ? "Starting the product owner…"
        : "The product owner is working" + (r.started ? ", " + clock(r.started) : "…") +
          (r.activity ? ", " + r.activity : "") + (r.queued ? ", your new message is next" : "");
    };
    update();
    if (r.started) tick = setInterval(update, TICK_MS);
    return;
  }
  if (runLine.dataset.sig === sig) return;
  runLine.dataset.sig = sig;
  if (r.state !== "failed") { runLine.replaceChildren(); return; }
  var f = el("div", "ask-failure rm-failure");
  f.setAttribute("role", "alert");
  f.append(el("p", "ask-fail-msg", r.error || "The product owner stopped before it finished."),
           el("p", null, "Your vision, messages and goals are saved."));
  if (r.detail) {
    var det = el("details", "ask-details");
    det.append(el("summary", null, "Details"), el("pre", null, r.detail));
    f.append(det);
  }
  if (r.can_retry) {
    var again = el("button", "rm-retry", "Retry");
    again.type = "button";
    again.id = "rm-retry";
    again.addEventListener("click", function () { resume({}, true).catch(showErr("Couldn't retry: ")); });
    var row = el("div", "row rm-actions");
    row.append(again);
    f.append(row);
  } else {
    f.append(el("p", "muted small", "Write to it again below to start a new run."));
  }
  runLine.replaceChildren(f);
}

function showErr(prefix) {
  return function (x) { err.textContent = errorText(prefix, x); err.hidden = false; };
}

// Start, resume or retry the owner, with your message or answers first.
// Resolves to whether there is a run (false: this server has none).
function resume(body, retry) {
  busy = true;
  paintRun();
  return startRun(body).then(function (ok) {
    busy = false;
    unavailable.hidden = ok;
    paintRun();
    if (ok && retry) announce("Retrying the product owner");
    return ok;
  }, function (x) {
    busy = false;
    paintRun();
    throw x;
  });
}

function send() {
  var text = box.value.trim();
  if (!text) { err.textContent = "Write a message first."; err.hidden = false; box.focus(); return; }
  sendBtn.disabled = true;
  resume({ body: text }).then(function (ok) {
    sendBtn.disabled = false;
    box.value = "";
    writeDraft("");
    announce(!ok ? "Saved for the product owner" : runState().queued
      ? "Sent: the product owner reads it when it finishes what it is doing" : "Sent to the product owner");
  }, function (x) {
    sendBtn.disabled = false;
    showErr("Couldn't send the message: ")(x);
  });
}

// ------------------------------------------------------------ hooks

function paint(layout) {
  if (!panel) build();
  if (panel.parentNode !== layout) layout.append(panel);
  var d = current();
  if (!d) return;
  if (lastProject !== state.project && lastProject !== null) { lastSeen = null; box.value = readDraft(); }
  if (!box.value && document.activeElement !== box && readDraft()) box.value = readDraft();
  paintThread(d);
  paintQuestions(d);
  paintRun();
  paintNext(d, runState().state === "running" || busy);
  compose.querySelector("label").textContent = d.questions ? "Or answer in your own words" : "Write to the product owner";
  sendBtn.classList.toggle("primary", !d.questions); // one primary: Send answers, while a round is open
}

// "Plan future sprints": the owner starts when it has nothing to answer
// yet (no reply from it, or your message is the last); otherwise the
// dialogue is where you go on.
function open() {
  var d = current(), r = runState();
  if (!panel || !d) return;
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  var last = d.messages[d.messages.length - 1];
  var owes = !d.messages.some(function (m) { return m.author === "owner"; }) || (last && last.author === "you");
  if (r.state !== "running" && !busy && owes && !rm.noRun) {
    resume({}).then(function () { panel.querySelector("#rm-dlg-h").focus({ preventScroll: true }); },
                    showErr("Couldn't start the product owner: "));
    return;
  }
  var q = qBox.querySelector("input");
  (q || box).focus({ preventScroll: true });
}

feature({ name: "roadmap-dialogue", order: 802, ui: { paintRoadmapDialogue: paint, openRoadmapDialogue: open } });
