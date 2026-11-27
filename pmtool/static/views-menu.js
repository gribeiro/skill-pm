// PM local board: the Views menu (views.js holds the views).
//   - a menu button at the start of the filter row names the current view
//     ("All tasks" when none) and says when it is modified; next to it,
//     "Update view" and "Save as new" while it is;
//   - the menu (V): the built-in views, the saved ones (each with a star,
//     favourites.js), "Save current view…" (a name box in the menu) and
//     "Manage views" (rename, move up or down with Alt+arrows, delete with
//     an inline confirm). Up/Down move between rows, Esc goes back or closes;
//   - command-menu entries: "View: <name>" for each view, "Save current
//     view", "Update view".
// The popup lives outside the board, so polls don't touch it; while it
// shows the list it follows changes from elsewhere and keeps focus.
import { $, el, errorText, feature, state, ui } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce, typing } from "/keys.js";
import {
  allViews, applyView, canSave, currentView, deleteView, isModified, moveView, nameProblem,
  onViewsChange, renameView, saveAs, savedViews, updateCurrent
} from "/views.js";

var btn, nameEl, modEl, updBtn, newBtn, pop, open = false, mode = "list", sig = "";
var editing = null, confirming = null; // view ids in Manage
var starHook = null; // favourites.js: {star(view) -> node}

export function viewStars(hook) { starHook = hook; }

// ------------------------------------------------------------ the button

function sync() {
  if (!btn) return;
  var v = currentView(), mod = isModified();
  if (nameEl.textContent !== v.name) nameEl.textContent = v.name;
  modEl.hidden = !mod;
  btn.setAttribute("aria-label", "View: " + v.name + (mod ? ", modified" : ""));
  btn.classList.toggle("is-mod", mod);
  updBtn.hidden = !mod || v.builtin || !canSave();
  newBtn.hidden = !mod || !canSave();
  if (open && mode === "list") fillList(false);
  else if (open && mode === "manage" && !editing && !confirming) fillManage(false);
}

// ------------------------------------------------------------ the popup

function button(cls, text, label) {
  var b = el("button", cls, text);
  b.type = "button";
  if (label) b.setAttribute("aria-label", label);
  return b;
}

function head(text) { return el("h2", "views-head", text); }

function keep(fn) {
  var a = document.activeElement, key = a && pop.contains(a) ? a.dataset.key : null;
  fn();
  var n = key ? pop.querySelector('[data-key="' + key + '"]') : null;
  if (n) n.focus({ preventScroll: true });
  else if (key || document.activeElement === document.body) focusFirst();
}

function listSig() {
  return mode + "|" + state.project + "|" + currentView().id + "|" + isModified() + "|" +
    allViews().map(function (v) { return v.id + ":" + v.name; }).join("/") + "|" + (starHook ? starHook.sig() : "");
}

function itemFor(v) {
  var li = el("li", "views-row"), b = button("views-item");
  var cur = currentView().id === v.id;
  b.dataset.key = "v:" + v.id;
  b.dataset.view = String(v.id);
  var check = el("span", "views-check", cur ? "✓" : "");
  check.setAttribute("aria-hidden", "true");
  b.append(check, el("span", "views-label", v.name));
  if (cur) b.setAttribute("aria-current", "true");
  li.append(b);
  if (!v.builtin && starHook) li.append(starHook.star(v));
  return li;
}

