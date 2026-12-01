// PM local board: sub-tasks and links between tasks (pmtool/relations.py).
// Cards: a parent shows "3 of 5 done" with a small bar, a sub-task a "Part
// of <parent>" line that opens the parent, a duplicate "Duplicate of <x>"
// (added after each board render, so board.js builds cards as before).
// The detail sheet gets Parent, Sub-tasks, Duplicate of / Duplicates and
// Related lists under "Depends on" / "Blocks" (deps.js calls
// ui.renderRelations), each with add and remove controls; adding opens a
// task picker (relation-picker.js). Writes go to /api/relations/...
import {
  $, api, boardEl, el, enc, errorText, eventKind, feature, findTask, refresh, showNotice, state, ui
} from "/core.js";
import { item } from "/deps.js";
import { announce } from "/keys.js";
import { openCreateWith } from "/create.js";
import { closePicker, openPicker, refreshPicker } from "/relation-picker.js";

function bySlug(project, slug) {
  for (var i = 0; i < state.tasks.length; i++) {
    var x = state.tasks[i];
    if (x.project === project && x.slug === slug) return x;
  }
  return null;
}

function name(t) { return t ? (t.title || t.slug) : ""; }
function nameOf(project, slug) { return name(bySlug(project, slug)) || slug; }

// t's sub-tasks [{slug, title, status}], with the statuses of loaded tasks
// (fresher than the server's list after a single-task refetch) and loaded
// tasks that name t as their parent.
export function childrenOf(t) {
  var out = [], seen = {};
  (t.children || []).forEach(function (c) {
    var x = bySlug(t.project, c.slug);
    if (x && x.parent !== t.slug) return; // moved since
    seen[c.slug] = true;
    out.push(x ? { slug: x.slug, title: x.title, status: x.status } : c);
  });
  state.tasks.forEach(function (x) {
    if (x.project === t.project && x.parent === t.slug && !seen[x.slug]) {
      out.push({ slug: x.slug, title: x.title, status: x.status });
    }
  });
  return out;
}

export function progressOf(t) {
  var kids = childrenOf(t);
  if (!kids.length) return null;
  return { done: kids.filter(function (c) { return c.status === "done"; }).length, total: kids.length };
}

function progressText(p) { return p.done + " of " + p.total + " done"; }

function bar(p) {
  var b = el("span", "rel-bar");
  b.setAttribute("aria-hidden", "true");
  var fill = el("span", "rel-bar-fill");
  fill.style.width = (p.total ? 100 * p.done / p.total : 0) + "%";
  b.append(fill);
  return b;
}

// ------------------------------------------------------------ cards

function cardKey(t) {
  var p = progressOf(t);
  return JSON.stringify([t.parent ? nameOf(t.project, t.parent) : null, p, t.duplicate_of || null]);
}

function cardLine(t) {
  var p = progressOf(t);
  if (!p && !t.parent && !t.duplicate_of) return null;
  var line = el("div", "rel-line");
  if (p) {
    var prog = el("span", "rel-progress");
    prog.append(el("span", null, progressText(p)), bar(p));
    prog.title = progressText(p) + " (sub-tasks)";
    line.append(prog);
  }
  if (t.parent) {
    var parent = bySlug(t.project, t.parent);
    var b = el("button", "rel-parent-link", "Part of " + (name(parent) || t.parent));
    b.type = "button";
    b.tabIndex = -1; // keyboard: the sheet's Parent list (the card keeps one tab stop)
    if (parent) b.addEventListener("click", function () { ui.openDetail(parent.id, b); });
    else b.disabled = true;
    line.append(b);
  }
  if (t.duplicate_of) line.append(el("span", "rel-dup", "Duplicate of " + nameOf(t.project, t.duplicate_of)));
  return line;
}

function cardLabel(t) {
  var bits = [], p = progressOf(t);
  if (p) bits.push(progressText(p) + " sub-tasks");
  if (t.parent) bits.push("part of " + nameOf(t.project, t.parent));
  if (t.duplicate_of) bits.push("duplicate of " + nameOf(t.project, t.duplicate_of));
  return bits.length ? ", " + bits.join(", ") : "";
}

// A done duplicate's note is pm's own "Duplicate of <slug>"; the relation
// line already says it (with the title), so the card says it once.
function hideRepeatedNote(c, t) {
  var note = c.querySelector(":scope > .note");
  if (note) note.hidden = !!t.duplicate_of && note.textContent.trim() === "Duplicate of " + t.duplicate_of;
}

