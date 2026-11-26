// PM local board: a small task picker for the detail sheet's sub-task and
// link controls (relations.js). A combobox: type to search the loaded tasks
// by title or slug, Up/Down move through the matches, Enter picks, Escape
// closes it (and not the sheet). A re-render keeps the query and the
// highlighted match, so a poll never loses what was typed.
import { LANE_LABEL, el, feature } from "/core.js";

var MAX_SHOWN = 8;
var box = null, input = null, list = null, count = null, label = null;
var current = null; // {source(), onPick(task), opener, matches, active}

function build() {
  box = el("div", "rel-picker");
  box.hidden = true;
  label = el("label", "rel-picker-label");
  label.htmlFor = "rel-picker-q";
  label.id = "rel-picker-l";
  var row = el("div", "row");
  input = el("input");
  input.type = "text";
  input.id = "rel-picker-q";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.placeholder = "Search by title or slug";
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "true");
  input.setAttribute("aria-controls", "rel-picker-list");
  var cancel = el("button", null, "Cancel");
  cancel.type = "button";
  cancel.addEventListener("click", function () { closePicker(true); });
  row.append(input, cancel);
  list = el("ul", "rel-picker-list");
  list.id = "rel-picker-list";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-labelledby", "rel-picker-l");
  count = el("p", "muted small rel-picker-count");
  count.setAttribute("role", "status");
  box.append(label, row, list, count);

  input.addEventListener("input", function () {
    if (current) { current.matches = []; current.active = 0; draw(); }
  });
  input.addEventListener("keydown", onKey);
  // Keep focus in the box while an option is clicked.
  list.addEventListener("mousedown", function (e) { e.preventDefault(); });
  list.addEventListener("click", function (e) {
    var li = e.target.closest ? e.target.closest("[role=option]") : null;
    if (li && current) pick(Number(li.dataset.i));
  });
}

function onKey(e) {
  if (!current) return;
  var n = current.matches.length;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (n) current.active = (current.active + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
    draw();
  } else if (e.key === "Enter") {
    e.preventDefault();
    if (n) pick(current.active);
  } else if (e.key === "Escape") {
    // The sheet is a modal <dialog>: Escape here closes only the picker.
    e.preventDefault();
    e.stopPropagation();
    closePicker(true);
  }
}

function matches(q) {
  var words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return current.source().filter(function (t) {
    var hay = ((t.title || "") + " " + t.slug).toLowerCase();
    return words.every(function (w) { return hay.indexOf(w) !== -1; });
  }).sort(function (a, b) {
    var da = a.status === "done" ? 1 : 0, db = b.status === "done" ? 1 : 0;
    return da - db || String(a.priority).localeCompare(String(b.priority)) ||
           String(a.title || a.slug).localeCompare(String(b.title || b.slug));
  });
}

function draw() {
  var all = matches(input.value);
  var keep = current.matches[current.active];
  current.matches = all.slice(0, MAX_SHOWN);
  // A poll rebuilt the tasks: keep the same one highlighted.
  var at = keep ? current.matches.findIndex(function (t) { return t.id === keep.id; }) : -1;
  current.active = at >= 0 ? at : 0;
  list.textContent = "";
  current.matches.forEach(function (t, i) {
    var li = el("li", "rel-option");
    li.id = "rel-picker-o" + i;
    li.dataset.i = String(i);
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", i === current.active ? "true" : "false");
    var chip = el("span", "dep-status", LANE_LABEL[t.status] || t.status);
    chip.dataset.status = t.status;
    li.append(chip, el("span", "dep-title", t.title || t.slug), el("span", "dep-slug", t.slug));
    list.append(li);
  });
  if (current.matches.length) input.setAttribute("aria-activedescendant", "rel-picker-o" + current.active);
  else input.removeAttribute("aria-activedescendant");
  var shown = current.matches.length;
  count.textContent = !all.length ? "No matching tasks" :
    all.length > shown ? "Showing " + shown + " of " + all.length + " matches" :
    all.length + (all.length === 1 ? " match" : " matches");
  var a = list.querySelector('[aria-selected="true"]');
  if (a && a.scrollIntoView) a.scrollIntoView({ block: "nearest" });
}

function pick(i) {
  var t = current && current.matches[i];
  if (!t) return;
  var cb = current.onPick;
  closePicker(true);
  cb(t);
}

// Open under `after` (an element in the sheet): `text` labels the search
// box, source() lists the tasks to offer, onPick(task) gets the choice.
export function openPicker(after, opener, text, source, onPick) {
  if (!box) build();
  current = { source: source, onPick: onPick, opener: opener, matches: [], active: 0 };
  label.textContent = text;
  input.value = "";
  after.after(box);
  box.hidden = false;
  draw();
  input.focus();
}

// focusBack: return focus to the button that opened it.
export function closePicker(focusBack) {
  if (!box || box.hidden) return;
  var opener = current && current.opener;
  box.hidden = true;
  current = null;
  list.textContent = "";
  if (focusBack && opener && opener.isConnected) opener.focus();
}

export function pickerOpen() { return !!current; }

// After a re-render: refresh the matches, keeping the query and highlight.
export function refreshPicker() { if (current && !box.hidden) draw(); }

feature({ name: "relation-picker", order: 271 });
