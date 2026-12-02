// PM local board: a squad's message thread, in a side sheet opened from
// the squad's card on the Squads view, from its board's crumb and from a
// lead's question above the lanes (squad-thread-entry.js). One thread
// between you, the PM and the squad's lead (docs/squad-messages.md):
//   - at the top, whether what you wrote reached the lead: its state
//     (running: it reads between tasks; stopped: it is woken; can't be
//     reached, as an alert), how long the oldest unread message has waited
//     and when the lead last checked (request-wait.js's words);
//   - the messages, oldest first, each of yours and the PM's with "Read by
//     the lead" or "Not read by the lead yet" (the lead's read mark);
//   - the lead's open question as a form (number keys pick), answered in
//     place; writing in the box below also answers it;
//   - a box to write to the squad (Ctrl/Cmd+Enter sends), its draft kept
//     per squad across polls, squads and reloads.
// The thread is marked read for you while the sheet is open, the tab
// visible and the thread scrolled to its end. It refetches on the squad's squad_message events and every
// 10 s while open (read marks log no event); a new lead message is
// announced politely.
import { ago, el, errorText, feature, state, when } from "/core.js";
import { announce } from "/keys.js";
import { metaSep } from "/meta-line.js";
import { WHO, answer, deliveryTexts, loadThread, markRead, noteWrite, readLocally, receipt, say } from "/squad-thread-data.js";
import { questionForm } from "/squad-thread-form.js";
import { command } from "/squad-lead-actions.js";

var REFRESH_MS = 10000;
var dlg, title, leadBox, scroller, list, qBox, compose, box, label, err, sendBtn;
var cur = null;              // {project, name}
var data = null;             // {thread, delivery}
var sig = "", qSig = "", seen = null, timer = null, loading = 0, opener = null;
var listeners = [];
var held = {};               // "project/name#id" -> the write's `held` line
function heldKey(at, id) { return [at.project, at.name].join("/") + "#" + id; }

function key(p, n) { return "pm-squad-say:" + p + "/" + n; }
function readDraft(p, n) { try { return sessionStorage.getItem(key(p, n)) || ""; } catch (e) { return ""; } }
function writeDraft(p, n, v) { try { if (v) sessionStorage.setItem(key(p, n), v); else sessionStorage.removeItem(key(p, n)); } catch (e) { /* ignore */ } }

function build() {
  dlg = el("dialog", "sq-thread");
  dlg.id = "sq-thread";
  dlg.setAttribute("aria-labelledby", "sq-thread-title");
  var sheet = el("div", "sq-sheet"), head = el("div", "sheet-head");
  title = el("h2", null, "Messages");
  title.id = "sq-thread-title";
  title.tabIndex = -1;
  var close = el("button", "icon sq-close", "×");
  close.type = "button";
  close.setAttribute("aria-label", "Close messages");
  close.addEventListener("click", function () { dlg.close(); });
  head.append(title, close);
  leadBox = el("div", "sq-lead");
  leadBox.id = "sq-lead";
  list = el("ol", "sq-msgs");
  list.id = "sq-msgs";
  list.setAttribute("aria-label", "Messages");
  // The messages and the lead's question scroll together; the lead's
  // state stays at the top and the box at the bottom.
  scroller = el("div", "sq-scroll");
  scroller.id = "sq-scroll";
  scroller.tabIndex = 0;
  scroller.setAttribute("role", "region");
  scroller.setAttribute("aria-label", "Thread");
  scroller.addEventListener("scroll", maybeRead);
  qBox = el("div", "sq-q-box");
  compose = el("form", "sq-compose");
  compose.noValidate = true;
  label = el("label", "field-label", "Write to the squad");
  label.htmlFor = "sq-say";
  box = el("textarea");
  box.id = "sq-say";
  box.rows = 3;
  box.maxLength = 16000;
  box.dataset.draft = "kept";
  box.setAttribute("aria-describedby", "sq-say-err");
  box.addEventListener("input", function () { if (cur) writeDraft(cur.project, cur.name, box.value); err.hidden = true; });
  box.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); }
  });
  err = el("p", "field-error");
  err.id = "sq-say-err";
  err.hidden = true;
  var row = el("div", "row sq-actions"), hint = el("span", "muted small sq-hint");
  hint.append(el("kbd", null, "Ctrl"), "+", el("kbd", null, "Enter"), " sends");
  sendBtn = el("button", "primary", "Send");
  sendBtn.type = "submit";
  sendBtn.id = "sq-send";
  row.append(hint, sendBtn);
  compose.append(label, box, err, row);
  compose.addEventListener("submit", function (e) { e.preventDefault(); send(); });
  scroller.append(list, qBox);
  sheet.append(head, leadBox, scroller, compose);
  dlg.append(sheet);
  dlg.addEventListener("close", onClose);
  document.body.append(dlg);
}