// After each board render: (re)decorate the cards whose relations changed.
function renderCards() {
  boardEl.querySelectorAll(".card").forEach(function (c) {
    var t = findTask(c.dataset.id);
    if (!t) return;
    hideRepeatedNote(c, t);
    var key = cardKey(t);
    if (c.dataset.rel === key && (c.querySelector(".rel-line") || key === "[null,null,null]")) return;
    c.dataset.rel = key;
    var old = c.querySelector(".rel-line");
    if (old) old.remove();
    var line = cardLine(t);
    if (line) c.insertBefore(line, c.querySelector(".meta"));
    var title = c.querySelector(".card-title");
    var desc = title && $(title.getAttribute("aria-describedby"));
    if (desc) {
      var span = desc.querySelector(".rel-desc");
      if (!span) { span = el("span", "rel-desc"); desc.append(span); }
      span.textContent = cardLabel(t);
    }
  });
}

// ------------------------------------------------------------ sheet

var S = {};       // the section's elements, built in bind()
var shownId = null;

function heading(id, text) {
  var h = el("h3", null, text);
  h.id = id;
  return h;
}

function list(id, labelledBy) {
  var ul = el("ul", "dep-list rel-list");
  ul.id = id;
  ul.setAttribute("aria-labelledby", labelledBy);
  return ul;
}

function button(text, onClick) {
  var b = el("button", "rel-add", text);
  b.type = "button";
  b.addEventListener("click", function () { onClick(b); });
  return b;
}

function buildSection() {
  var sec = el("section", "deps rel");
  sec.id = "detail-rel";
  S.parentH = heading("rel-parent-h", "Parent");
  S.parent = list("rel-parent", "rel-parent-h");
  S.parentRow = el("div", "row rel-actions");
  S.setParent = button("Set parent", function (b) { pick("parent", b); });
  S.parentNote = el("span", "muted small");
  S.parentRow.append(S.setParent, S.parentNote);

  S.kidsH = heading("rel-children-h", "Sub-tasks");
  S.progress = el("p", "rel-progress rel-sheet-progress");
  S.kids = list("rel-children", "rel-children-h");
  S.kidsRow = el("div", "row rel-actions");
  S.addKid = button("Add existing task", function (b) { pick("child", b); });
  S.newKid = button("New sub-task", newChild);
  S.kidsNote = el("span", "muted small");
  S.kidsRow.append(S.addKid, S.newKid, S.kidsNote);

  S.dupH = heading("rel-dup-h", "Duplicate of");
  S.dup = list("rel-dup", "rel-dup-h");
  S.dupRow = el("div", "row rel-actions");
  S.markDup = button("Mark as duplicate", function (b) { pick("duplicate", b); });
  S.dupRow.append(S.markDup, el("span", "muted small", "Moves it to Done; its detail is kept."));
  S.dupsH = heading("rel-dups-h", "Duplicates");
  S.dups = list("rel-dups", "rel-dups-h");

  S.relH = heading("rel-related-h", "Related");
  S.rel = list("rel-related", "rel-related-h");
  S.relRow = el("div", "row rel-actions");
  S.addRel = button("Add related task", function (b) { pick("related", b); });
  S.relRow.append(S.addRel);

  S.error = el("div", "error rel-error");
  S.error.setAttribute("role", "alert");
  S.error.hidden = true;
  sec.append(S.parentH, S.parent, S.parentRow, S.kidsH, S.progress, S.kids, S.kidsRow,
             S.dupH, S.dup, S.dupRow, S.dupsH, S.dups, S.relH, S.rel, S.relRow, S.error);
  var deps = document.querySelector("#detail section.deps");
  if (deps) deps.after(sec);
  S.sec = sec;
}

// One entry: deps.js's link (status chip, title, slug) plus a Remove button.
function entry(t, slug, open, removeLabel, onRemove) {
  var li = item(bySlug(t.project, slug), slug, open);
  li.classList.add("rel-item");
  var link = li.querySelector(".dep-link");
  if (link) link.dataset.key = "open:" + slug;
  var rm = el("button", "rel-remove", "Remove");
  rm.type = "button";
  rm.dataset.key = "rm:" + slug;
  rm.setAttribute("aria-label", removeLabel.replace("%s", nameOf(t.project, slug)));
  rm.addEventListener("click", function () { onRemove(slug, rm); });
  li.append(rm);
  return li;
}

