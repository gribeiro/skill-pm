// PM local board: the New saved job window on the Skill board. New saved
// job (skills.js) opens it instead of the form: the user says in plain
// words what the job should do (POST /api/skills/<project>/drafts), an
// assistant (pmtool/skill_draft_run.py) asks what it still needs as
// choices, at most two rounds, then writes a draft to Save, Edit in form
// (skills-editor.js, filled in) or Discard. "Fill in the form instead"
// opens the empty form. Built like Ask the PM (ask.js): a modal <dialog>
// outside the re-rendered board, so a poll never touches typed text, focus
// or a picked answer; the draft is refetched while the assistant works.
// Closing stops nothing: the typed text, the open draft and the picked
// answers are kept per tab (sessionStorage), and drafts are listed under
// the box. Writes are for this computer only (the routes refuse others).
import { api, el, enc, errorText, feature } from "/core.js";
import { announce } from "/keys.js";
import { readAnswers } from "/ask-view.js";
import { actionsFoot, button, composeForm } from "/skills-describe-parts.js";
import { FULL_ACCESS } from "/skills-editor.js";
import {
  accessNote, draftList, draftView, failureView, markField, pickKey, questionsForm, quote, statusLine,
  statusText, stepOf, steps, working,
} from "/skills-describe-view.js";

const POLL_MS = 1500, RETRY_MS = 4000, KEY = "pm-skill-describe";
const EMPTY = "Describe what the saved job should do.";
let dialog, body, returnTo = null, ctx = null, cur = null, view = null, sig = "", limits = null;
let busy = false, timer = null, clockTimer = null, seq = 0;

// ------------------------------------------------------------ kept per tab

function kept() {
  try { return JSON.parse(sessionStorage.getItem(KEY)) || {}; } catch (e) { return {}; }
}
function keep(fn) {
  const k = kept();
  fn(k);
  try { sessionStorage.setItem(KEY, JSON.stringify(k)); } catch (e) { /* private window: per page only */ }
}
const typedText = () => (kept().text || {})[ctx.project] || "";
const setText = v => keep(k => { k.text = { ...k.text, [ctx.project]: v }; });
const remember = id => keep(k => { k.open = { ...k.open, [ctx.project]: id }; });
const answerKey = round => ctx.project + "/" + cur + "/" + round;
const picked = round => (kept().answers || {})[answerKey(round)] || {};
const setPicked = (round, d) => keep(k => {
  k.answers = { ...k.answers, [answerKey(round)]: d };
  if (!d) delete k.answers[answerKey(round)];
});

// ------------------------------------------------------------ the window

function build() {
  dialog = el("dialog", "ask-dialog sd-dialog");
  dialog.id = "skills-describe";
  dialog.setAttribute("aria-labelledby", "sd-h");
  const sheet = el("div", "sheet ask sd"), head = el("div", "sheet-head");
  const heading = el("h2", null, "New saved job");
  heading.id = "sd-h";
  const x = button("×", "sd-close", "icon", () => dialog.close());
  x.setAttribute("aria-label", "Close New saved job");
  head.append(heading, x);
  body = el("div", "ask-body sd-body");
  sheet.append(head, body);
  dialog.append(sheet);
  document.body.append(dialog);
  dialog.addEventListener("close", onClosed);
  dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && e.target.id === "sd-text") { e.preventDefault(); send(); }
  });
}

// opts: {project, base, local, trigger, saved(job) -> node to focus,
// editInForm(job, after), fillForm(text)}.
export function openDescribe(opts) {
  if (dialog.open) return;
  ctx = opts;
  returnTo = opts.trigger || document.activeElement;
  body.replaceChildren(el("p", "muted", "Loading…"));
  dialog.showModal();
  const my = ++seq;
  api("GET", ctx.base + "/drafts").then(res => {
    if (my !== seq) return;
    limits = res.limits;
    const open = kept().open?.[ctx.project], rows = res.drafts;
    const again = rows.find(r => r.id === open && r.status !== "saved") ||
      (open === undefined && rows.find(r => r.status === "running" || r.status === "waiting"));
    if (again) showDraft(again.id); else showCompose(null, rows);
  }, () => { if (my === seq) showCompose(null, []); });
}

export function closeDescribe() { if (dialog?.open) { returnTo = null; dialog.close(); } }

function onClosed() {
  stop();
  cur = null;
  view = null;
  const to = returnTo;
  returnTo = null;
  if (to?.isConnected && to !== document.body) to.focus({ preventScroll: true });
}

function stop() {
  seq++;
  clearTimeout(timer);
  clearInterval(clockTimer);
  timer = clockTimer = null;
  busy = false;
}

// ------------------------------------------------------------ describe