// ------------------------------------------------------------ open, close

export function openThread(name, opts) {
  opts = opts || {};
  if (!dlg) build();
  var project = state.project;
  if (!cur || cur.project !== project || cur.name !== name) {
    cur = { project: project, name: name };
    data = null; sig = ""; qSig = ""; seen = null;
    list.replaceChildren(el("li", "sq-msg sq-msg-empty muted", "Loading the thread…"));
    qBox.replaceChildren();
    leadBox.replaceChildren();
  }
  title.textContent = "Messages with squad " + name;
  box.value = readDraft(project, name);
  box.placeholder = "For example: do the nav before the footer";
  err.hidden = true;
  opener = opts.from || document.activeElement;
  if (!dlg.open) dlg.showModal();
  refresh().then(function () {
    var q = opts.question && qBox.querySelector("input");
    (q || box).focus({ preventScroll: true });
  });
  if (!timer) timer = setInterval(function () { if (!document.hidden) refresh(); }, REFRESH_MS);
  box.focus({ preventScroll: true });
}

function onClose() {
  if (timer) { clearInterval(timer); timer = null; }
  var back = opener;
  opener = null;
  notify();
  if (back && back.isConnected) back.focus();
}

export function isOpen(name) { return !!(dlg && dlg.open && cur && cur.name === name && cur.project === state.project); }

// Other modules (the card and crumb counts) hear when a thread changed.
export function onThreadChange(fn) { listeners.push(fn); }
function notify() { listeners.forEach(function (fn) { fn(cur, data); }); }

export function refresh() {
  if (!cur) return Promise.resolve();
  var at = cur, n = ++loading;
  return loadThread(at.project, at.name).then(function (d) {
    if (n !== loading || at !== cur) return;
    paint(d);
  }, function (x) {
    if (n !== loading || at !== cur) return;
    if (!data) list.replaceChildren(el("li", "sq-msg sq-msg-empty", errorText("Couldn't load the thread: ", x)));
  });
}

// ------------------------------------------------------------ paint

function paint(d) {
  data = d;
  paintLead();
  var stick = paintList();
  paintReceipts();
  paintQuestion();
  if (stick) scroller.scrollTop = scroller.scrollHeight;
  var q = d.thread.question;
  label.textContent = q ? "Or answer in your own words" : "Write to squad " + cur.name;
  sendBtn.classList.toggle("primary", !q); // one primary: Send answers, while a question is open
  maybeRead();
  notify();
}

function line(cls, text) {
  var p = el("p", "req-wait-line " + cls, text);
  p.hidden = !text;
  return p;
}

function paintLead() {
  var t = deliveryTexts(data, cur.name), s = JSON.stringify(t);
  if (leadBox.dataset.sig === s) return;
  leadBox.dataset.sig = s;
  var head = el("p", "sq-lead-head");
  if (t.head) {
    var st = el("span", "squad-status", t.head);
    st.dataset.status = t.state === "running" ? "running" : t.state === "unreachable" ? "stopped" : t.state;
    head.append(el("span", "sq-lead-who", "Lead"), st);
  }
  var lines = el("div", "req-wait sq-wait" + (t.alert ? " is-alert" : ""));
  lines.append(line("req-wait-note sq-lead-detail", t.detail), line("req-wait-wait", t.wait), line("req-wait-check", t.check));
  leadBox.replaceChildren(head, lines);
}

