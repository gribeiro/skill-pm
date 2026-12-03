// PM local board: the describe box and the action rows of the New saved
// job window (skills-describe.js). Primary button last
// (docs/design/direction.md); every button keeps focus while a write runs
// (aria-disabled, never disabled).
import { el } from "/core.js";

export function button(text, id, cls, fn) {
  const b = el("button", cls || null, text);
  b.type = "button";
  if (id) b.id = id;
  b.addEventListener("click", () => { if (b.getAttribute("aria-disabled") !== "true") fn(); });
  return b;
}

// opts: {text, error, off, maxLength, onInput(value), onSend(), onForm()}
export function composeForm(opts) {
  const form = el("form", "ask-compose sd-compose");
  form.noValidate = true;
  form.append(el("p", "sd-lead", "Say in your own words what the job should do: what it reads, what it may " +
    "change, how often you'd run it. An assistant asks what it still needs and writes a draft for you to check."));
  const text = el("textarea");
  text.id = "sd-text";
  text.rows = 5;
  text.maxLength = opts.maxLength;
  text.placeholder = "For example: every Monday, read the new triage items and sum up what needs a decision";
  text.value = opts.text;
  text.dataset.draft = "kept"; // stale.js: sessionStorage keeps it across a reload
  text.setAttribute("aria-describedby", "sd-text-err");
  const label = el("label", null, "What should the job do?");
  label.htmlFor = text.id;
  const err = el("p", "field-error");
  err.id = "sd-text-err";
  err.hidden = !opts.error;
  err.textContent = opts.error || "";
  if (opts.error) text.setAttribute("aria-invalid", "true");
  text.addEventListener("input", () => { opts.onInput(text.value); err.hidden = true; text.removeAttribute("aria-invalid"); });
  const f = el("div", "field");
  f.append(label, text, err);
  form.append(f);
  if (opts.off) form.append(el("p", "sd-note", "The assistant is turned off for this project (Settings), so it " +
    "can't write a draft. Fill in the form instead."));
  const go = el("button", "primary", "Send");
  go.type = "submit";
  go.id = "sd-send";
  go.setAttribute("aria-keyshortcuts", "Control+Enter Meta+Enter");
  if (opts.off) go.setAttribute("aria-disabled", "true");
  const hint = el("span", "muted small ask-hint");
  hint.append(el("kbd", null, /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl"), " + ",
    el("kbd", null, "Enter"), " to send");
  const row = el("div", "row ask-actions sd-actions");
  row.append(hint, button("Fill in the form instead", "sd-form", "link sd-form-link", opts.onForm), go);
  form.append(row);
  form.addEventListener("submit", e => { e.preventDefault(); if (go.getAttribute("aria-disabled") !== "true") opts.onSend(); });
  return form;
}

// The foot of a draft: the store's message, then the actions for its
// state; a ready draft's run access sits above them, as in the form.
// h: {another, cancel, discard, edit, save, over, retry, close}.
export function actionsFoot(v, local, access, h) {
  const foot = el("div", "sd-foot ask-foot"), row = el("div", "row ask-actions sd-actions");
  const err = el("p", "field-error sd-foot-error");
  err.id = "sd-foot-error";
  err.setAttribute("role", "alert");
  err.hidden = true;
  if (access && local) foot.append(access);
  foot.append(err, row);
  if (!local) {
    row.append(el("span", "muted small ask-hint", "Use the board on this computer to change drafts."));
    return foot;
  }
  if (v.status !== "saved") row.append(button("Describe another", "sd-another", "link sd-form-link", h.another));
  if (v.can_cancel) row.append(button(v.status === "running" ? "Cancel" : "Cancel draft", "sd-cancel", null, h.cancel));
  if (v.status === "waiting") {
    const go = el("button", "primary", "Continue");
    go.type = "submit";
    go.id = "sd-continue";
    go.setAttribute("form", "sd-q-form");
    row.append(go);
  }
  if (v.status === "drafted" || v.can_retry) row.append(button("Discard", "sd-discard", null, () => confirmRow(row, h.discard)));
  if (v.status === "drafted") {
    row.append(button("Edit in form", "sd-edit", null, h.edit));
    const save = button("Save", "sd-save", "primary", h.save);
    save.setAttribute("aria-describedby", "sd-access");
    row.append(save);
  }
  if (v.can_retry) {
    row.append(button("Start over", "sd-over", null, h.over));
    row.append(button("Try again", "sd-retry", "primary", h.retry));
  }
  if (v.status === "saved") row.append(button("Close", "sd-done", "primary", h.close));
  return foot;
}

// Discard asks once, in place of the row.
function confirmRow(row, discard) {
  const before = [...row.children];
  const q = el("span", "sd-confirm", "Discard this draft? It can't be brought back.");
  q.id = "sd-confirm";
  const no = button("Keep it", "sd-keep", null, () => {
    row.replaceChildren(...before);
    document.getElementById("sd-discard").focus();
  });
  const yes = button("Discard draft", "sd-discard-yes", "sd-danger", discard);
  yes.setAttribute("aria-describedby", q.id);
  row.replaceChildren(q, no, yes);
  yes.focus();
}
