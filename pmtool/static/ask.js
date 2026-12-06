// PM local board: Ask the PM. `C` (unless typing, or a dialog or menu is
// open), the phone's "Ask the PM" button, the Requests panel (requests.js)
// and the command menu open a modal box (built here, #ask):
//   - compose: one text area for a request in the user's own words;
//     Ctrl/Cmd+Enter sends it (POST /api/requests), which starts the PM
//     assistant (pmtool/assistant.py) on the server. "Write the task
//     myself" opens the New task form (create.js) instead;
//   - then the request's view (ask-view.js), refetched while the assistant
//     runs and on request_* events: its live status, its multiple-choice
//     questions (answers are POSTed and the session resumes), the result
//     (Undo drops filed tasks still untouched in Backlog) or the failure
//     (Retry). "Ask something else" goes back to compose.
// Closing the box doesn't stop anything: the run goes on server-side and
// reopening the request shows where it is. The typed draft and the picked
// answers are kept (per tab) until sent.
import { $, ALL, api, el, enc, errorText, feature, findTask, showNotice, state, ui } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { openCreate } from "/create.js";
import { openDetail } from "/detail.js";
import { announce, typing } from "/keys.js";
import {
  addComposeHint, failureView, field, nextView, pickKey, questionsForm, quote, readAnswers, repliesView, resultView,
  recentList, statusLine, statusText, undoText
} from "/ask-view.js";

var POLL_MS = 1500, RETRY_MS = 4000, DRAFT_KEY = "pm-ask-draft";
var dialog, body, heading, returnTo = null;
var cur = null;          // {project, id} of the request shown; null: compose
var view = null, sig = "", busy = false, timer = null, clockTimer = null, seq = 0, extra = null;
var composeHint = "", draftKey = DRAFT_KEY, drafts = {}; // "project/id/round" -> readAnswers().draft
function readDraft() { try { return sessionStorage.getItem(draftKey) || ""; } catch (e) { return ""; } }
function writeDraft(v, key = draftKey) { try { sessionStorage.setItem(key, v); } catch (e) { /* ignore */ } }

function canAsk() { return state.ready && state.projects.length > 0; }

function build() {
  dialog = el("dialog", "ask-dialog");
  dialog.id = "ask";
  dialog.setAttribute("aria-labelledby", "ask-h");
  var sheet = el("div", "sheet ask"), head = el("div", "sheet-head");
  heading = el("h2", null, "Ask the PM");
  heading.id = "ask-h";
  var x = el("button", "icon", "×");
  x.type = "button";
  x.id = "ask-close";
  x.setAttribute("aria-label", "Close Ask the PM");
  x.addEventListener("click", function () { dialog.close(); });
  head.append(heading, x);
  body = el("div", "ask-body");
  sheet.append(head, body);
  dialog.append(sheet);
  document.body.append(dialog);
  dialog.addEventListener("close", onClosed);
  dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("keydown", onKey);
}

// ------------------------------------------------------------ open / close

// opts reopens a request or composes a new one, optionally with prefilled text.
export function openAsk(opts) {
  opts = opts || {};
  if (!canAsk()) { announce("There is no project to ask about yet"); return; }
  if (!dialog.open) {
    returnTo = opts.from || document.activeElement;
    dialog.showModal();
  }
  composeHint = opts.composeHint || ""; draftKey = opts.draftKey || DRAFT_KEY;
  extra = opts.insight ? { insight: opts.insight } : null;
  if (opts.text && (!opts.draftKey || !readDraft())) writeDraft(opts.text);
  if (opts.id) showRequest(opts.project, opts.id); else showCompose();
}

function onClosed() {
  stop();
  cur = null;
  if (ui.refreshRequests) ui.refreshRequests();
  var to = returnTo;
  returnTo = null;
  if (to && to.isConnected && to !== document.body) to.focus({ preventScroll: true });
}

function stop() {
  seq++;
  if (timer) clearTimeout(timer);
  if (clockTimer) clearInterval(clockTimer);
  timer = clockTimer = null;
}

export function askShowing() { return dialog && dialog.open && cur ? cur : null; }

// ------------------------------------------------------------ compose