function fillList(force) {
  var s = listSig();
  if (!force && s === sig) return;
  sig = s;
  keep(function () {
    var ul1 = el("ul", "views-list"), ul2 = el("ul", "views-list"), saved = savedViews();
    ul1.setAttribute("aria-label", "Built-in views");
    ul2.setAttribute("aria-label", "Saved views");
    allViews().filter(function (v) { return v.builtin; }).forEach(function (v) { ul1.append(itemFor(v)); });
    saved.forEach(function (v) { ul2.append(itemFor(v)); });
    var nodes = [head("Views"), ul1, el("h3", "views-sub", "Saved")];
    if (saved.length) nodes.push(ul2);
    else nodes.push(el("p", "views-none", canSave() ? "No saved views yet." : "Pick a project to save views."));
    if (canSave()) {
      var acts = el("div", "views-acts"), save = button("views-act", "Save current view…");
      save.dataset.key = "a:save";
      save.addEventListener("click", function () { show("save"); });
      // Update view: also here, for a search row too narrow for its link
      // (css/620-leftovers-s13.css hides the links below 1440 px).
      if (!currentView().builtin && isModified()) {
        var upd = button("views-act", "Update view");
        upd.dataset.key = "a:update";
        upd.addEventListener("click", function () { close(true); doUpdate(); });
        acts.append(upd);
      }
      acts.append(save);
      if (saved.length) {
        var man = button("views-act", "Manage views");
        man.dataset.key = "a:manage";
        man.addEventListener("click", function () { show("manage"); });
        acts.append(man);
      }
      nodes.push(acts);
    }
    pop.replaceChildren.apply(pop, nodes);
  });
}

function fillSave() {
  var form = el("form", "views-form"), id = "views-name", lab = el("label", "views-field");
  var input = el("input"), err = el("p", "field-error views-err");
  input.id = id;
  input.type = "text";
  input.maxLength = 64;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.setAttribute("aria-describedby", "views-err");
  err.id = "views-err";
  err.hidden = true;
  lab.append(el("span", null, "Name"), input);
  var row = el("div", "views-acts"), ok = button("primary", "Save view"), no = button(null, "Cancel");
  ok.type = "submit";
  no.addEventListener("click", function () { show("list"); });
  row.append(no, ok); // primary last
  form.append(lab, err, row);
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var bad = nameProblem(input.value);
    if (bad) return fail(err, input, bad);
    ok.disabled = true;
    saveAs(input.value).then(function (v) {
      close(true);
      announce("Saved view " + v.name);
    }, function (x) { ok.disabled = false; fail(err, input, x.message); });
  });
  pop.replaceChildren(head("Save current view"), form);
  input.focus();
}

function fail(err, input, text) {
  err.textContent = text;
  err.hidden = false;
  input.setAttribute("aria-invalid", "true");
  input.focus();
  announce(text);
}

function fillManage(force) {
  var s = listSig() + "|" + editing + "|" + confirming;
  if (!force && s === sig) return;
  sig = s;
  keep(function () {
    var ul = el("ul", "views-list views-manage"), saved = savedViews();
    ul.setAttribute("aria-label", "Saved views");
    saved.forEach(function (v, i) { ul.append(manageRow(v, i, saved.length)); });
    var done = button("views-act", "Done");
    done.dataset.key = "a:done";
    done.addEventListener("click", function () { show("list"); });
    var tip = el("p", "views-none", "Alt+Up and Alt+Down move the focused view.");
    pop.replaceChildren(head("Manage views"), saved.length ? ul : el("p", "views-none", "No saved views."), tip, done);
  });
}

