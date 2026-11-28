// PM local board: the Roadmap's goal form (roadmap-list.js), for editing a
// goal in place and for adding one yourself: a title (one line, up to 120
// characters), the goal (what the sprint should achieve) and why. Enter in
// the title or Ctrl/Cmd+Enter anywhere saves, Esc cancels. The form is
// built once per goal and kept through polls, so typed text stays.
import { el, errorText } from "/core.js";

var n = 0;

function field(label, input, hint) {
  var f = el("div", "field rm-field"), id = "rm-f" + (++n), l = el("label", null, label);
  l.htmlFor = id;
  input.id = id;
  f.append(l);
  if (hint) {
    var h = el("span", "muted small rm-field-hint", hint);
    h.id = id + "-hint";
    input.setAttribute("aria-describedby", h.id);
    f.append(h);
  }
  f.append(input);
  return f;
}

// opts: {item (to edit) or null, label (the primary button), onSave(values)
// -> promise, onCancel()}. Returns the form; form.fill(item) resets it.
export function goalForm(opts) {
  var form = el("form", "rm-form");
  form.noValidate = true;
  var title = el("input"), goal = el("textarea"), why = el("textarea");
  title.type = "text";
  title.maxLength = 120;
  title.autocomplete = "off";
  title.className = "rm-in-title";
  goal.rows = 3;
  goal.maxLength = 2000;
  goal.className = "rm-in-goal";
  why.rows = 2;
  why.maxLength = 2000;
  why.className = "rm-in-why";
  title.placeholder = "For example: Offline board";
  goal.placeholder = "What this sprint should achieve";
  why.placeholder = "Why now, or why in this order";
  var err = el("p", "field-error");
  err.setAttribute("role", "alert");
  err.hidden = true;
  var row = el("div", "row rm-actions"), hint = el("span", "muted small rm-hint");
  hint.append(el("kbd", null, "Ctrl"), "+", el("kbd", null, "Enter"), " saves · ", el("kbd", null, "Esc"), " cancels");
  var cancel = el("button", "rm-cancel", "Cancel"), save = el("button", "primary rm-save", opts.label);
  cancel.type = "button";
  save.type = "submit";
  row.append(hint, cancel, save);
  form.append(field("Title", title), field("Goal", goal), field("Why", why, "Optional"), err, row);

  function values() {
    return { title: title.value.replace(/\s+/g, " ").trim(), goal: goal.value.trim(), rationale: why.value.trim() };
  }
  function submit() {
    var v = values();
    if (!v.title) {
      err.textContent = "Give the goal a title.";
      err.hidden = false;
      title.setAttribute("aria-invalid", "true");
      title.focus();
      return;
    }
    save.disabled = true;
    opts.onSave(v).then(function () { save.disabled = false; }, function (e) {
      save.disabled = false;
      err.textContent = errorText("Couldn't save the goal: ", e);
      err.hidden = false;
    });
  }
  form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  form.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); opts.onCancel(); return; }
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey || e.target === title)) { e.preventDefault(); submit(); }
  });
  title.addEventListener("input", function () { title.removeAttribute("aria-invalid"); err.hidden = true; });
  cancel.addEventListener("click", function () { opts.onCancel(); });
  form.fill = function (it) {
    title.value = it ? it.title : "";
    goal.value = it ? it.goal : "";
    why.value = it ? it.rationale : "";
    err.hidden = true;
    title.removeAttribute("aria-invalid");
  };
  form.fill(opts.item);
  form.values = values;
  form.first = title;
  return form;
}

// The fields of `v` that differ from item `it` (for an update).
export function changes(it, v) {
  var out = {};
  ["title", "goal", "rationale"].forEach(function (k) { if ((it[k] || "") !== v[k]) out[k] = v[k]; });
  return out;
}