function showCompose(error, rows) {
  stop();
  cur = null;
  view = null;
  sig = "";
  remember("compose");
  const form = composeForm({ text: typedText(), error, off: !!limits && !limits.enabled,
    maxLength: limits?.description_max || 4000, onInput: setText, onSend: send, onForm: fillForm });
  body.replaceChildren(steps(0, false), form);
  const list = rows && draftList(rows, r => showDraft(r.id));
  if (list) body.append(list);
  if (!rows) listLater();
  document.getElementById("sd-text").focus();
}

function listLater() {
  const my = seq;
  api("GET", ctx.base + "/drafts").then(res => {
    const list = my === seq && !cur && draftList(res.drafts, r => showDraft(r.id));
    if (list) body.append(list);
  }, () => {});
}

function fillForm() {
  const back = returnTo;
  returnTo = null;
  dialog.close();
  ctx.fillForm(back);
}

function send() {
  if (busy) return;
  const text = document.getElementById("sd-text").value.trim();
  if (!text) { showCompose(EMPTY); return; }
  busy = true;
  const my = ++seq;
  body.replaceChildren(steps(1, false), quote(text), statusLine(null, "Sending your description…"), working());
  announce("Sending your description");
  api("POST", ctx.base + "/drafts", { description: text }).then(res => {
    busy = false;
    setText("");
    if (my !== seq || !dialog.open) return;
    cur = res.draft.id;
    remember(cur);
    render(res.draft);
  }, err => {
    busy = false;
    if (my === seq && dialog.open) showCompose(errorText("Couldn't send it: ", err));
  });
}

// ------------------------------------------------------------ a draft

function path(suffix = "") { return ctx.base + "/drafts/" + enc(cur) + suffix; }

function showDraft(id) {
  stop();
  cur = id;
  view = null;
  sig = "";
  remember(id);
  body.replaceChildren(el("p", "muted", "Loading draft #" + id + "…"));
  fetchView();
}

function fetchView() {
  clearTimeout(timer);
  timer = null;
  const my = seq, at = cur;
  api("GET", path()).then(res => { if (my === seq && cur === at) render(res.draft); }, err => {
    if (my !== seq || cur !== at) return;
    if (err.status === 404) { remember("compose"); showCompose(null); return; }
    const line = body.querySelector(".ask-status-text");
    if (line) line.textContent = "Can't reach the board server; trying again…";
    else body.replaceChildren(el("p", "error", errorText("Couldn't load draft #" + at + ": ", err)));
    timer = setTimeout(fetchView, RETRY_MS);
  });
}

function signature(v) {
  return JSON.stringify([v.status, v.status === "running" ? stepOf(v) : v.label, v.questions?.round,
    v.job, v.failure?.reason, v.assumptions, v.saved]);
}

function render(v) {
  const before = view?.status ?? null;
  view = v;
  clearTimeout(timer);
  timer = v.status === "running" ? setTimeout(fetchView, POLL_MS) : null;
  const s = signature(v);
  if (s === sig) { tick(); return; }
  const focusIn = body.contains(document.activeElement) || document.activeElement === document.body ||
    document.activeElement === dialog;
  sig = s;
  const focused = body.contains(document.activeElement) && document.activeElement.id;
  const asked = v.status === "waiting" || v.answers.length > 0;
  const parts = [steps(stepOf(v), asked), quote(v.description, v.created), statusLine(v)];
  if (v.status === "running") {
    parts.push(working(), el("p", "muted small sd-note", "You can close this window: the assistant keeps " +
      "working, and New saved job brings you back to this draft."));
  } else if (v.status === "waiting") parts.push(questions(v));
  else if (v.status === "drafted" || v.status === "saved") parts.push(draftView(v));
  else parts.push(failureView(v));
  parts.push(actions(v));
  body.replaceChildren(...parts);
  clearInterval(clockTimer);
  clockTimer = v.status === "running" ? setInterval(tick, 1000) : null;
  if (before !== v.status) {
    if (before !== null || v.status !== "running") announce(said(v));
    if (focusIn || before === null) land(v);
  } else if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
}

function said(v) {
  if (v.status === "waiting") return v.questions.questions.length === 1 ?
    "The assistant has a question for you" : "The assistant has " + v.questions.questions.length + " questions for you";
  if (v.status === "drafted") return "Draft ready: " + v.job.title + ". Check it, then save it.";
  if (v.status === "failed") return "The draft failed. " + v.failure.message;
  if (v.status === "running") return "The assistant is writing your draft";
  return "Draft " + v.label.toLowerCase();
}

function tick() {
  const t = body.querySelector(".ask-status-text");
  if (t && view && !busy) t.textContent = statusText(view);
}

