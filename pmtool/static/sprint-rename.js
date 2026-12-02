// PM local board: rename the selected sprint from the sprint strip, as
// `pm sprint rename OLD NEW` does (pmtool/sprint_rename.py): every place
// that names the sprint follows. A "Rename" button sits in the strip's
// head after the dates; it opens a small form under the head (as the
// Roadmap's goal form: built once and kept through polls, so typed text
// stays): "New name", the error next to the field (role=alert), then
// Cancel and "Rename sprint", the primary last. Enter saves, Esc cancels;
// focus goes back to the Rename button. The field starts with the name as
// the strip shows it, so a name stored with characters no one can type
// (before the door refused them) is fixed by saving it as shown. Writes
// POST /api/sprints/<project>/<sprint>/rename {name}; on success the Sprint
// picker follows the new name, here and (through the sprint_rename event)
// in every other tab that had the old one selected. Activity sentence for
// sprint_rename. Hidden under All projects and when no one sprint is
// selected; on a phone's folded strip the button hides with the dates.
// Simple view hides the button too (660-simple-view.css) but not the form:
// the command menu's "Rename sprint X…" opens it there (on a phone it
// unfolds the strip, and folds it again when the form closes: Simple view
// has no chevron), and Esc or a save gives focus back to where it was
// before (the button can't take it).
import { $, ALL, SPRINT_PREFIX, api, el, enc, errorText, eventKind, feature, refresh, state } from "/core.js";
import { announce } from "/keys.js";
import { registerCommand } from "/cmdk.js";
import { sprintLabel, sprintText } from "/sprint-label.js";
import { loadViews } from "/views.js";

var btn = null, form = null, input = null, err = null, save = null;
var editing = null, busy = false; // editing: the stored name being renamed
var opener = null; // what had focus when the form opened (Simple view: no button)
var refold = false; // the menu unfolded a phone's strip in Simple view

eventKind("sprint_rename", {
  sentence: function (d) {
    return [sprintText(d.from) || "A sprint", " renamed to ", sprintText(d.to) || "a new name"];
  }
});

function selected() {
  if (!state.project || state.project === ALL || state.sprint.indexOf(SPRINT_PREFIX) !== 0) return null;
  var name = state.sprint.slice(SPRINT_PREFIX.length);
  return state.sprints.filter(function (s) { return s.name === name; })[0] || null;
}

function showError(text) {
  err.textContent = text;
  err.hidden = !text;
  if (text) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

function build() {
  btn = el("button", "link sprint-rename-btn", "Rename");
  btn.type = "button";
  btn.id = "sprint-rename-open";
  btn.addEventListener("click", function () { open(); });

  form = el("form", "sprint-rename");
  form.id = "sprint-rename";
  form.noValidate = true;
  form.hidden = true;
  var field = el("div", "field sprint-rename-field"), label = el("label", null, "New name");
  input = el("input");
  input.type = "text";
  input.id = "sprint-rename-name";
  input.maxLength = 200;
  input.autocomplete = "off";
  input.spellcheck = false;
  label.htmlFor = input.id;
  err = el("p", "field-error");
  err.id = "sprint-rename-err";
  err.setAttribute("role", "alert");
  err.hidden = true;
  input.setAttribute("aria-describedby", err.id);
  field.append(label, input, err);
  var cancel = el("button", "sprint-rename-cancel", "Cancel");
  cancel.type = "button";
  save = el("button", "primary sprint-rename-save", "Rename sprint");
  save.type = "submit";
  var row = el("div", "row sprint-rename-actions");
  row.append(cancel, save);
  form.append(field, row);
  form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  form.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
  });
  input.addEventListener("input", function () { showError(""); });
  cancel.addEventListener("click", function () { close(true); });
}

function open() {
  var s = selected();
  if (!s) return;
  editing = s.name;
  opener = document.activeElement;
  input.value = sprintText(s.name);
  showError("");
  form.setAttribute("aria-label", "Rename " + sprintLabel(s.name, true));
  btn.setAttribute("aria-expanded", "true");
  form.hidden = false;
  input.focus();
  input.select();
}

function close(refocus) {
  editing = null;
  busy = false;
  if (save) save.disabled = false;
  form.hidden = true;
  btn.setAttribute("aria-expanded", "false");
  var back = btn.getClientRects().length ? btn : opener;
  opener = null;
  if (refold && $("sprint-toggle") && $("sprint-toggle").getAttribute("aria-expanded") === "true") $("sprint-toggle").click();
  refold = false;
  if (refocus && back && back.isConnected && back.getClientRects().length) back.focus({ preventScroll: true });
}

function submit() {
  if (busy || editing === null) return;
  var name = input.value.replace(/\s+/g, " ").trim();
  if (!name) { showError("Type the new name first."); input.focus(); return; }
  var old = editing, project = state.project;
  busy = true;
  save.disabled = true;
  api("POST", "/api/sprints/" + enc(project) + "/" + enc(old) + "/rename", { name: name }).then(function (r) {
    if (state.project === project && state.sprint === SPRINT_PREFIX + old) state.sprint = SPRINT_PREFIX + r.to;
    close(true);
    announce("Renamed " + sprintLabel(old, true) + " to " + sprintText(r.to) + ".");
    return refresh();
  }, function (e) {
    busy = false;
    save.disabled = false;
    showError(errorText("Not renamed: ", e));
    input.focus();
  });
}

// Another tab (or the CLI) renamed the sprint this tab has selected: keep
// it selected under its new name (runs before the poll's refetch).
// Saved views that pick it were renamed with it: reload them.
function onEvents(events) {
  var renamed = false;
  events.forEach(function (e) {
    if (e.kind !== "sprint_rename" || e.project !== state.project || !e.data) return;
    renamed = true;
    if (state.sprint === SPRINT_PREFIX + e.data.from) state.sprint = SPRINT_PREFIX + e.data.to;
    if (editing === e.data.from) close(false);
  });
  if (renamed) loadViews();
}

function render() {
  var head = document.querySelector("#sprint-strip .sprint-head");
  if (!head) return;
  if (!btn) build();
  var dates = $("sprint-dates");
  if (dates && btn.previousElementSibling !== dates) dates.after(btn);
  if (form.previousElementSibling !== head) head.after(form);
  var s = selected();
  btn.hidden = !s;
  if (s) btn.setAttribute("aria-label", "Rename " + sprintLabel(s.name, true));
  if (!btn.hasAttribute("aria-expanded")) btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", form.id);
  // The sprint changed under the open form (another pick, a delete): close.
  if (editing !== null && (!s || s.name !== editing)) close(false);
}

registerCommand(function () {
  var s = selected();
  if (!s || state.view !== "board") return [];
  return [{ id: "sprint-rename:open", title: "Rename " + sprintLabel(s.name, true) + "…", group: "Sprint",
            keywords: "sprint rename name title change",
            run: function () {
              // A phone's folded strip unfolds to show the form.
              var t = $("sprint-toggle");
              if (t && !t.hidden && t.getAttribute("aria-expanded") !== "true") {
                refold = document.documentElement.hasAttribute("data-simple");
                t.click();
              }
              open();
            } }];
});

feature({ name: "sprint-rename", order: 655, render: render, onEvents: onEvents });
