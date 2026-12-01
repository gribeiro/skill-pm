// PM local board: New squad, on the Squads page (docs/squad-types.md "On
// the board"). A button in the page head and a command-menu entry open a
// dialog: the squad's name, its goal, its type (every type pm may use:
// its built-ins and your own you accepted, each with one line on what the
// squad does and how it delivers) and the paths it may change. "Define
// your own type" names the terminal commands; accepting a type is never a
// board action. Create posts to POST /api/projects/<name>/squads
// (pmtool/routes/squad_create.py, the function `pm squad add` uses): it
// creates the squad and nothing else, its lead is not started. Then the
// list is fetched again and focus goes to the new squad's row. A refusal
// shows under the field it is about. The dialog is built once and only
// its type list is redrawn (when it opens), so polls never touch what you
// typed; Cancel and Escape keep it for the next open.
// The words are squad-new-words.js's.
import { $, ALL, api, el, enc, errorText, feature, go, refresh, routeUrl, state } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";
import { command } from "/squad-lead-actions.js";
import { DEFAULT, check, createdText, nameNote, needsLine, parseScope, pickable, suggested, typeLine } from "/squad-new-words.js";

var dialog = null, f = null, openBtn = null, returnTo = null;
var built = null;          // the project the form holds a draft for
var types = null;          // the last types read: {types, waiting}
var picked = DEFAULT, scopeTyped = false, busy = false, seq = 0;

// ------------------------------------------------------------ building

function fieldBox(label, input, id, hint) {
  var box = el("div", "field sq-new-field"), l = el("label", null, label);
  l.htmlFor = id;
  input.id = id;
  box.append(l, input);
  var ids = [];
  if (hint) {
    var h = el("p", "sq-new-hint", hint);
    h.id = id + "-hint";
    box.append(h);
    ids.push(h.id);
  }
  var err = el("p", "field-error");
  err.id = id + "-err";
  err.hidden = true;
  box.append(err);
  ids.push(err.id);
  input.setAttribute("aria-describedby", ids.join(" "));
  return box;
}

function ownHelp() {
  var d = el("details", "sq-new-own"), s = el("summary", null, "Define your own type");
  s.id = "sq-new-own-sum";
  var ol = el("ol", "sq-new-steps"), li;
  li = el("li");
  li.append(el("span", null, "Copy a type to a file of your own; it prints the file's path:"), " ",
            command("pm squad type new NAME"));
  ol.append(li);
  li = el("li");
  li.append(el("span", null, "Edit it in any editor: what the lead does, what every worker is told, and when a task is done."));
  ol.append(li);
  li = el("li");
  li.append(el("span", null, "Accept it in a terminal, so squads may use it. Only you can; then it is listed here:"), " ",
            command("pm squad type accept NAME"));
  ol.append(li);
  d.append(s, el("p", "sq-new-hint", "A type is a short file, made and accepted in a terminal, not on the board " +
    "(docs/squad-types.md says what goes in it)."), ol);
  return d;
}

function build() {
  dialog = el("dialog", "sq-new-dialog");
  dialog.id = "sq-new";
  dialog.setAttribute("aria-labelledby", "sq-new-h");
  var sheet = el("div", "sheet sq-new"), head = el("div", "sheet-head"), h = el("h2", null, "New squad");
  h.id = "sq-new-h";
  var x = el("button", "icon", "×");
  x.type = "button";
  x.setAttribute("aria-label", "Close New squad");
  x.addEventListener("click", function () { dialog.close(); });
  head.append(h, x);
  var form = el("form", "sq-new-form");
  form.noValidate = true;
  f = { form: form };
  f.intro = el("p", "sq-new-hint sq-new-intro", "A squad is a team with its own lead that works on one goal. " +
    "Creating it doesn't start its lead: you start it from its row when you are ready.");
  f.name = el("input");
  f.name.type = "text";
  f.name.autocomplete = "off";
  f.name.spellcheck = false;
  f.name.maxLength = 80;
  f.nameBox = fieldBox("Name", f.name, "sq-new-name", "Lowercase letters, digits and dashes, for example docs.");
  f.nameNote = el("p", "sq-new-hint sq-new-slug");   // read with the field, not live (one live region)
  f.nameNote.id = "sq-new-name-slug";
  f.name.setAttribute("aria-describedby", "sq-new-name-hint sq-new-name-slug sq-new-name-err");
  f.nameBox.insertBefore(f.nameNote, f.nameBox.querySelector(".field-error"));
  f.goal = el("textarea");
  f.goal.rows = 2;
  f.goal.maxLength = 2000;
  f.goalBox = fieldBox("Goal", f.goal, "sq-new-goal", "Optional. What the squad works towards, in a sentence or two.");
  f.types = el("fieldset", "sq-new-types");
  f.types.id = "sq-new-type";
  f.types.append(el("legend", null, "Type"));
  f.list = el("div", "sq-new-list");
  f.wait = el("p", "sq-new-hint sq-new-waiting");
  f.typeErr = el("p", "field-error");
  f.typeErr.id = "sq-new-type-err";
  f.typeErr.hidden = true;
  f.types.setAttribute("aria-describedby", "sq-new-type-err");
  f.types.append(f.list, f.wait, f.typeErr, ownHelp());
  f.scope = el("textarea");
  f.scope.rows = 2;
  f.scope.spellcheck = false;
  f.scopeBox = fieldBox("Paths it may change", f.scope, "sq-new-scope",
                        "Optional. One pattern per line, for example docs/** or src/app/**.");
  f.err = el("p", "field-error sq-new-err");
  f.err.id = "sq-new-err";
  f.err.hidden = true;
  var cancel = el("button", null, "Cancel");
  cancel.type = "button";
  cancel.addEventListener("click", function () { dialog.close(); });
  f.create = el("button", "primary", "Create squad");
  f.create.type = "submit";
  f.create.id = "sq-new-create";
  var row = el("div", "row sq-new-actions");
  row.append(cancel, f.create);   // primary last (docs/design/direction.md)
  form.append(f.intro, f.nameBox, f.goalBox, f.types, f.scopeBox, f.err, row);
  sheet.append(head, form);
  dialog.append(sheet);
  document.body.append(dialog);
  f.name.addEventListener("input", function () { clear("name"); paintName(); });
  f.goal.addEventListener("input", function () { clear("goal"); });
  f.scope.addEventListener("input", function () { scopeTyped = true; clear("scope"); });
  form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", onClosed);
}