function manageRow(v, i, n) {
  var li = el("li", "views-row views-mrow");
  li.dataset.view = String(v.id);
  if (confirming === v.id) {
    var yes = button("danger", "Delete"), no = button(null, "Cancel");
    yes.dataset.key = "y:" + v.id;
    no.dataset.key = "n:" + v.id;
    yes.addEventListener("click", function () {
      deleteView(v.id).then(function () { confirming = null; fillManage(true); focusFirst(); announce("Deleted view " + v.name); },
                            function (x) { announce(errorText("Couldn't delete the view: ", x)); });
    });
    no.addEventListener("click", function () { confirming = null; fillManage(true); focusKey("d:" + v.id); });
    li.append(el("span", "views-label", "Delete “" + v.name + "”?"), no, yes);
    return li;
  }
  if (editing === v.id) {
    var form = el("form", "views-rename"), input = el("input"), err = el("p", "field-error views-err");
    input.value = v.name;
    input.maxLength = 64;
    input.setAttribute("aria-label", "New name for " + v.name);
    input.dataset.key = "e:" + v.id;
    err.hidden = true;
    form.append(input, button(null, "Rename"), err);
    form.querySelector("button").type = "submit";
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var bad = nameProblem(input.value, v.id);
      if (bad) return fail(err, input, bad);
      renameView(v.id, input.value).then(function (nv) {
        editing = null; fillManage(true); focusKey("r:" + v.id); announce("Renamed to " + nv.name);
      }, function (x) { fail(err, input, x.message); });
    });
    input.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      e.preventDefault(); e.stopPropagation();
      editing = null; fillManage(true); focusKey("r:" + v.id);
    });
    li.append(form);
    setTimeout(function () { input.focus(); input.select(); }, 0);
    return li;
  }
  var ren = button("views-mini", "Rename", "Rename " + v.name);
  var up = button("views-mini", "↑", "Move " + v.name + " up"), down = button("views-mini", "↓", "Move " + v.name + " down");
  var del = button("views-mini", "Delete", "Delete " + v.name);
  ren.dataset.key = "r:" + v.id; up.dataset.key = "u:" + v.id; down.dataset.key = "w:" + v.id; del.dataset.key = "d:" + v.id;
  up.disabled = i === 0;
  down.disabled = i === n - 1;
  ren.addEventListener("click", function () { editing = v.id; confirming = null; fillManage(true); });
  up.addEventListener("click", function () { move(v, -1, "u:"); });
  down.addEventListener("click", function () { move(v, 1, "w:"); });
  del.addEventListener("click", function () { confirming = v.id; editing = null; fillManage(true); focusKey("n:" + v.id); });
  li.append(el("span", "views-label", v.name), ren, up, down, del);
  return li;
}

function move(v, delta, keyPrefix) {
  var p = moveView(v.id, delta);
  fillManage(true);
  var k = keyPrefix + v.id, n = pop.querySelector('[data-key="' + k + '"]');
  focusKey(n && !n.disabled ? k : "r:" + v.id);
  p.then(function (ok) { if (ok) announce("Moved " + v.name + (delta < 0 ? " up" : " down")); },
         function (x) { announce(errorText("Couldn't move the view: ", x)); });
}

function focusKey(k) {
  var n = pop.querySelector('[data-key="' + k + '"]');
  if (n) n.focus({ preventScroll: true });
}

function focusFirst() {
  var n = pop.querySelector(".views-item[aria-current]") || pop.querySelector(".views-item, input, button:not(:disabled)");
  if (n) n.focus({ preventScroll: true });
}

function show(m) {
  mode = m;
  editing = confirming = null;
  sig = "";
  if (m === "save") fillSave();
  else if (m === "manage") { fillManage(true); focusFirst(); }
  else { fillList(true); focusFirst(); }
  place();
}

// The button, or the Simple view button while Simple view hides it
// (simple-view.js's anchorFor(btn)).
function anchor() { return ui.anchorFor ? ui.anchorFor(btn) : btn; }

function place() {
  if (!open) return;
  var at = anchor(), r = at ? at.getBoundingClientRect() : null, pad = 8, w = pop.offsetWidth, h = pop.offsetHeight;
  var left = r ? Math.min(r.left, window.innerWidth - w - pad) : pad, top = r ? r.bottom + 4 : 64;
  if (top + h > window.innerHeight - pad) top = Math.max(pad, window.innerHeight - h - pad);
  pop.style.left = Math.max(pad, left) + "px";
  pop.style.top = top + "px";
}

export function openViews(m) {
  if (open && !m) { close(true); return; }
  open = true;
  pop.hidden = false;
  btn.setAttribute("aria-expanded", "true");
  show(m || "list");
}

function close(refocus) {
  if (!open) return;
  open = false;
  pop.hidden = true;
  pop.replaceChildren();
  btn.setAttribute("aria-expanded", "false");
  var to = refocus && anchor();
  if (to) to.focus({ preventScroll: true });
}

