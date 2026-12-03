// PM local board: definition forms for the Skill board.
import { api, el } from "/core.js";
import { announce } from "/keys.js";
import { buildSourceEditor, sourceDisclosure } from "/skill-source-editor.js";

export const FULL_ACCESS = "pm checks the command list when the job uses pm, but the agent runs with your full file and network access and can ignore its folder rules or open the database directly.";
export const SPEND_HELP = "Stops when reported or estimated spend reaches this amount. A model call can go over.";
const NO_PRICE = "Set a model price or clear the spend limit.";
const STALE = "This saved job changed. Reload it and try again.";
const COMMANDS = [
  "kb add", "kb edit", "kb list", "kb show", "skill ask", "skill done", "skill export",
  "sprint show", "sprint update", "task list", "task show", "triage accept",
  "triage add", "triage duplicate", "triage list", "triage show",
];

export function skillButton(text, cls) {
  const button = el("button", cls, text);
  button.type = "button";
  return button;
}

function copiedSlug(slug) {
  const source = slug.replace(/^builtin-/, "");
  const prefix = source.slice(0, 43);
  const stem = source.length <= 43 || source[43] === "-" ? prefix : prefix.replace(/-[^-]*$/, "");
  return stem + "-copy";
}

function copiedTitle(title) {
  const encoder = new TextEncoder();
  const bytes = encoder.encode(title);
  const stem = new TextDecoder().decode(bytes.slice(0, 73), { stream: true });
  return stem.trimEnd() + " (copy)";
}

let active;
export function closeSkillEditor() {
  if (active) active.close();
}