// ------------------------------------------------------------ the types

function typeRow(t) {
  var id = "sq-new-t-" + t.name, lab = el("label", "sq-new-type"), r = el("input");
  r.type = "radio";
  r.name = "sq-new-type";
  r.value = t.name;
  r.id = id;
  r.checked = t.name === picked;
  r.setAttribute("aria-labelledby", id + "-n");
  r.setAttribute("aria-describedby", id + "-d");
  r.addEventListener("change", function () { if (r.checked) pick(t.name); });
  var body = el("span", "sq-new-type-body"), top = el("span", "sq-new-type-top"), n = el("span", "sq-new-type-name", t.name);
  n.id = id + "-n";
  top.append(n);
  if (!t.built_in) top.append(" ", el("span", "tag sq-new-own-tag", "your own"));
  var d = el("span", "sq-new-type-line", typeLine(t));
  d.id = id + "-d";
  body.append(top, d);
  lab.append(r, body);
  return lab;
}

function byName(name) {
  return ((types && types.types) || []).filter(function (t) { return t.name === name; })[0] || null;
}

function paintTypes(msg) {
  var a = document.activeElement, had = a && f.list.contains(a);
  if (msg) {
    f.list.replaceChildren(el("p", "sq-new-hint", msg[0]));
    if (msg[1]) f.list.append(msg[1]);
  } else {
    if (!byName(picked)) picked = byName(DEFAULT) ? DEFAULT : (types.types[0] || {}).name || DEFAULT;
    f.list.replaceChildren.apply(f.list, types.types.map(typeRow));
    var w = types.waiting;
    f.wait.textContent = w.length ? "Not listed until you accept " + (w.length === 1 ? "it" : "them") +
      " in a terminal: " + w.join(", ") + " (Define your own type says how)." : "";
    f.wait.hidden = !w.length;
    pick(picked, true);
  }
  if (had) { var c = f.list.querySelector("input:checked") || f.list.querySelector("input, button"); if (c) c.focus(); }
}

function loadTypes() {
  var mine = ++seq, p = built;
  paintTypes(["Loading the types…"]);
  api("GET", "/api/projects/" + enc(p) + "/squad-types").then(function (d) {
    if (mine !== seq) return;
    types = pickable(d && d.types);
    paintTypes();
  }, function (err) {
    if (mine !== seq) return;
    var again = el("button", null, "Try again");
    again.type = "button";
    again.addEventListener("click", loadTypes);
    paintTypes([errorText("Couldn't load the types: ", err), again]);
  });
}

// The type `name` picked: its suggested paths fill the paths field while
// you haven't typed in it; what it asks for is said under the list.
function pick(name, quiet) {
  picked = name;
  clear("type");
  var t = byName(name);
  if (!scopeTyped && t) f.scope.value = suggested(t);
  f.need = f.need || f.types.insertBefore(el("p", "sq-new-hint sq-new-needs"), f.wait);
  f.need.textContent = needsLine(t, f.name.value);
  f.need.hidden = !f.need.textContent;
  if (!quiet) clear("form");
}

function paintName() {
  var note = nameNote(f.name.value);
  if (f.nameNote.textContent !== note) f.nameNote.textContent = note;
  f.nameNote.hidden = !note;
  if (f.need && !f.need.hidden) f.need.textContent = needsLine(byName(picked), f.name.value);
}

// ------------------------------------------------------------ errors