function showCompose(error) {
  stop();
  cur = null;
  view = null;
  sig = "";
  heading.textContent = "Ask the PM";
  var form = el("form", "ask-compose");
  form.noValidate = true;
  form.append(el("p", "muted small", "Say what you want in your own words: a change, a question, or " +
    "“stop work on X”. An assistant reads the board, asks you if something is unclear, and files it for the PM."));
  if (state.project === ALL) {
    var sel = el("select");
    state.projects.forEach(function (p) { sel.append(new Option(p.name, p.name)); });
    form.append(field("Project", sel, "ask-project"));
  }
  var text = el("textarea");
  text.rows = 5;
  text.placeholder = "For example: add dark mode to the export page";
  text.value = readDraft();
  text.dataset.draft = "kept"; // stale.js: sessionStorage keeps it across a reload
  text.setAttribute("aria-describedby", "ask-text-err");
  text.addEventListener("input", function () { writeDraft(text.value); $("ask-text-err").hidden = true; text.removeAttribute("aria-invalid"); });
  var f = field("Your request", text, "ask-text"), err = el("p", "field-error");
  err.id = "ask-text-err";
  err.hidden = !error;
  err.textContent = error || "";
  f.append(err);
  addComposeHint(f, text, composeHint);
  form.append(f);
  var send = el("button", "primary", "Send");
  send.type = "submit";
  send.id = "ask-send";
  send.setAttribute("aria-keyshortcuts", "Control+Enter Meta+Enter");
  var myself = el("button", "link", "Write the task myself");
  myself.type = "button";
  myself.id = "ask-myself";
  myself.addEventListener("click", writeMyself);
  var hint = el("span", "muted small ask-hint");
  hint.append(el("kbd", null, /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl"), " + ", el("kbd", null, "Enter"), " to send");
  var row = el("div", "row ask-actions");
  row.append(hint, myself, send); // primary last (docs/design/direction.md)
  form.append(row);
  form.addEventListener("submit", function (e) { e.preventDefault(); sendRequest(); });
  var recent = recentList(ui.requestRows ? ui.requestRows() : [], function (r) { showRequest(r.project, r.id); });
  body.replaceChildren(form);
  if (recent) body.append(recent);
  text.focus();
  if (error) text.setAttribute("aria-invalid", "true");
}

function writeMyself() {
  var text = $("ask-text") ? $("ask-text").value.trim() : "";
  var back = returnTo;
  returnTo = null;
  writeDraft(""); // it goes to the New task form instead
  dialog.close();
  openCreate(back, text);
}

function sendRequest() {
  if (busy) return;
  var text = $("ask-text").value.trim();
  if (!text) { showCompose("Write what you'd like the PM to do."); return; }
  var project = state.project !== ALL ? state.project : $("ask-project").value;
  busy = true;
  var my = ++seq, sentDraft = draftKey;
  heading.textContent = "Ask the PM";
  body.replaceChildren(quote(text), statusLine(null, true));
  announce("Sending your request");
  api("POST", "/api/requests", Object.assign({ project: project, body: text }, extra)).then(function (v) {
    busy = false;
    writeDraft("", sentDraft);
    if (my !== seq || !dialog.open) { if (ui.refreshRequests) ui.refreshRequests(); return; }
    cur = { project: project, id: v.request.id };
    render(v);
    if (ui.refreshRequests) ui.refreshRequests();
  }, function (err) {
    busy = false;
    if (my !== seq || !dialog.open) return;
    showCompose(errorText("Couldn't send it: ", err));
  });
}

// ------------------------------------------------------------ a request

function showRequest(project, id) {
  stop();
  cur = { project: project, id: id };
  view = null;
  sig = "";
  heading.textContent = "Request #" + id;
  body.replaceChildren(el("p", "muted", "Loading…"));
  fetchView();
}

function path() { return "/api/requests/" + enc(cur.project) + "/" + cur.id; }

function fetchView() {
  if (!cur) return;
  if (timer) clearTimeout(timer);
  timer = null;
  var my = seq, at = cur;
  api("GET", path()).then(function (v) {
    if (my === seq && cur === at) render(v);
  }, function (err) {
    if (my !== seq || cur !== at) return;
    var line = $("ask-status");
    if (line) line.querySelector(".ask-status-text").textContent = "Can't reach the board server; trying again…";
    else body.replaceChildren(el("p", "error", errorText("Couldn't load request #" + at.id + ": ", err)));
    timer = setTimeout(fetchView, RETRY_MS);
  });
}

function signature(v) {
  return JSON.stringify([v.phase, v.phase === "running" ? "" : v.label, v.questions && v.questions.round,
    v.tasks.map(function (t) { return [t.slug, t.exists, t.status, t.undoable]; }),
    v.failure && v.failure.reason, v.undo, v.pm_replies.length, v.phase === "running" ? 0 : v.cost_usd, v.plan]);
}

function render(v) {
  var before = view ? view.phase : null;
  view = v;
  if (timer) clearTimeout(timer);
  timer = null;
  if (v.phase === "running") timer = setTimeout(fetchView, POLL_MS);
  var s = signature(v);
  if (s === sig) { tickStatus(); return; }
  var focusIn = body.contains(document.activeElement) || document.activeElement === document.body;
  sig = s;
  heading.textContent = "Request #" + v.request.id;
  var parts = [quote(v.request.body, v.request.created), statusLine(v, false)];
  if (v.phase === "running") {
    parts.push(el("p", "muted small", "You can close this box: the assistant keeps working, and Requests shows when it's done."));
  } else if (v.phase === "waiting") {
    parts.push(questions(v));
  } else if (v.phase === "done" || (v.phase === "closed" && (v.goal || v.plan))) {
    parts.push(resultView(v, openTask));
  } else if (v.phase === "failed") {
    parts.push(failureView(v));
  } else {
    parts.push(nextView(v));
  }
  if (v.pm_replies.length) parts.push(repliesView(v));
  parts.push(actions(v));
  body.replaceChildren.apply(body, parts);
  if (clockTimer) clearInterval(clockTimer);
  clockTimer = v.phase === "running" ? setInterval(tickStatus, 1000) : null;
  if (before !== v.phase) {
    if (before !== null) announce("Request " + v.request.id + ": " + v.label);
    if (focusIn || before === null) land(v);
  }
}

function tickStatus() {
  var t = body.querySelector(".ask-status-text");
  if (t && view) t.textContent = statusText(view, false);
}

// Where focus goes when the request's phase changes.
function land(v) {
  var to = v.phase === "waiting" ? body.querySelector("fieldset.ask-q input[name]")
    : v.phase === "done" ? $("ask-result-h")
    : v.phase === "failed" ? $("ask-retry") : $("ask-status");
  (to || $("ask-close")).focus({ preventScroll: true });
}

function button(text, id, cls, fn) {
  var b = el("button", cls || null, text);
  b.type = "button";
  b.id = id;
  b.addEventListener("click", fn);
  return b;
}

function actions(v) {
  var row = el("div", "row ask-actions ask-foot");
  var retrying = v.phase === "failed" || v.can_retry;
  if (v.can_undo) row.append(button("Undo", "ask-undo", null, undo));
  row.append(button("Ask something else", "ask-again", v.phase === "done" && !retrying ? "primary" : null, function () { openAsk(); }));
  if (retrying) row.append(button("Retry", "ask-retry", "primary", retry)); // primary last
  return row;
}

function questions(v) {
  var key = cur.project + "/" + cur.id + "/" + v.questions.round;
  var form = questionsForm(v, drafts[key] || {});
  form.addEventListener("change", function () { drafts[key] = readAnswers(form).draft; });
  form.addEventListener("input", function () { drafts[key] = readAnswers(form).draft; });
  form.addEventListener("keydown", function (e) {
    if (pickKey(form, e)) return;
    if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && !e.isComposing) {
      e.preventDefault();
      sendAnswers(form, key);
    }
  });
  form.addEventListener("submit", function (e) { e.preventDefault(); sendAnswers(form, key); });
  return form;
}

function sendAnswers(form, key) {
  if (busy) return;
  var r = readAnswers(form), err = form.querySelector("#ask-q-error");
  drafts[key] = r.draft;
  if (r.missing >= 0) {
    var fs = form.querySelectorAll("fieldset.ask-q")[r.missing];
    err.textContent = "Pick an answer for “" + fs.querySelector(".ask-q-head").textContent + "”, or choose Other and type one.";
    err.hidden = false;
    fs.querySelector("input[name]").focus();
    return;
  }
  post("/answers", { answers: r.answers }, "Sending your answers…", function () { delete drafts[key]; });
}

function post(suffix, payload, line, done) {
  busy = true;
  var my = seq, at = cur, t = body.querySelector(".ask-status-text");
  if (t) t.textContent = line;
  body.querySelectorAll(".ask-foot button, #ask-continue").forEach(function (b) { b.disabled = true; });
  return api("POST", path() + suffix, payload).then(function (res) {
    busy = false;
    if (done) done(res);
    if (my === seq && cur === at) { sig = ""; render(res.view || res); }
    if (ui.refreshRequests) ui.refreshRequests();
    return res;
  }, function (err) {
    busy = false;
    if (my !== seq || cur !== at) return;
    body.querySelectorAll(".ask-foot button, #ask-continue").forEach(function (b) { b.disabled = false; });
    var box = body.querySelector("#ask-q-error") || el("p", "error");
    box.setAttribute("role", "alert");
    box.textContent = err.message;
    box.hidden = false;
    if (!box.isConnected) body.querySelector(".ask-foot").before(box);
    if (t) t.textContent = statusText(view, false);
  });
}

function retry() { post("/retry", {}, "Starting the assistant again…"); }

function undo() {
  post("/undo", {}, "Undoing…", function (res) { announce(undoText(res.undo)); });
}

function openTask(t, link) {
  var id = t.id, back = returnTo;
  function show() {
    returnTo = null;
    dialog.close();
    if (findTask(id)) openDetail(id, back && back.isConnected ? back : null);
    else showNotice("“" + t.title + "” isn't on this board view (check the filters).");
  }
  if (findTask(id) || state.project !== cur.project && state.project !== ALL) { show(); return; }
  api("GET", "/api/tasks/" + enc(cur.project) + "/" + enc(t.slug)).then(function (data) {
    if (data && data.task && !findTask(id)) state.tasks.push(data.task);
    show();
  }, show);
  link.setAttribute("aria-busy", "true");
}

// ------------------------------------------------------------ wiring

function onKey(e) {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && e.target && e.target.id === "ask-text") {
    e.preventDefault();
    sendRequest();
  }
}