function land(v) {
  const to = v.status === "waiting" ? body.querySelector("fieldset.ask-q input[name]")
    : v.status === "drafted" || v.status === "saved" ? document.getElementById("sd-draft-title")
      : v.status === "running" ? document.getElementById("sd-status")
        : document.getElementById("sd-retry");
  (to || document.getElementById("sd-close")).focus({ preventScroll: true });
}

function actions(v) {
  return actionsFoot(v, ctx.local, v.status === "drafted" ? accessNote(FULL_ACCESS) : null, {
    another: () => showCompose(null), cancel: () => post("/cancel", {}, "Stopping the assistant…"),
    discard, edit: editInForm, save: saveDraft, close: () => dialog.close(),
    over: () => { setText(v.description); showCompose(null); },
    retry: () => post("/retry", {}, "Starting the assistant again…"),
  });
}

function lock(on) {
  busy = on;
  body.querySelectorAll(".sd-foot button").forEach(b => {
    if (on) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
  });
}

// A write on the open draft; aria-disabled keeps the focused button focused.
function post(suffix, payload, line, method = "POST") {
  if (busy) return Promise.resolve(null);
  lock(true);
  const my = seq, at = cur, t = body.querySelector(".ask-status-text");
  if (t && line) t.textContent = line;
  return api(method, path(suffix), payload).then(res => {
    lock(false);
    if (my === seq && cur === at && res.draft) { sig = ""; render(res.draft); }
    return res;
  }, err => {
    lock(false);
    if (my !== seq || cur !== at) return null;
    if (t) t.textContent = statusText(view);
    footError(err.message);
    if (err.status === 409 && err.body?.stale) {
      const reload = button("Reload the draft", "sd-reload", null, () => { sig = ""; fetchView(); });
      body.querySelector(".sd-actions").prepend(reload);
      reload.focus();
    }
    throw err;
  }).catch(() => null);
}

function footError(message) {
  const box = document.getElementById("sd-foot-error");
  if (!box) return;
  box.textContent = message;
  box.hidden = false;
}

function questions(v) {
  const round = v.questions.round;
  const form = questionsForm(v, picked(round));
  form.id = "sd-q-form";
  const save = () => setPicked(round, readAnswers(form).draft);
  form.addEventListener("change", save);
  form.addEventListener("input", save);
  form.addEventListener("keydown", e => {
    if (pickKey(form, e, document.getElementById("sd-continue"))) return;
    if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && !e.isComposing) {
      e.preventDefault();
      sendAnswers(form, round);
    }
  });
  form.addEventListener("submit", e => { e.preventDefault(); sendAnswers(form, round); });
  return form;
}

function sendAnswers(form, round) {
  if (busy) return;
  const r = readAnswers(form), err = form.querySelector("#sd-q-error");
  setPicked(round, r.draft);
  if (r.missing >= 0) {
    const fs = form.querySelectorAll("fieldset.ask-q")[r.missing];
    err.textContent = "Pick an answer for “" + fs.querySelector(".ask-q-head").textContent + "”, or choose Other and type one.";
    err.hidden = false;
    fs.querySelector("input[name]").focus();
    return;
  }
  announce("Sending your answers");
  post("/answers", { round, answers: r.answers }, "Sending your answers…").then(res => {
    if (res) setPicked(round, null);
  });
}

function saveDraft() {
  if (busy) return;
  lock(true);
  const my = seq, at = cur;
  api("POST", path("/save"), {}).then(res => {
    lock(false);
    setPicked(view.questions?.round, null);
    remember("compose");
    const node = ctx.saved(res.job);
    if (my !== seq || cur !== at) return;
    returnTo = node || returnTo;
    dialog.close();
    node?.scrollIntoView({ block: "center" });
  }, err => {
    lock(false);
    if (my !== seq || cur !== at) return;
    body.querySelectorAll(".sd-invalid").forEach(n => { n.classList.remove("sd-invalid"); n.querySelector(".field-error")?.remove(); });
    footError(errorText("", err, err.field && err.field !== "definition" ? " Edit in form to change it." : ""));
    announce(err.message);
    const row = err.status === 400 && markField(body, err.field, err.message);
    (row || document.getElementById("sd-save")).focus();
  });
}

function editInForm() {
  const job = view.job, id = cur, back = returnTo;
  returnTo = null;
  dialog.close();
  // Saved from the form (its own route): the draft has done its work.
  ctx.editInForm(job, back, () => api("DELETE", ctx.base + "/drafts/" + enc(id)).then(() => {
    keep(k => { if (k.open?.[ctx.project] === id) k.open[ctx.project] = "compose"; });
  }, () => {}));
}

function discard() {
  if (busy) return;
  post("", undefined, "Discarding…", "DELETE").then(res => {
    if (!res) return;
    announce("Draft discarded");
    showCompose(null);
  });
}

feature({ name: "skills-describe", order: 555, bind: build });
