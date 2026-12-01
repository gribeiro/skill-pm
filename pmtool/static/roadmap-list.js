// PM local board: the Roadmap's goals (roadmap.js draws the page), one
// ordered sequence of future sprints in three groups:
//   - Planned: the active and planned sprints (the board's sprints, in
//     their order), each with the roadmap goal it came from, if any, and
//     its tasks; read only here, "Open on the board" shows it there;
//   - Waiting for the PM to plan: the goals you approved;
//   - Proposed: the goals to review: Edit (in place), Remove (Undo puts it
//     back in its place), Approve, Approve all. "Add a goal" proposes one
//     yourself.
// Every goal that has not started moves, planned ones with their sprint:
// the grip, Alt+Up/Down and the Move menu (roadmap-move-rows.js,
// roadmap-move.js). When the sprints don't run in their numbers' order the
// Planned group says so, so "Sprint 25 before Sprint 21" reads as meant,
// and whether the PM has seen the new order (roadmap-pm-order.js).
// Goals planned into a closed (or deleted) sprint and removed goals are in
// two folded lists at the end; a removed one has Restore.
// Rows are kept by key and rebuilt only when what they show changed, and
// an open editor is never rebuilt, so a poll keeps focus and typed text.
import { el, errorText, feature, state } from "/core.js";
import { announce, typing } from "/keys.js";
import { say, undoable } from "/undo.js";
import { sprintLabel } from "/sprint-label.js";
import { current, findItem, items, who, write } from "/roadmap-data.js";
import { changes, goalForm } from "/roadmap-forms.js";
import { decorate, fixedReason, keyMove } from "/roadmap-move-rows.js";
import { bindMoves } from "/roadmap-move.js";
import { btn, foot, node, paintWaiting, plannedEntries, plannedRow, plural, pmLine, doneText, taskDone, text, whyLine } from "/roadmap-rows.js";
import { paintPmOrder } from "/roadmap-pm-order.js";

var GROUPS = [
  ["planned", "Planned", "Sprints the PM has planned, in the order they run. Move a goal to change when its sprint runs."],
  ["approved", "Waiting for the PM to plan", "You approved these. The PM marks each one seen, then plans it as a sprint with tasks."],
  ["proposed", "Proposed", "Review these: edit, reorder, remove or approve. Nothing is planned until you approve it."]
];
var sec, lists = {}, heads = {}, approveAll, addBtn, addForm, doneBox, removedBox;
var rows = {}, editors = {}, want = null, host = null, orderNote;

bindMoves({ repaint: function () { if (host) paint(host); },
            want: function (id, sel) { want = { id: id, sel: sel || ".rm-grip", fallback: '[data-id="' + id + '"] .rm-move' }; } });

function build() {
  sec = el("section", "rm-seq");
  sec.setAttribute("aria-labelledby", "rm-seq-h");
  // A heading for screen readers: the groups' own titles say it on screen.
  var h = el("h3", "rm-sr", "Future sprints");
  h.id = "rm-seq-h";
  sec.append(h);
  GROUPS.forEach(function (g) {
    var s = el("section", "rm-group");
    s.dataset.group = g[0];
    s.setAttribute("aria-labelledby", "rm-g-" + g[0]);
    var head = el("div", "rm-group-head"), t = el("h4", "rm-group-title", g[1]);
    t.id = "rm-g-" + g[0];
    t.tabIndex = -1;
    head.append(t);
    if (g[0] === "proposed") {
      approveAll = el("button", "rm-approve-all", "Approve all");
      approveAll.type = "button";
      approveAll.id = "rm-approve-all";
      approveAll.addEventListener("click", approveAllGoals);
      head.append(approveAll);
    }
    var ol = el("ol", "rm-list");
    s.append(head, el("p", "muted small rm-group-note", g[2]), ol);
    if (g[0] === "planned") {
      orderNote = el("p", "rm-order-note", "Sprints run in this order, not by number");
      orderNote.hidden = true;
      ol.before(orderNote);
    }
    lists[g[0]] = ol;
    heads[g[0]] = s;
    sec.append(s);
  });
  addBtn = el("button", "quiet rm-add", "+ Add a goal");
  addBtn.type = "button";
  addBtn.id = "rm-add";
  addBtn.addEventListener("click", function () { addForm.hidden = false; addBtn.hidden = true; addForm.first.focus(); });
  addForm = goalForm({ item: null, label: "Add goal", onSave: addGoal, onCancel: closeAdd });
  addForm.classList.add("rm-add-form");
  addForm.hidden = true;
  heads.proposed.append(addBtn, addForm);
  doneBox = folded("rm-done");
  removedBox = folded("rm-removed");
  sec.append(doneBox, removedBox);
  sec.addEventListener("keydown", onKey);
}