function onEvents(events) {
  if (!cur || !dialog.open || busy) return;
  var hit = events.some(function (ev) {
    return /^request_/.test(ev.kind) && ev.project === cur.project && ev.data && ev.data.request === cur.id;
  });
  if (hit) fetchView();
}

function renderHook() {
  var fab = $("new-task-fab");
  if (fab) fab.hidden = !canAsk();
}

export function bindAsk() {
  build();
  var fab = $("new-task-fab");
  if (fab) fab.addEventListener("click", function () { openAsk({ from: fab }); });
  // `C` opens it on every view where asking is possible (canAsk), unless the
  // user is typing, a dialog or a menu is open. No view check: the help lists
  // C under "Anywhere" and the command menu offers it on every view.
  document.addEventListener("keydown", function (e) {
    if ((e.key !== "c" && e.key !== "C") || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.defaultPrevented || e.isComposing || e.repeat || !canAsk()) return;
    if (typing(e.target) || typing(document.activeElement)) return;
    if (document.querySelector('dialog[open], [role="menu"]:not([hidden])')) return;
    e.preventDefault();
    openAsk({ from: document.activeElement });
  });
}

registerCommand({ id: "ask", title: "Ask the PM", group: "Commands", hint: "C",
  keywords: "request new task create assistant", when: canAsk,
  run: function (c) { openAsk({ from: c.from }); } });
registerCommand({ id: "new-task", title: "New task (write it myself)", group: "Commands",
  keywords: "create add task form", when: canAsk, run: function (c) { openCreate(c.from); } });

feature({ name: "ask", order: 200, bind: bindAsk, onEvents: onEvents, render: renderHook,
          ui: { openAsk: openAsk, askShowing: askShowing } });