function target(field) {
  return { name: [f.name, $("sq-new-name-err")], goal: [f.goal, $("sq-new-goal-err")],
           scope: [f.scope, $("sq-new-scope-err")], type: [f.types, f.typeErr] }[field] || [null, f.err];
}

function clear(field) {
  var t = field === "form" ? [null, f.err] : target(field);
  if (t[1]) { t[1].hidden = true; t[1].textContent = ""; }
  if (t[0]) t[0].removeAttribute("aria-invalid");
  if (field !== "form" && !f.err.hidden && f.err.dataset.field === field) clear("form");
}

function show(field, msg) {
  var t = target(field);
  t[1].textContent = msg;
  t[1].hidden = false;
  t[1].dataset.field = field || "";
  if (t[0] && t[0] !== f.types) t[0].setAttribute("aria-invalid", "true");
  return t[0] === f.types ? (f.list.querySelector("input:checked") || f.list.querySelector("input")) : t[0];
}

// ------------------------------------------------------------ open, send

export function openNewSquad(from) {
  if (state.project === ALL || !state.project) { announce("Pick a project first: squads belong to one project"); return; }
  if (!dialog) build();
  if (built !== state.project) { reset(); built = state.project; }
  returnTo = from || document.activeElement;
  if (!dialog.open) dialog.showModal();
  loadTypes();
  f.name.focus();
}

function reset() {
  f.form.reset();
  picked = DEFAULT;
  scopeTyped = false;
  ["name", "goal", "scope", "type", "form"].forEach(clear);
  paintName();
  [f.name, f.goal, f.scope].forEach(function (n) { n.dispatchEvent(new CustomEvent("pm-draft-saved", { bubbles: true })); });
}

function onClosed() {
  var to = returnTo;
  returnTo = null;
  if (to && to.isConnected && to !== document.body) to.focus({ preventScroll: true });
}

function submit() {
  if (busy) return;
  ["name", "goal", "scope", "type", "form"].forEach(clear);
  var v = { name: f.name.value.trim(), goal: f.goal.value.trim(), scope: parseScope(f.scope.value), type: picked };
  if (!byName(picked)) v.type = "";
  var bad = check(v), first = null;
  Object.keys(bad).forEach(function (k) { var n = show(k, bad[k]); first = first || n; });
  if (first) { announce(bad[Object.keys(bad)[0]]); first.focus(); return; }
  busy = true;
  f.create.textContent = "Creating…";
  f.create.setAttribute("aria-disabled", "true");
  var p = built;
  api("POST", "/api/projects/" + enc(p) + "/squads", v).then(function (d) {
    done();
    var row = (d && d.squad) || { name: v.name };
    returnTo = null;
    reset();
    dialog.close();
    if (state.view !== "squads") go(routeUrl("squads", ALL));
    var say = createdText(row);
    refresh().then(function () { focusRow(row.name, say, 40); }, function () { focusRow(row.name, say, 40); });
  }, function (err) {
    done();
    var field = err && err.field && err.status && err.status < 500 ? err.field : null;
    var n = show(field, field ? err.message : errorText("Couldn't create the squad: ", err));
    announce(field ? err.message : errorText("Couldn't create the squad: ", err));
    if (n) n.focus();
  });
}

function done() {
  busy = false;
  f.create.textContent = "Create squad";
  f.create.removeAttribute("aria-disabled");
}

// Focus the new squad's name on its row once the list has it, then say
// it was created (after the move, so the focus change doesn't cut it off).
function focusRow(name, say, tries) {
  var a = document.querySelector('#squads-grid .squad-card[data-squad="' + CSS.escape(name) + '"] .sq-name a');
  if (a) { a.scrollIntoView({ block: "center" }); a.focus({ preventScroll: true }); }
  if (a || tries <= 0) { announce(say); return; }
  setTimeout(function () { focusRow(name, say, tries - 1); }, 100);
}

// ------------------------------------------------------------ the page head

function render() {
  var on = state.view === "squads" && state.project !== ALL && !!state.project;
  if (!openBtn) {
    if (!on) return;
    openBtn = el("button", "sq-new-open", "New squad");
    openBtn.type = "button";
    openBtn.id = "sq-new-open";
    openBtn.addEventListener("click", function () { openNewSquad(openBtn); });
    var wrap = el("div", "page-head-acts sq-new-acts");
    wrap.append(openBtn);
    document.querySelector("#squads-view .page-head").append(wrap);
  }
  var w = openBtn.parentNode;
  w.hidden = !on;
  if (on && w.nextSibling && document.activeElement !== openBtn) w.parentNode.append(w);   // last, at the right
  if (dialog && dialog.open && built !== state.project) dialog.close();
}

registerCommand({ id: "squads:new", title: "New squad", group: "Squads", keywords: "create add squad type team",
                  when: function () { return state.ready && state.project !== ALL && !!state.project; },
                  run: function (ctx) { setTimeout(function () { openNewSquad(ctx && ctx.from); }, 0); } });

feature({ name: "squad-new", order: 838, render: render });
