// PM local board: provenance and Undo for source job additions.
import { api, el, enc, eventKind, feature } from "/core.js";
import { announce } from "/keys.js";

const undoLabel = "Undo run additions";
eventKind("skill_source_undo", { quiet: true });

function sourceCredit(used, project) {
  const box = el("div", "skill-source-credit");
  const link = el("a", null, "Run #" + used.run);
  link.href = "/skills?project=" + enc(project) + "#run=" + used.run;
  box.append(el("h4", null, "Sources used"), link);
  const list = el("ul", null);
  for (const source of used.sources) {
    const version = source.digest ? " (" + source.digest.replace(/^sha256:/, "").slice(0, 12) + ")" : "";
    list.append(el("li", null, source.name + version + ", " + source.record));
  }
  box.append(list);
  return box;
}

function undoControl(run, refresh) {
  if (run.additions_undone) return el("p", null, "Run additions undone.");
  if (!run.can_undo_additions) return null;

  const button = el("button", null, undoLabel);
  button.dataset.focus = "undo-additions";
  button.type = "button";
  button.addEventListener("click", () => {
    const dialog = el("dialog", "skill-source-undo");
    const heading = el("h2", null, undoLabel);
    heading.id = "skill-source-undo-heading";
    dialog.setAttribute("aria-labelledby", heading.id);
    const prompt = el("p", null, "Undo the Knowledge entries and Triage items added by this run?");
    const form = el("form", "row skill-source-undo-actions");
    form.method = "dialog";
    const cancel = el("button", null, "Cancel");
    cancel.type = "submit";
    const apply = el("button", "primary", undoLabel);
    apply.type = "button";
    const error = el("p", "field-error");
    error.setAttribute("role", "alert");
    error.hidden = true;
    form.append(cancel, apply);
    dialog.append(el("div", "sheet-head"), prompt, error, form);
    dialog.firstElementChild.append(heading);
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (button.isConnected) button.focus();
    }, { once: true });
    dialog.addEventListener("cancel", event => {
      if (apply.disabled) event.preventDefault();
    });
    apply.addEventListener("click", async () => {
      apply.disabled = true;
      cancel.disabled = true;
      error.hidden = true;
      try {
        await api("POST", "/api/skills/" + enc(run.project) + "/runs/" + run.id + "/undo", {});
        dialog.close();
        announce("Run additions undone.");
        refresh();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        apply.disabled = false;
        cancel.disabled = false;
        apply.focus();
      }
    });
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();
  });
  return button;
}

feature({ name: "skill-source-additions", order: 555, ui: { sourceCredit, undoSourceAdditions: undoControl } });
