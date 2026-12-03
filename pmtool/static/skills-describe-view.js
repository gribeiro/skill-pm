// PM local board: the views inside the New saved job window
// (skills-describe.js), built from GET /api/skills/<project>/drafts/<id>
// (pmtool/skill_draft.py's view()):
//   - the steps (Describe, Questions, Draft) and where the draft is;
//   - the description as typed and a live status line;
//   - the questions: a radio or checkbox group per question with an
//     "Other" box, number keys pick, Enter continues (as Ask the PM);
//   - the draft as a spec sheet: name, slug, model, limits, folders, the
//     pm commands it may use, the instructions, and what the assistant
//     guessed; the full-access sentence sits under it, next to Save;
//   - a failure in one sentence; the project's other drafts as rows.
// Every value is project or agent text: rendered with textContent only.
import { ago, el } from "/core.js";
import { OTHER } from "/ask-view.js";

const STEPS = ["Describe", "Questions", "Draft"];
export const TONE = { running: "running", waiting: "waiting", drafted: "drafted", failed: "failed",
  cancelled: "closed", saved: "done" };

function section(cls, heading, id) {
  const s = el("section", "sd-sec " + cls), h = el("h3", null, heading);
  if (id) { h.id = id; h.tabIndex = -1; }
  s.append(h);
  return s;
}

// step: 0 describe, 1 questions, 2 draft; asked: whether questions came.
export function steps(step, asked) {
  const ol = el("ol", "sd-steps");
  ol.setAttribute("aria-label", "Steps");
  STEPS.forEach((name, i) => {
    const li = el("li", "sd-step"), skipped = i === 1 && step > 1 && !asked;
    li.dataset.state = i < step ? (skipped ? "skipped" : "done") : i === step ? "current" : "next";
    if (i === step) li.setAttribute("aria-current", "step");
    const mark = el("span", "sd-step-mark", i < step && !skipped ? "✓" : String(i + 1));
    mark.setAttribute("aria-hidden", "true");
    const said = i < step ? (skipped ? ", none needed" : ", done") : "";
    li.append(mark, el("span", "sd-step-name", skipped ? "No questions" : name));
    if (said) li.append(el("span", "sr-only", said));
    ol.append(li);
  });
  return ol;
}

export function stepOf(v) {
  if (!v) return 0;
  if (v.status === "drafted" || v.status === "saved") return 2;
  if (v.status === "waiting" || (v.answers || []).length) return 1;
  return v.status === "running" && v.activity === "Writing the draft…" ? 2 : 1;
}

export function quote(text, created) {
  const box = el("figure", "ask-quote sd-quote");
  box.append(el("figcaption", "muted small", "You described" + (created ? " " + ago(created) : "")),
    el("blockquote", null, text));
  return box;
}

