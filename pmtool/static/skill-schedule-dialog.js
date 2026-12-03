// PM local board: schedule editing and confirmation with the job's access disclosure.
import { el, feature } from "/core.js";
import { FULL_ACCESS, SPEND_HELP, skillButton } from "/skills-editor.js";
import { dollars, EVENTS, WEEKDAYS } from "/skill-schedule-display.js";

let active;

export function closeScheduleDialog() { active?.close(); }

function field(label, input) {
  const wrap = el("label", "field");
  wrap.append(el("span", "field-label", label), input);
  return wrap;
}

function choices(options) {
  const select = el("select");
  select.append(...options.map(([value, label]) => new Option(label, value)));
  return select;
}

function fieldsFor(rule) {
  const repeat = choices([["daily", "Daily"], ["weekly", "Weekly"], ["interval", "Every N hours"],
    ...Object.entries(EVENTS)]);
  repeat.value = rule?.event || rule?.kind || "daily";
  const day = choices(WEEKDAYS.map((label, i) => [i + 1, label]));
  day.value = rule?.weekday || 1;
  const time = el("input");
  time.type = "time";
  time.required = true;
  time.value = rule?.time || "09:00";
  const zone = el("input");
  zone.required = true;
  zone.placeholder = "America/Sao_Paulo";
  zone.spellcheck = false;
  zone.value = rule?.zone || "";
  const hours = el("input");
  hours.type = "number";
  hours.required = true;
  hours.min = 1;
  hours.max = 168;
  hours.value = rule?.hours || 4;

  const fields = el("div", "skill-schedule-fields");
  const dayField = field("Day of week", day), timeField = field("Time", time);
  const zoneField = field("Time zone", zone), hoursField = field("Hours", hours);
  fields.append(field("Repeat", repeat), dayField, timeField, zoneField, hoursField);
  function show(wrap, visible) {
    wrap.hidden = !visible;
    wrap.lastElementChild.disabled = !visible;
  }
  function sync() {
    const kind = repeat.value;
    const calendar = kind === "daily" || kind === "weekly";
    show(dayField, kind === "weekly");
    show(timeField, calendar);
    show(zoneField, calendar);
    show(hoursField, kind === "interval");
  }
  repeat.addEventListener("change", sync);
  sync();
  return {
    fields, repeat,
    inputs: { weekday: day, time, zone, hours, kind: repeat, event: repeat },
    rule() {
      const kind = repeat.value;
      if (kind === "interval") return { kind, hours: hours.valueAsNumber };
      if (Object.hasOwn(EVENTS, kind)) return { kind: "event", event: kind };
      const out = { kind, time: time.value, zone: zone.value.trim() };
      if (kind === "weekly") out.weekday = Number(day.value);
      return out;
    },
  };
}

function accessFacts(job) {
  const facts = el("dl", "skill-schedule-access");
  for (const [label, value] of [
    ["Model", job.model || "Choose a model"],
    ["Allowed commands", job.commands.join(", ") || "None"],
    ["Folders to read", job.read_folders.join(", ") || "None"],
    ["Folders to write", job.write_folders.join(", ") || "None"],
    ["Spend limit", job.budget_cents == null ? "No spend limit" : dollars(job.budget_cents)],
  ]) {
    const pair = el("div");
    pair.append(el("dt", null, label), el("dd", null, value));
    facts.append(pair);
  }
  return facts;
}

export function openScheduleDialog({ action, job, trigger, write }) {
  if (active?.open) return;
  const editing = action === "save";
  const dialog = active = el("dialog", "skills-dialog skill-schedule-dialog");
  const heading = el("h2", null, editing ? "Schedule saved job" :
    action === "resume" ? "Resume schedule" : "Run now");
  heading.id = "skill-schedule-title";
  dialog.setAttribute("aria-labelledby", heading.id);
  const head = el("div", "sheet-head");
  head.append(heading);
  const form = el("form", "skills-form");
  const body = el("div", "skills-editor-fields");
  const regular = el("div", "skill-schedule-dialog-body");
  const editor = editing ? fieldsFor(job.schedule?.rule) : null;
  if (editor) regular.append(editor.fields);
  regular.append(accessFacts(job), el("p", "skills-help", SPEND_HELP),
    el("p", "skills-help", "This job can start with the board closed."));
  const disclosure = el("p", "skills-access", FULL_ACCESS);
  disclosure.id = "skill-schedule-access";
  regular.append(disclosure);
  const removal = el("p", "skills-delete-question", "Remove this schedule? Its history will stay.");
  removal.id = "skill-schedule-remove-question";
  removal.hidden = true;
  body.append(regular, removal);
  const footer = el("div", "skills-editor-footer");
  const errorLine = el("p", "field-error");
  errorLine.setAttribute("role", "status");
  const actions = el("div", "skills-editor-actions");
  const remove = skillButton("Remove schedule");
  remove.hidden = !editing || !job.schedule;
  const cancel = skillButton("Cancel");
  const submit = skillButton(editing ? "Save" : heading.textContent, "primary");
  submit.type = "submit";
  submit.setAttribute("aria-describedby", disclosure.id);
  actions.append(remove, cancel, submit);
  footer.append(errorLine, actions);
  form.append(body, footer);
  dialog.append(head, form);
  document.body.append(dialog);

  let busy = false, removing = false;
  const originalHeading = heading.textContent;
  function confirmRemove(on) {
    removing = on;
    heading.textContent = on ? "Remove schedule" : originalHeading;
    remove.hidden = on;
    regular.hidden = on;
    removal.hidden = !on;
    form.noValidate = on;
    errorLine.textContent = "";
    submit.textContent = on ? "Remove schedule" : "Save";
    submit.setAttribute("aria-describedby", on ? removal.id : disclosure.id);
    (on ? cancel : remove).focus();
  }
  remove.addEventListener("click", () => { if (!busy) confirmRemove(true); });
  cancel.addEventListener("click", () => {
    if (busy) return;
    if (removing) confirmRemove(false);
    else dialog.close();
  });
  dialog.addEventListener("cancel", event => {
    if (busy || removing) event.preventDefault();
    if (!busy && removing) confirmRemove(false);
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    errorLine.textContent = "";
    for (const input of Object.values(editor?.inputs || {})) input.removeAttribute("aria-invalid");
    for (const button of actions.children) button.setAttribute("aria-disabled", "true");
    try {
      await write(removing ? "remove" : action, job, editing && !removing ? editor.rule() : null);
      if (dialog.open) dialog.close();
    } catch (error) {
      errorLine.textContent = error.message;
      if (editor?.inputs[error.field] && !removing) {
        const field = editor.inputs[error.field];
        field.setAttribute("aria-invalid", "true");
        field.focus();
      }
    } finally {
      busy = false;
      for (const button of actions.children) button.removeAttribute("aria-disabled");
    }
  });
  dialog.addEventListener("close", () => {
    if (active === dialog) active = null;
    dialog.remove();
    if (document.activeElement === document.body && trigger.getClientRects().length) {
      trigger.focus({ preventScroll: true });
    }
  });
  dialog.showModal();
  (editor?.repeat || cancel).focus();
}

feature({ name: "skill-schedule-dialog", order: 553 });