function folded(cls) {
  var d = el("details", "rm-folded " + cls);
  d.append(el("summary"), el("ul", "rm-folded-list"));
  return d;
}

// ------------------------------------------------------------ rows

function goalRow(it, n) {
  var li = el("li", "rm-item is-" + it.state), card = el("div", "rm-card");
  li.dataset.key = "i:" + it.id;
  li.dataset.id = String(it.id);
  var head = el("div", "rm-card-head");
  head.append(el("span", "rm-title", it.title));
  var acts = el("div", "rm-acts");
  // Approved: has the PM seen it (pm roadmap ack)? The group's title says
  // it waits for the PM, so the card has no badge.
  card.append(head, text("rm-goal", it.goal), it.rationale ? whyLine(it.rationale) : "", pmLine(it), foot(it, null, acts));
  acts.append(btn("quiet rm-edit", "Edit", "Edit “" + it.title + "”", function () { openEditor(it.id); }),
              btn("quiet rm-remove", "Remove", "Remove “" + it.title + "”", function () { removeGoal(it.id); }),
              it.state === "proposed"
                ? btn("rm-approve", "Approve", "Approve “" + it.title + "”", function () { approve([it.id], true); })
                : btn("rm-unapprove", "Unapprove", "Unapprove “" + it.title + "”", function () { approve([it.id], false); }));
  li.append(node(n), card);
  return decorate(li, it, null);
}


// One row per key, rebuilt only when its signature changes; an open editor
// stays as it is.
function row(key, sig, make) {
  if (editors[key]) return editors[key].li;
  var r = rows[key];
  // A row holding a confirm or the position form stays as it is.
  if (r && (r.sig === sig || r.li.classList.contains("rm-hold"))) return r.li;
  var li = make();
  rows[key] = { sig: sig, li: li };
  return li;
}

// Put `nodes` in `ol` in order, moving as few as possible; focus and the
// caret come back if a move took them.
function place(ol, nodes) {
  var a = document.activeElement, caret = a && typeof a.selectionStart === "number" ? [a.selectionStart, a.selectionEnd] : null;
  nodes.forEach(function (n, i) { if (ol.children[i] !== n) ol.insertBefore(n, ol.children[i] || null); });
  while (ol.children.length > nodes.length) ol.lastChild.remove();
  if (a && a !== document.activeElement && a.isConnected) {
    a.focus({ preventScroll: true });
    if (caret) try { a.setSelectionRange(caret[0], caret[1]); } catch (e) { /* ignore */ }
  }
}