function clock(since) {
  const s = Math.max(0, Math.round((Date.now() - Date.parse(since)) / 1000));
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

export function statusText(v, sending) {
  if (sending) return sending;
  if (v.status !== "running" || !v.run?.started) return v.label;
  return v.label.replace(/…$/, "") + " · " + clock(v.run.started);
}

export function statusLine(v, sending) {
  const p = el("p", "ask-status sd-status");
  p.id = "sd-status";
  p.tabIndex = -1;
  p.dataset.tone = sending ? "running" : TONE[v.status];
  p.append(el("span", "ask-dot"), el("span", "ask-status-text", statusText(v, sending)));
  return p;
}

// The working state: what is coming, drawn as the draft's outline.
export function working() {
  const box = el("div", "sd-working");
  box.setAttribute("aria-hidden", "true");
  for (const w of ["w60", "w35", "w90", "w75", "w50"]) box.append(el("span", "sd-bone " + w));
  return box;
}

// ------------------------------------------------------------ questions

export function questionsForm(v, draft) {
  const qs = v.questions.questions, round = v.questions.round;
  const form = el("form", "ask-q-form sd-q-form");
  form.noValidate = true;
  form.dataset.round = round;
  form.dataset.draft = "kept"; // stale.js: the window keeps the picks itself
  form.append(el("p", "ask-round",
    (qs.length === 1 ? "The assistant has a question" : "The assistant has " + qs.length + " questions") +
    " before it writes the draft (round " + round + " of " + (v.rounds_used + v.rounds_left) + ")."));
  qs.forEach((q, i) => {
    const fs = el("fieldset", "ask-q"), lg = el("legend");
    lg.append(el("span", "ask-q-head", q.header), el("span", "ask-q-text", q.question));
    fs.append(lg);
    if (q.multi_select) fs.append(el("p", "muted small", "Pick any that apply."));
    const d = draft[i] || { sel: [], other: "" };
    q.options.concat([{ label: "Other", other: true }]).forEach((o, j) => {
      const lab = el("label", "ask-opt" + (o.other ? " ask-opt-other" : "")), inp = el("input");
      inp.type = q.multi_select ? "checkbox" : "radio";
      inp.name = "sd-q" + i;
      inp.value = o.other ? OTHER : o.label;
      inp.checked = d.sel.includes(inp.value);
      const txt = el("span", "ask-opt-text"), top = el("span", "ask-opt-label");
      top.append(el("kbd", null, String(j + 1)), document.createTextNode(" " + o.label));
      txt.append(top);
      if (o.description) txt.append(el("span", "ask-opt-desc", o.description));
      lab.append(inp, txt);
      fs.append(lab);
      if (!o.other) return;
      const box = el("input", "ask-other");
      box.type = "text";
      box.maxLength = 1000;
      box.autocomplete = "off";
      box.placeholder = "Your own answer";
      box.setAttribute("aria-label", "Other answer: " + q.header);
      box.value = d.other || "";
      box.addEventListener("input", () => {
        if (box.value.trim() && !inp.checked) { inp.checked = true; inp.dispatchEvent(new Event("change", { bubbles: true })); }
      });
      fs.append(box);
    });
    form.append(fs);
  });
  const most = Math.min(9, 1 + Math.max(...qs.map(q => q.options.length)));
  const hint = el("p", "muted small ask-hint sd-q-hint");
  hint.append(el("kbd", null, "1"), "–", el("kbd", null, String(most)), " to pick, ",
    el("kbd", null, "Enter"), " to continue");
  form.append(hint);
  const err = el("p", "error sd-error");
  err.id = "sd-q-error";
  err.setAttribute("role", "alert");
  err.hidden = true;
  form.append(err);
  return form;
}

// Number keys pick the n-th choice of the focused question (else the first
// unanswered one); a single-choice pick moves on, the last to `next`.
export function pickKey(form, e, next) {
  const n = Number(e.key);
  if (!(n >= 1 && n <= 9) || e.ctrlKey || e.metaKey || e.altKey) return false;
  if (e.target.classList && e.target.classList.contains("ask-other")) return false;
  const sets = [...form.querySelectorAll("fieldset.ask-q")];
  const fs = e.target.closest?.("fieldset.ask-q") || sets.find(f => !f.querySelector("input[name]:checked")) || sets[0];
  const inp = fs.querySelectorAll("input[name]")[n - 1];
  if (!inp) return false;
  e.preventDefault();
  inp.checked = inp.type === "radio" ? true : !inp.checked;
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  if (inp.value === OTHER && inp.checked) fs.querySelector(".ask-other").focus();
  else if (inp.type === "checkbox") inp.focus();
  else {
    const after = sets[sets.indexOf(fs) + 1];
    (after ? after.querySelector("input[name]:checked") || after.querySelector("input[name]") : next)?.focus();
  }
  return true;
}

// ------------------------------------------------------------ the draft

function money(cents) { return "$" + (cents / 100).toFixed(2); }

function chips(items, empty, prefix = "") {
  if (!items || !items.length) return el("span", "sd-none", empty);
  const ul = el("ul", "sd-chips");
  for (const item of items) ul.append(el("li", null, prefix + item));
  return ul;
}

function fact(dl, field, term, value) {
  const row = el("div", "sd-fact");
  row.dataset.field = field;
  row.append(el("dt", null, term));
  const dd = el("dd");
  dd.append(typeof value === "string" ? document.createTextNode(value) : value);
  row.append(dd);
  dl.append(row);
}

export function draftView(v) {
  const job = v.job || {}, box = el("div", "sd-result");
  if (v.understood) {
    const u = el("p", "sd-understood");
    u.append(el("span", "sd-understood-lead", "The assistant understood: "), document.createTextNode(v.understood));
    box.append(u);
  }
  const sheet = el("article", "sd-sheet");
  sheet.setAttribute("aria-labelledby", "sd-draft-title");
  const head = el("div", "sd-sheet-head");
  head.dataset.field = "title slug description definition";
  const kicker = el("p", "sd-kicker", v.status === "saved" ? "Saved job" : "Draft, not saved yet");
  const title = el("h3", "sd-title", job.title || "Untitled");
  title.id = "sd-draft-title";
  title.tabIndex = -1;
  head.append(kicker, title, el("p", "sd-slug", job.slug || ""));
  if (job.description) head.append(el("p", "sd-desc", job.description));
  sheet.append(head);
  const dl = el("dl", "sd-facts");
  fact(dl, "model", "Model", job.model || "Not chosen yet");
  fact(dl, "max_minutes", "Time limit", job.max_minutes + (job.max_minutes === 1 ? " minute" : " minutes"));
  fact(dl, "budget_cents", "Spend limit", job.budget_cents == null ? "No spend limit" : money(job.budget_cents));
  fact(dl, "read_folders", "Folders to read", chips(job.read_folders, "None listed"));
  fact(dl, "write_folders", "Folders to write", chips(job.write_folders, "None: it writes no files"));
  fact(dl, "commands", "Allowed pm commands", chips(job.commands, "None", "pm "));
  sheet.append(dl);
  const ins = section("sd-instructions", "Instructions");
  ins.dataset.field = "instructions";
  ins.append(el("p", "sd-prose", job.instructions || ""));
  sheet.append(ins);
  box.append(sheet);
  if (v.assumptions && v.assumptions.length) {
    const s = section("sd-guesses", "What the assistant guessed");
    s.append(el("p", "muted small", "Not asked; check these before you save."));
    const ul = el("ul", "sd-guess-list");
    for (const a of v.assumptions) ul.append(el("li", null, a));
    s.append(ul);
    box.append(s);
  }
  return box;
}

// The full-access sentence (skills-editor.js FULL_ACCESS), next to Save
// in the window's foot, as in the form.
export function accessNote(text) {
  const note = el("div", "sd-risk");
  const p = el("p", null, text);
  p.id = "sd-access";
  note.append(el("strong", null, "Run access"), p);
  return note;
}

// A refused save: the store's message under the part of the draft at fault.
export function markField(body, field, message) {
  const row = field && body.querySelector('[data-field~="' + CSS.escape(field) + '"]');
  if (!row) return null;
  row.classList.add("sd-invalid");
  const err = el("p", "field-error");
  err.id = "sd-field-error";
  err.textContent = message;
  row.append(err);
  row.tabIndex = -1;
  row.setAttribute("aria-describedby", err.id);
  return row;
}

export function failureView(v) {
  const f = v.failure, box = el("div", "ask-failure sd-failure");
  box.dataset.tone = v.status;
  box.setAttribute("role", "alert");
  box.append(el("p", "ask-fail-msg", v.status === "cancelled" ? "You stopped the assistant." :
    f ? f.message : "It failed."),
  el("p", null, "Your description is kept. Try again, or change it and start over."));
  if (f && f.detail) {
    const d = el("details", "ask-details");
    d.append(el("summary", null, "Details"), el("pre", null, f.detail));
    box.append(d);
  }
  return box;
}

// The project's drafts under the box: the unfinished ones, newest first.
export function draftList(rows, onPick) {
  const open = rows.filter(r => r.status !== "saved");
  if (!open.length) return null;
  const s = el("section", "ask-recent sd-recent"), ul = el("ul");
  s.append(el("h3", null, open.length === 1 ? "Your draft" : "Your drafts"));
  for (const r of open.slice(0, 6)) {
    const b = el("button", "req-row sd-row"), li = el("li");
    b.type = "button";
    b.dataset.tone = TONE[r.status];
    b.dataset.id = r.id;
    b.append(el("span", "req-state", r.label), el("span", "req-body", r.title || r.description),
      el("span", "req-meta", "#" + r.id + " · " + ago(r.updated || r.created)));
    b.addEventListener("click", () => onPick(r));
    li.append(b);
    ul.append(li);
  }
  s.append(ul);
  return s;
}