function msgNode(m, open) {
  var li = el("li", "sq-msg");
  li.dataset.author = m.author;
  li.dataset.id = String(m.id);
  li.dataset.kind = m.kind;
  var head = el("p", "sq-msg-head meta-line"), who = el("span", "sq-msg-who", WHO[m.author] || m.author);
  var time = el("time", "sq-msg-age", ago(m.created));
  time.dateTime = m.created;
  time.dataset.ts = m.created;
  time.title = when(m.created);
  head.append(who, metaSep(), time);
  li.append(head);
  var d = m.data || {};
  if (m.kind === "question") {
    var qs = d.questions || [];
    li.append(el("p", "sq-msg-body", (qs.length === 1 ? "Asked you a question" : "Asked you " + qs.length + " questions") +
                                     (open ? " (answer below):" : ":")));
    var ul = el("ul", "sq-msg-list");
    qs.forEach(function (q) { ul.append(el("li", null, q.question)); });
    li.append(ul);
  } else if (m.kind === "answer") {
    var al = el("ul", "sq-msg-list");
    (d.answers || []).forEach(function (a) {
      var picked = (a.selected || []).concat(a.other ? [a.other] : []);
      al.append(el("li", null, (a.header ? a.header + ": " : "") + (picked.join(", ") || "(no answer)")));
    });
    li.append(el("p", "sq-msg-body", "Answered:"), al);
  } else {
    li.append(el("p", "sq-msg-body", m.body));
  }
  if (m.author !== "lead") li.append(el("p", "sq-receipt"));
  return li;
}

function atEnd() { return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48; }

// A notice's command (a failed wake at a cap: squad_reach.raise_cap_command)
// is drawn in its place in the text with Copy, as the Squads row's cap note.
function noticeNode(n) {
  var li = el("li", "sq-notice"), text = n.text || "", at = n.command ? text.indexOf(n.command) : -1;
  li.dataset.kind = n.kind || "";
  var span = el("span", "sq-notice-text", at < 0 ? text + (n.command ? " " : "") : text.slice(0, at));
  if (n.command) span.append(command(n.command), at < 0 ? "" : text.slice(at + n.command.length));
  li.append(span);
  if (n.created) {
    var time = el("time", "sq-msg-age", ago(n.created));
    time.dateTime = n.created;
    time.dataset.ts = n.created;
    li.append(time);
  }
  return li;
}

function paintList() {
  var t = data.thread, open = t.question ? t.question.message : null;
  var notes = t.notices || [];
  var s = JSON.stringify([t.messages.map(function (m) { return m.id; }), open, notes.map(function (n) { return n.id; })]);
  if (s === sig) return false;
  var first = sig === "";
  sig = s;
  var near = atEnd(), items = [];
  // The lead's side's notices ("Woke the lead with messages #3 to #4.")
  // sit after the message that was newest when they happened.
  notes.filter(function (n) { return !n.after; }).forEach(function (n) { items.push(noticeNode(n)); });
  t.messages.forEach(function (m) {
    items.push(msgNode(m, m.id === open));
    notes.filter(function (n) { return n.after === m.id; }).forEach(function (n) { items.push(noticeNode(n)); });
  });
  list.replaceChildren.apply(list, items);
  if (!t.messages.length) {
    list.append(el("li", "sq-msg sq-msg-empty muted",
      "Nothing written yet. Tell the squad what you want changed: its lead reads it between tasks and answers here."));
  }
  var newest = t.messages.length ? t.messages[t.messages.length - 1].id : 0;
  if (seen !== null) {
    var fresh = t.messages.filter(function (m) { return m.id > seen && m.author === "lead"; });
    if (fresh.length) announce(fresh.some(function (m) { return m.kind === "question"; })
      ? "The lead of squad " + cur.name + " asks you a question" : "The lead of squad " + cur.name + " replied");
  }
  seen = newest;
  return near || first;
}

// Under each message the lead hasn't read while you keep it stopped, the
// line "Stored. The lead was stopped by you ..." (the thread's `held`, so
// it is there after a reload too); under one you just sent to it, the
// POST's own line, kept for this page's life (docs/squad-messages.md 12.9).
function heldLine(m, t) {
  var mine = cur && held[heldKey(cur, m.id)];
  if (mine) return mine;
  var mark = (t.reads && t.reads.lead) || 0;
  return t.held && m.author !== "lead" && m.id > mark ? t.held : "";
}