function paint(into) {
  if (!sec) build();
  host = into;
  if (sec.parentNode !== host) host.append(sec);
  var d = current();
  if (!d) return;
  var n = 0, live = {}, open = state.sprints.filter(function (s) { return s.status === "planned"; });
  var nextName = open.length ? open[0].name : null;
  orderNote.hidden = !outOfNumber(state.sprints);
  function keep(k) { live[k] = true; return k; }
  var planned = plannedEntries(d).map(function (e) {
    n++;
    return row(keep(e.key), JSON.stringify([n, e, taskDone(e.item, e.sprint), nextName]), function () {
      return decorate(plannedRow(e, n, nextName), e.item, e);
    });
  });
  var byGroup = { planned: planned };
  ["approved", "proposed"].forEach(function (g) {
    byGroup[g] = items(g).map(function (it) {
      n++;
      return row(keep("i:" + it.id), JSON.stringify([n, it]), function () { return goalRow(it, n); });
    });
  });
  GROUPS.forEach(function (g) {
    var k = g[0];
    place(lists[k], byGroup[k]);
    lists[k].start = k === "planned" ? 1 : k === "approved" ? planned.length + 1 : planned.length + byGroup.approved.length + 1;
    heads[k].hidden = !byGroup[k].length && k !== "proposed";
  });
  paintWaiting(heads.approved, items("approved"));
  paintPmOrder(heads.planned, d);  // has the PM seen the new run order?
  var np = byGroup.proposed.length;
  approveAll.hidden = np < 2;
  approveAll.textContent = "Approve all " + np;
  var note = heads.proposed.querySelector(".rm-group-note");
  note.textContent = np ? GROUPS[2][2] : "Nothing proposed yet. “Plan future sprints” asks the product owner for goals, or add one yourself.";
  Object.keys(rows).forEach(function (k) { if (!live[k]) delete rows[k]; });
  Object.keys(editors).forEach(function (k) { if (!live[k]) delete editors[k]; });
  paintFolded(doneBox, d.items.filter(function (i) { return i.state === "planned" && (i.sprint_status === "closed" || !i.sprint_status); }),
              "Done", function (i) { return sprintLabel(i.sprint) + (i.sprint_status ? ", closed" : ", deleted") + doneBit(i); });
  paintFolded(removedBox, items("removed"), "Removed", null);
  sec.hidden = !d.items.length && !planned.length && !d.vision;
  focusWanted();
}

// A done goal's tasks: ", 4/4 tasks done" (none: nothing).
function doneBit(i) {
  var c = i.sprint_status && taskDone(i, null);
  return c && c.total ? ", " + doneText(c) : "";
}

function paintFolded(box, list, label, note) {
  box.hidden = !list.length;
  var s = label + " (" + list.length + ")";
  if (box.firstChild.textContent !== s) box.firstChild.textContent = s;
  var ul = box.lastChild, sig = JSON.stringify(list);
  if (ul.dataset.sig === sig) return;
  ul.dataset.sig = sig;
  var had = document.activeElement && ul.contains(document.activeElement);
  ul.replaceChildren.apply(ul, list.map(function (i) {
    var li = el("li", "rm-folded-row");
    li.append(el("span", "rm-title", i.title), el("span", "muted small", note ? note(i) : "Proposed by " + who(i.proposed_by, true)));
    if (note && i.sprint_status === "closed") {
      li.title = fixedReason({ name: i.sprint, status: "closed" }, i);
      li.append(el("span", "rm-sr", li.title));
    }
    if (!note) li.append(btn("quiet rm-restore", "Restore", "Restore “" + i.title + "”", function () { restore(i.id, null); }));
    return li;
  }));
  if (had) box.firstChild.focus();
}

function focusWanted() {
  if (!want) return;
  var w = want, n = w.id ? sec.querySelector('[data-id="' + w.id + '"] ' + w.sel) : sec.querySelector(w.sel);
  if (!n && w.fallback) n = sec.querySelector(w.fallback);
  if (n) { want = null; n.focus({ preventScroll: !w.scroll }); }
}

// ------------------------------------------------------------ writes

function fail(what) {
  return function (err) { say(errorText("Couldn't " + what + ": ", err)); };
}

function approve(ids, yes) {
  var it = ids.length === 1 ? findItem(ids[0]) : null;
  want = { id: ids[0], sel: yes ? ".rm-unapprove" : ".rm-approve" };
  return write("POST", yes ? "/approve" : "/unapprove", { ids: ids }).then(function () {
    announce(it ? (yes ? "Approved “" + it.title + "”: waiting for the PM to plan" : "“" + it.title + "” is proposed again")
                : (yes ? "Approved " : "Unapproved ") + plural(ids.length, "goal"));
  }, fail(yes ? "approve" : "unapprove"));
}