// Rebuild a list, keeping keyboard focus on the same entry (by data-key).
function fill(ul, entries, empty) {
  var a = document.activeElement;
  var key = a && ul.contains(a) ? a.dataset.key : null;
  ul.textContent = "";
  if (!entries.length) ul.append(el("li", "muted", empty || "None"));
  entries.forEach(function (e) { ul.append(e); });
  var again = key && ul.querySelector('[data-key="' + key.replace(/"/g, "") + '"]');
  if (again) again.focus();
  else if (key) focusFallback();
}

// Focus left the sheet (its control went away): the first add button shown.
function focusFallback() {
  var adds = S.sec.querySelectorAll(".rel-add");
  for (var i = 0; i < adds.length; i++) if (adds[i].offsetParent) { adds[i].focus(); return; }
  $("detail-title").focus();
}

export function renderRelations(t, open) {
  if (!S.sec) return;
  if (shownId !== t.id) { closePicker(false); showError(null); shownId = t.id; }
  S.open = open;
  var kids = childrenOf(t), p = progressOf(t);
  var hasKids = kids.length > 0;

  fill(S.parent, t.parent ? [entry(t, t.parent, open, "Remove %s as the parent", function (slug, b) {
    write(b, "POST", parentPath(t.slug), { parent: "" }, "No longer a sub-task of " + nameOf(t.project, slug));
  })] : []);
  S.setParent.hidden = hasKids;
  S.setParent.textContent = t.parent ? "Change parent" : "Set parent";
  S.parentNote.textContent = hasKids ? "It has sub-tasks, so it can't be a sub-task." : "";

  S.progress.hidden = !p;
  S.progress.textContent = "";
  if (p) S.progress.append(el("span", null, progressText(p)), bar(p));
  fill(S.kids, kids.map(function (c) {
    return entry(t, c.slug, open, "Remove %s from the sub-tasks", function (slug, b) {
      write(b, "POST", parentPath(slug), { parent: "" }, nameOf(t.project, slug) + " is no longer a sub-task");
    });
  }));
  S.addKid.hidden = S.newKid.hidden = !!t.parent;
  S.kidsNote.textContent = t.parent ? "A sub-task can't have sub-tasks." : "";

  fill(S.dup, t.duplicate_of ? [entry(t, t.duplicate_of, open, "%s: remove the duplicate mark", function (slug, b) {
    write(b, "DELETE", linkPath(t.slug, slug, "duplicate"), undefined,
          "No longer a duplicate; it stays " + (t.status === "done" ? "in Done" : "where it is"));
  })] : []);
  S.dupRow.hidden = !!t.duplicate_of;
  var dups = t.duplicates || [];
  S.dupsH.hidden = S.dups.hidden = !dups.length;
  fill(S.dups, dups.map(function (slug) {
    return entry(t, slug, open, "%s is not a duplicate of this task", function (s, b) {
      write(b, "DELETE", linkPath(s, t.slug, "duplicate"), undefined, nameOf(t.project, s) + " is no longer a duplicate");
    });
  }));

  fill(S.rel, (t.related || []).map(function (slug) {
    return entry(t, slug, open, "Remove the link to %s", function (s, b) {
      write(b, "DELETE", linkPath(t.slug, s, "related"), undefined, "Unlinked " + nameOf(t.project, s));
    });
  }));
  refreshPicker();
}

function sheetTask() { return state.openId ? findTask(state.openId) : null; }

function base(t) { return "/api/relations/" + enc(t.project) + "/"; }
function parentPath(slug) { var t = sheetTask(); return base(t) + enc(slug) + "/parent"; }
function linkPath(a, b, kind) { var t = sheetTask(); return base(t) + enc(a) + "/" + enc(b) + "?kind=" + kind; }

// The candidates each picker offers (the server checks the rules again).
var MODES = {
  parent: ["Find the parent task", function (t, x) { return !x.parent && x.slug !== t.parent; },
           function (t, x, b) { write(b, "POST", parentPath(t.slug), { parent: x.slug }, "Now a sub-task of " + name(x)); }],
  child: ["Find a task to add as a sub-task", function (t, x) {
            return x.parent !== t.slug && x.slug !== t.parent && !childrenOf(x).length;
          }, function (t, x, b) { write(b, "POST", parentPath(x.slug), { parent: t.slug }, name(x) + " is now a sub-task"); }],
  duplicate: ["Find the task this one duplicates", function (t, x) { return !x.duplicate_of; },
              function (t, x, b) { markDuplicate(t, x, b, false); }],
  related: ["Find a related task", function (t, x) { return (t.related || []).indexOf(x.slug) === -1; },
            function (t, x, b) { write(b, "POST", base(t) + enc(t.slug), { kind: "related", other: x.slug }, "Linked " + name(x)); }]
};

function pick(mode, b) {
  var m = MODES[mode];
  showError(null);
  openPicker(b.parentNode, b, m[0], function () {
    var t = sheetTask();
    if (!t) return [];
    return state.tasks.filter(function (x) { return x.project === t.project && x.id !== t.id && m[1](t, x); });
  }, function (x) {
    var t = sheetTask();
    if (t) m[2](t, x, b);
  });
}

function markDuplicate(t, x, b, force) {
  write(b, "POST", base(t) + enc(t.slug), { kind: "duplicate", other: x.slug, force: force },
        "Marked as a duplicate of " + name(x) + " and moved to Done", function (err) {
    if (err.status !== 409) return false;
    showError(err.message, "Mark anyway", function (again) { markDuplicate(t, x, again, true); });
    return true;
  });
}

function newChild() {
  var t = sheetTask();
  if (!t) return;
  var card = boardEl.querySelector('.card-title[data-id="' + t.id.replace(/"/g, "") + '"]');
  ui.closeDetail();
  openCreateWith({ parent: t.slug, project: t.project }, card);
  var intro = $("create-intro"), note = $("create-parent-note");
  if (!note && intro) {
    note = el("p", "small rel-create-note");
    note.id = "create-parent-note";
    intro.after(note);
    $("create").addEventListener("close", function () { note.hidden = true; });
  }
  if (note) { note.hidden = false; note.textContent = "Sub-task of “" + name(t) + "”"; }
}

function showError(msg, retryText, retry) {
  S.error.textContent = "";
  S.error.hidden = !msg;
  if (!msg) return;
  S.error.append(el("span", null, msg));
  if (retry) {
    var again = el("button", null, retryText);
    again.type = "button";
    again.addEventListener("click", function () { retry(again); });
    S.error.append(" ", again);
  }
}

// A write, then a full refresh (it changes two tasks); onFail(err) may
// handle the error itself by returning true.
function write(b, method, path, body, done, onFail) {
  showError(null);
  var id = state.openId;
  return api(method, path, body).then(function () {
    announce(done);
    return refresh();
  }).then(function () {
    var a = document.activeElement;
    if (state.openId === id && (!a || a === document.body || !a.offsetParent)) focusFallback();
  }, function (err) {
    if (onFail && onFail(err)) return;
    showError(err.message);
    showNotice(errorText("Couldn't change the links: ", err));
  });
}

// ------------------------------------------------------------ events

function other(ev, d) { return nameOf(ev.project, d.other); }

// task: true: each changes only the task it is logged on (a relation is
// logged on both tasks; a parent's sub-task list comes from its sub-tasks).
eventKind("parent_set", { task: true, sentence: function (d, T, ev) {
  if (d.parent) return ["Made ", T, " a sub-task of " + nameOf(ev.project, d.parent)];
  if (d.reason === "parent dropped") return [T, " is no longer a sub-task: its parent " + d.old + " was deleted"];
  if (d.reason === "parent marked duplicate") return [T, " is no longer a sub-task: its parent " + nameOf(ev.project, d.old) + " was marked a duplicate of " + nameOf(ev.project, d.other)];
  return [T, " is no longer a sub-task of " + nameOf(ev.project, d.old)];
} });
eventKind("relation_add", { task: true, sentence: function (d, T, ev) {
  if (d.kind !== "duplicate") return ["Linked ", T, " to " + other(ev, d) + " as related"];
  return d.role === "original" ? [T, " has a duplicate: " + other(ev, d)]
                               : ["Marked ", T, " a duplicate of " + other(ev, d)];
} });
eventKind("relation_remove", { task: true, sentence: function (d, T, ev) {
  if (d.kind !== "duplicate") return ["Unlinked ", T, " from " + other(ev, d)];
  return d.role === "original" ? [T, " no longer has the duplicate " + other(ev, d)]
                               : [T, " is no longer a duplicate of " + other(ev, d)];
} });

feature({ name: "relations", order: 270, bind: buildSection, render: renderCards,
          ui: { renderRelations: renderRelations } });
