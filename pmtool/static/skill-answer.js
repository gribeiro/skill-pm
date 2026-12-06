// PM local board: the free-text answer to a saved job's question.
import { el, feature } from "/core.js";
import { sendAnswer } from "/needs-ask-data.js";

// Kept in sync with skill_runtime.ANSWER_BYTES by test_skill_needs.
const ANSWER_BYTES = 32000;

function normalizedAnswer(value) {
  return value.replace(/\r\n?/g, "\n")
    .replace(/\p{Cc}/gu, char => char === "\n" || char === "\t" ? char : "")
    .replace(/^\p{White_Space}+|(?<!\p{White_Space})\p{White_Space}+$/gu, "");
}

export function skillAnswerForm(item, on, draft, save, clear) {
  const form = el("form", "ask-q-form needs-ask-form skill-answer");
  form.dataset.key = item.key;
  form.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    on.close();
  });
  if (item.read_only) {
    const note = el("p", "muted", "Use the board on this computer to change or run saved jobs.");
    note.tabIndex = -1;
    form.append(note);
    return form;
  }

  form.noValidate = true;
  const label = el("label", "field");
  const answer = el("textarea", "skill-answer-field");
  answer.rows = 3;
  answer.value = draft.answer || "";
  label.append(el("span", "field-label", "Your answer"), answer);
  const error = el("p", "field-error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  const actions = el("div", "row needs-actions");
  const send = el("button", "primary needs-send", "Send answer");
  send.type = "submit";
  actions.append(send);
  form.append(label, error, actions);
  answer.addEventListener("input", () => {
    draft.answer = answer.value;
    save();
    error.hidden = true;
  });
  function fail(text, target) {
    error.textContent = text;
    error.hidden = false;
    target.focus();
  }
  let busy = false;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const text = normalizedAnswer(answer.value);
    if (!text || new TextEncoder().encode(text).length > ANSWER_BYTES) {
      fail("Enter an answer from 1 to " + ANSWER_BYTES.toLocaleString("en-US") + " UTF-8 bytes.", answer);
      return;
    }
    busy = true;
    answer.readOnly = true;
    send.setAttribute("aria-disabled", "true");
    error.hidden = true;
    try {
      const receipt = await sendAnswer(item, [{ selected: [], other: text }]);
      clear();
      on.sent(receipt, item);
    } catch (err) {
      fail(err.message, send);
    } finally {
      busy = answer.readOnly = false;
      send.removeAttribute("aria-disabled");
    }
  });
  return form;
}

feature({ name: "skill-answer", order: 157 });