export function approveAllGoals() {
  var ids = items("proposed").map(function (i) { return i.id; });
  if (!ids.length) return;
  want = { sel: "#rm-g-approved" };
  write("POST", "/approve", { ids: ids }).then(function () {
    undoable("Approved " + plural(ids.length, "goal") + ": waiting for the PM to plan", function () {
      return write("POST", "/unapprove", { ids: ids }).then(function () { say("Back to proposed: " + plural(ids.length, "goal")); },
                                                            fail("undo the approval"));
    });
  }, fail("approve the goals"));
}

function removeGoal(id) {
  var it = findItem(id);
  if (!it) return;
  var group = items(it.state), i = group.indexOf(group.filter(function (g) { return g.id === id; })[0]);
  var next = group[i + 1] || group[i - 1];
  want = next ? { id: next.id, sel: ".rm-remove" } : { sel: "#rm-g-" + it.state };
  write("DELETE", "/items/" + id).then(function () {
    undoable("Removed “" + it.title + "” from the roadmap", function () { return restore(id, it.position); });
  }, fail("remove the goal"));
}

// Back as proposed (last), then to `position` if given (Undo).
function restore(id, position) {
  want = { id: id, sel: ".rm-remove" };
  return write("POST", "/items/" + id + "/restore", {}).then(function (res) {
    var back = res && res.item;
    if (position && back && back.position !== position) return write("POST", "/items/" + id + "/move", { to: position });
  }).then(function () {
    var it = findItem(id);
    say("Restored “" + (it ? it.title : "#" + id) + "”");
  }, fail("restore the goal"));
}

// Alt+arrows anywhere on a goal, arrows on its grip (roadmap-move-rows.js).
function onKey(e) {
  if (e.defaultPrevented || e.isComposing) return;
  var li = e.target.closest && e.target.closest(".rm-item[data-id]");
  if (!li || editors["i:" + li.dataset.id] || (typing(e.target) && !e.altKey)) return;
  keyMove(e, li);
}

// True when the open sprints (active, then planned, in run order) aren't
// in their numbers' order ("Sprint 25" before "Sprint 21").
export function outOfNumber(sprints) {
  var last = -Infinity;
  return sprints.some(function (s) {
    if (s.status !== "planned" && s.status !== "active") return false;
    var m = /(\d+)\s*$/.exec(String(s.name));
    if (!m) return false;
    var x = Number(m[1]), back = x < last;
    last = Math.max(last, x);
    return back;
  });
}

// ------------------------------------------------------------ editing

function openEditor(id) {
  var it = findItem(id), key = "i:" + id;
  if (!it) return;
  var li = rows[key] ? rows[key].li : null;
  if (!li) return;
  var form = goalForm({ item: it, label: "Save", onCancel: function () { closeEditor(id, true); },
    onSave: function (v) {
      var cur = findItem(id) || it, c = changes(cur, v);
      if (!Object.keys(c).length) { closeEditor(id, true); return Promise.resolve(); }
      return write("POST", "/items/" + id, c).then(function () { announce("Saved “" + v.title + "”"); closeEditor(id, true); });
    } });
  form.setAttribute("aria-label", "Edit “" + it.title + "”");
  var card = li.querySelector(".rm-card");
  card.hidden = true;
  li.append(form);
  li.classList.add("is-editing");
  editors[key] = { li: li, form: form };
  form.first.focus();
  form.first.select();
}

function closeEditor(id, back) {
  var key = "i:" + id, ed = editors[key];
  if (!ed) return;
  delete editors[key];
  delete rows[key]; // rebuilt from the latest data
  if (back) want = { id: id, sel: ".rm-edit" };
  if (host) paint(host);
}

function addGoal(v) {
  return write("POST", "/items", v).then(function (res) {
    var it = res && res.item;
    announce("Added “" + v.title + "” at place " + (it ? it.position : "") + " (proposed by you)");
    addForm.fill(null);
    addForm.first.focus();
  });
}

function closeAdd() {
  addForm.fill(null);
  addForm.hidden = true;
  addBtn.hidden = false;
  addBtn.focus();
}

export function editingAny() { return Object.keys(editors).length > 0 || (addForm && !addForm.hidden); }

feature({ name: "roadmap-list", order: 801,
          ui: { paintRoadmapList: paint, approveAllRoadmap: approveAllGoals, roadmapEditing: editingAny } });