function onPopKey(e) {
  var k = e.key;
  if (k === "Escape") {
    e.preventDefault(); e.stopPropagation();
    if (mode === "manage" && confirming) { var c = confirming; confirming = null; fillManage(true); focusKey("d:" + c); }
    else if (mode !== "list") show("list");
    else close(true);
    return;
  }
  if (e.altKey && (k === "ArrowUp" || k === "ArrowDown") && mode === "manage") {
    var row = e.target.closest ? e.target.closest(".views-mrow") : null;
    var v = row && savedViews().filter(function (x) { return String(x.id) === row.dataset.view; })[0];
    if (v && !editing) { e.preventDefault(); move(v, k === "ArrowUp" ? -1 : 1, e.target.dataset.key ? e.target.dataset.key.slice(0, 2) : "r:"); }
    return;
  }
  if (mode !== "list" || e.altKey || e.ctrlKey || e.metaKey) return;
  var items = Array.prototype.slice.call(pop.querySelectorAll(".views-item, .views-act"));
  var i = items.indexOf(document.activeElement);
  var j = k === "ArrowDown" ? i + 1 : k === "ArrowUp" ? i - 1 : k === "Home" ? 0 : k === "End" ? items.length - 1 : null;
  if (j === null || !items.length) return;
  e.preventDefault();
  items[(j + items.length) % items.length].focus();
}

function build() {
  pop = el("div", "move-menu views-pop");
  pop.id = "views-pop";
  pop.hidden = true;
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Views");
  document.body.append(pop);
  pop.addEventListener("keydown", onPopKey);
  pop.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".views-item") : null;
    if (!b) return;
    var v = allViews().filter(function (x) { return String(x.id) === b.dataset.view; })[0];
    close(true);
    applyView(v);
  });
  pop.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !pop.contains(to) && to !== btn) close(false);
  });
  document.addEventListener("pointerdown", function (e) {
    if (open && !pop.contains(e.target) && !btn.contains(e.target)) close(false);
  }, true);
  window.addEventListener("resize", place);
}

// ------------------------------------------------------------ commands, keys

function onBoard() { return state.view === "board" && !$("filter-row").hidden; }

registerCommand(function () {
  if (!onBoard()) return [];
  var cur = currentView(), out = allViews().map(function (v) {
    return { id: "view:" + v.id, title: "View: " + v.name, group: "Views", keywords: "saved view filter switch",
             hint: v.id === cur.id ? "current" : "", run: function () { applyView(v); } };
  });
  if (canSave()) {
    out.push({ id: "view:save", title: "Save current view", group: "Views", keywords: "save view new",
               run: function () { openViews("save"); } });
  }
  if (canSave() && !cur.builtin && isModified()) {
    out.push({ id: "view:update", title: "Update view " + cur.name, group: "Views", keywords: "save view",
               run: doUpdate });
  }
  return out;
});

function doUpdate() {
  updateCurrent().then(function (v) { announce("Updated view " + v.name); },
                       function (x) { announce(errorText("Couldn't update the view: ", x)); });
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (e.key !== "v" && e.key !== "V") return;
  if (typing(e.target) || typing(document.activeElement) || !onBoard()) return;
  if (document.querySelector("dialog[open]") || (pop && pop.contains(e.target))) return;
  e.preventDefault();
  openViews();
}

function bindViewsMenu() {
  var row = $("filter-row"), wrap = el("div", "views-ctl");
  btn = button("views-btn");
  btn.id = "views-btn";
  btn.setAttribute("aria-haspopup", "dialog");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "views-pop");
  btn.setAttribute("aria-keyshortcuts", "V");
  btn.title = "Views (V)";
  nameEl = el("span", "views-name", "All tasks");
  modEl = el("span", "views-mod", "modified");
  modEl.hidden = true;
  var chev = el("span", "views-chev", "▾");
  chev.setAttribute("aria-hidden", "true");
  btn.append(nameEl, modEl, chev);
  btn.addEventListener("click", function () { openViews(); });
  updBtn = button("link views-update", "Update view");
  updBtn.hidden = true;
  updBtn.addEventListener("click", doUpdate);
  newBtn = button("link views-new", "Save as new");
  newBtn.hidden = true;
  newBtn.addEventListener("click", function () { openViews("save"); });
  wrap.append(btn, updBtn, newBtn);
  row.prepend(wrap);
  build();
  onViewsChange(sync);
  document.addEventListener("keydown", onKey);
}

feature({ name: "views-menu", order: 301, bind: bindViewsMenu });