// prefill: a definition to start a New one from (a draft written from
// words, skills-describe.js); it is saved through the same route.
export function openSkillEditor({ action, base, job, models, builtinVersion, saved, closed, prefill }) {
  if (active) return;
  const deleting = action === "Delete", copying = action === "Copy", editing = action === "Edit";
  const dialog = el("dialog", "skills-dialog");
  active = dialog;
  const head = el("div", "sheet-head");
  const heading = el("h2", null, action + " saved job" + (deleting ? "?" : ""));
  heading.id = "skills-editor-title";
  dialog.setAttribute("aria-labelledby", heading.id);
  head.append(heading);
  const form = el("form", "skills-form");
  form.noValidate = true;
  const scroll = el("div", "skills-editor-fields");
  const fields = {};
  let original, busy = false, result;
  const item = job && base + "/jobs/" + encodeURIComponent(job.slug);

  function field(key, label, tag = "input", value = "") {
    const row = el("div", "field"), labelNode = el("label", "field-label", label);
    const input = el(tag);
    input.id = "skills-field-" + key;
    labelNode.htmlFor = input.id;
    if (tag !== "select") input.value = value;
    row.append(labelNode, input);
    fields[key] = input;
    scroll.append(row);
    return input;
  }

  const modelOptions = new Map(models.map(model => [model.name, model]));
  let name, spend, spendStatus, checks, sources;
  let saveControl;
  const sourceAccess = el("p", "skills-access");
  sourceAccess.id = "skills-source-access";
  sourceAccess.hidden = true;
  function updateSourceAccess() {
    sourceAccess.hidden = !sources?.values().length;
    sourceAccess.textContent = sourceAccess.hidden ? "" : sourceDisclosure(fields.model.value);
    saveControl?.setAttribute("aria-describedby",
      sourceAccess.hidden ? "skills-access" : "skills-access skills-source-access");
  }
  if (deleting) {
    const question = el("p", "skills-delete-question", "Delete " + job.title + "? You can still see its previous runs.");
    question.id = "skills-delete-question";
    dialog.setAttribute("aria-describedby", question.id);
    scroll.append(question);
  } else {
    name = field("title", "Name");
    if (!editing) field("slug", "Slug", "input", copying ? copiedSlug(job.slug) : prefill?.slug || "");
    if (!copying) {
      field("description", "Description");
      field("instructions", "Instructions", "textarea").rows = 4;
      field("model", "Model", "select");
      const group = el("fieldset", "skills-commands");
      const legend = el("legend", "field-label", "Allowed pm commands");
      legend.tabIndex = -1;
      fields.commands = legend;
      checks = COMMANDS.map(command => {
        const label = el("label", "skills-check");
        const box = el("input");
        box.type = "checkbox";
        label.append(box, command);
        return { command, box, label };
      });
      const grid = el("div", "skills-command-grid");
      grid.append(...checks.map(check => check.label));
      group.append(legend, grid);
      scroll.append(group);
      for (const [key, label] of [["read_folders", "Folders to read"], ["write_folders", "Folders to write"]]) {
        const input = field(key, label, "textarea");
        input.rows = 2;
        input.placeholder = "One project-relative path per line";
      }
      sources = buildSourceEditor();
      fields.source_ids = sources.legend;
      scroll.append(sources.group);
      sources.group.addEventListener("change", updateSourceAccess);
      fields.model.addEventListener("change", updateSourceAccess);
      field("max_minutes", "Time limit (minutes)").inputMode = "numeric";
      spend = field("budget_cents", "Spend limit (USD)");
      spend.inputMode = "decimal";
      const help = el("p", "skills-help", SPEND_HELP);
      help.id = "skills-spend-help";
      spendStatus = el("p", "skills-help");
      spendStatus.id = "skills-spend-status";
      spendStatus.setAttribute("role", "status");
      spend.setAttribute("aria-describedby", help.id + " " + spendStatus.id);
      spend.after(help, spendStatus);
      fields.model.addEventListener("change", updateSpend);
      spend.addEventListener("input", updateSpend);
      fill(job || prefill);
    } else {
      if (builtinVersion) name.placeholder = "Use the built-in name";
      else name.value = copiedTitle(job.title);
    }
  }

  function updateSpend() {
    const model = modelOptions.get(fields.model.value);
    const unpriced = model?.runner === "codex" && !model.priced;
    // Keep a focused field focusable when the last digit of an old cap is cleared.
    spend.readOnly = unpriced && !spend.value.trim();
    spend.setAttribute("aria-disabled", String(spend.readOnly));
    spendStatus.textContent = unpriced ? "Cost not known" :
      spend.value.trim() ? "" : "No spend limit";
  }

  function values() {
    const folders = key => fields[key].value.split("\n").map(path => path.trim()).filter(Boolean);
    const text = spend.value.trim(), minutes = fields.max_minutes.value.trim();
    const cents = text ? Math.round(Number(text) * 100) : null;
    if (text && (!/^(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/.test(text) ||
        cents < 1 || cents > 10000)) {
      throw { field: "budget_cents", message: "Enter an amount from $0.01 to $100.00 with up to two decimal places." };
    }
    if (text && !modelOptions.get(fields.model.value)?.priced) {
      throw { field: "budget_cents", message: NO_PRICE };
    }
    if (!/^[0-9]+$/.test(minutes) || Number(minutes) < 1 || Number(minutes) > 60) {
      throw { field: "max_minutes", message: "Use an integer from 1 to 60." };
    }
    if (sources.removed()) {
      throw { field: "source_ids", message: "This source was removed." };
    }
    return {
      source_ids: sources.values(),
      title: name.value, description: fields.description.value, instructions: fields.instructions.value,
      model: fields.model.value || null, commands: checks.filter(check => check.box.checked).map(check => check.command),
      read_folders: folders("read_folders"), write_folders: folders("write_folders"),
      max_minutes: Number(minutes), budget_cents: cents,
    };
  }

  function fill(definition) {
    const select = fields.model, selected = definition?.model;
    select.replaceChildren(new Option("Choose a model", ""));
    for (const model of models) select.add(new Option(model.name, model.name));
    if (selected && !modelOptions.has(selected)) select.add(new Option(selected + " (unavailable)", selected));
    select.value = selected || "";
    for (const key of ["title", "description", "instructions"]) fields[key].value = definition?.[key] ?? "";
    for (const key of ["read_folders", "write_folders"]) fields[key].value = (definition?.[key] || []).join("\n");
    for (const { command, box } of checks) box.checked = !!definition?.commands.includes(command);
    fields.max_minutes.value = definition?.max_minutes ?? 10;
    spend.value = definition?.budget_cents == null ? "" : (definition.budget_cents / 100).toFixed(2);
    updateSpend();
    sources.fill(definition);
    updateSourceAccess();
    original = definition;
  }

  const error = el("p", "field-error");
  error.id = "skills-editor-error";
  error.tabIndex = -1;
  error.hidden = true;
  const reload = skillButton("Reload saved job");
  reload.hidden = true;
  const actions = el("div", "row skills-editor-actions");
  const cancel = skillButton("Cancel");
  const submit = skillButton(deleting ? "Delete saved job" : copying ? "Copy" : "Save", "primary");
  submit.type = "submit";
  actions.append(cancel, submit);
  const footer = el("div", "skills-editor-footer");
  footer.append(error, reload);
  if (!deleting) {
    const disclosure = el("p", "skills-access", FULL_ACCESS);
    disclosure.id = "skills-access";
    submit.setAttribute("aria-describedby", disclosure.id);
    saveControl = submit;
    if (sources) updateSourceAccess();
    footer.append(disclosure);
    if (sources) footer.append(sourceAccess);
  }
  footer.append(actions);
  form.append(scroll, footer);
  dialog.append(head, form);

  let invalid;
  function clearError() {
    if (invalid) {
      const ids = invalid.getAttribute("aria-describedby").split(" ").filter(id => id !== error.id);
      if (ids.length) invalid.setAttribute("aria-describedby", ids.join(" "));
      else invalid.removeAttribute("aria-describedby");
      invalid.removeAttribute("aria-invalid");
      invalid = null;
    }
    error.hidden = true;
    reload.hidden = true;
  }

  function showError(err) {
    error.textContent = err.message;
    error.hidden = false;
    announce(err.message);
    reload.hidden = !(editing && err.status === 409 && err.message === STALE);
    invalid = fields[err.field];
    if (invalid) {
      const ids = [invalid.getAttribute("aria-describedby"), error.id].filter(Boolean);
      invalid.setAttribute("aria-describedby", ids.join(" "));
      invalid.setAttribute("aria-invalid", "true");
      invalid.focus();
    } else error.focus();
  }

  async function request(work) {
    if (busy) return;
    busy = true;
    // aria-disabled keeps the focused button in place while the write is pending.
    for (const control of [cancel, submit, reload]) control.setAttribute("aria-disabled", "true");
    try {
      await work();
    } catch (err) {
      if (dialog.open) {
        clearError();
        showError(err);
      }
    } finally {
      busy = false;
      for (const control of [cancel, submit, reload]) control.removeAttribute("aria-disabled");
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    request(async () => {
      clearError();
      if (deleting) result = await api("DELETE", item + "?revision=" + job.revision);
      else if (copying) {
        const body = { slug: fields.slug.value.trim(), builtin_version: !!builtinVersion };
        if (!builtinVersion || name.value.trim()) body.title = name.value;
        result = await api("POST", item + "/copy", body);
      } else {
        const definition = values();
        if (editing) {
          const changes = Object.fromEntries(Object.entries(definition).filter(([key, value]) =>
            JSON.stringify(value) !== JSON.stringify(original[key])));
          result = await api("PATCH", item, { revision: original.revision, changes });
        } else {
          result = await api("POST", base, { ...definition, slug: fields.slug.value.trim() });
        }
      }
      if (dialog.open) dialog.close();
    });
  });
  reload.addEventListener("click", () => request(async () => {
    const { job: fresh } = await api("GET", item);
    if (!dialog.open) return;
    if (fresh.deleted) throw new Error("This saved job was deleted.");
    clearError();
    fill(fresh);
    name.focus();
  }));
  cancel.addEventListener("click", () => { if (!busy) dialog.close(); });
  dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  dialog.addEventListener("close", () => {
    dialog.remove();
    active = null;
    sources?.unsubscribe();
    if (result) saved(result.job);
    closed(result?.job);
  });
  document.body.append(dialog);
  if (deleting) heading.tabIndex = -1;
  (name || heading).autofocus = true;
  dialog.showModal();
}