function paintReceipts() {
  var t = data.thread;
  list.querySelectorAll(".sq-msg[data-id]").forEach(function (li) {
    var m = t.messages.filter(function (x) { return String(x.id) === li.dataset.id; })[0];
    var r = m && receipt(m, t), p = li.querySelector(".sq-receipt");
    var h = m ? heldLine(m, t) : "", hn = li.querySelector(".sq-held");
    if (!h && hn) hn.remove();
    else if (h && !hn) li.insertBefore(el("p", "sq-msg-body sq-held", h), p);
    else if (h && hn.textContent !== h) hn.textContent = h;
    if (!r || !p) return;
    if (p.textContent !== r.text) p.textContent = r.text;
    p.dataset.read = r.read ? "yes" : "no";
  });
}

function paintQuestion() {
  var q = data.thread.question, s = q ? [cur.project, cur.name, q.message].join("/") : "";
  if (s === qSig) return;
  var had = qBox.contains(document.activeElement);
  qSig = s;
  qBox.replaceChildren(q ? questionForm(q, cur, sendAnswers) : "");
  if (had) (qBox.querySelector("input") || box).focus();
}

// ------------------------------------------------------------ read, write

function maybeRead() {
  if (!data || !dlg.open || document.hidden) return;
  var t = data.thread;
  if (!t.unread || !t.unread.you || !t.last_id) return;
  if (!atEnd()) return;
  var at = cur;
  t.unread.you = 0;
  readLocally(at.name, t);
  notify();
  markRead(at.project, at.name, t.last_id).catch(function () { /* the next refresh tries again */ });
}

// After a write: the thread from the response, and what the write did for
// the lead (the POST's `lead`: kick() in pmtool/squad_reach.py).
function afterWrite(at, r) {
  if (r && r.held && r.message) {
    var line = r.held;
    held[heldKey(at, r.message.id)] = line;
    if (at === cur) sig = "";  // a poll may have drawn the message already
  }
  noteWrite(at.project, at.name, r && r.lead, r && r.thread);
  if (at === cur && r && r.thread) paint({ thread: r.thread, delivery: data && data.delivery });
  var st = r && r.lead;
  return st === "waking" ? ": its lead had stopped and is being woken up to read it"
    : st === "running" ? ": its lead reads it between tasks"
    : st === "none" ? ": its lead reads it when the squad is launched"
    : st === "held" ? ": stored; the lead was stopped by you and stays stopped"
    : st === "unreachable" ? ", but its lead can't be reached: pm squad wake " + at.name + " tries again" : "";
}

function sendAnswers(answers) {
  var at = cur;
  return answer(at.project, at.name, answers).then(function (r) {
    announce("Answers sent to the lead of squad " + at.name + afterWrite(at, r));
    box.focus();
  });
}

function send() {
  var text = box.value.trim(), at = cur;
  if (!text) { err.textContent = "Write a message first."; err.hidden = false; box.focus(); return; }
  sendBtn.disabled = true;
  say(at.project, at.name, text).then(function (r) {
    sendBtn.disabled = false;
    if (at === cur) { box.value = ""; }
    writeDraft(at.project, at.name, "");
    var said = afterWrite(at, r);
    if (at === cur) scroller.scrollTop = scroller.scrollHeight;
    announce("Sent to squad " + at.name + said);
  }, function (x) {
    sendBtn.disabled = false;
    err.textContent = errorText("Couldn't send the message: ", x);
    err.hidden = false;
  });
}

// ------------------------------------------------------------ hooks

function onEvents(events) {
  if (!dlg || !dlg.open || !cur) return;
  var mine = events.some(function (e) {
    return (e.kind === "squad_message" || e.kind === "squad_wake") && (!e.project || e.project === cur.project) && e.data && e.data.squad === cur.name;
  });
  if (mine) refresh();
}

// Back to a hidden tab with the thread open: fetch it now (the poll was
// paused), so a reply that came meanwhile is read once you can see it.
document.addEventListener("visibilitychange", function () {
  if (!document.hidden && dlg && dlg.open && cur) refresh();
});

// The lead's line follows the squad rows (its liveness) between fetches.
function render() { if (data && dlg.open) paintLead(); }

feature({ name: "squad-thread", order: 830, onEvents: onEvents, render: render,
          ui: { openSquadThread: openThread } });
