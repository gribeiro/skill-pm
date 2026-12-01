// PM local board: what a pick in the theme gallery applies to (Settings >
// Board, theme-gallery.js). Two radios, "This project (NAME)" and "All
// projects", each showing the theme it has now, and "Use the board's
// theme", which clears the project's own pick. Shown while the board shows
// a project; under All projects a pick is the board's, as before.
//   scopeField()         the field, built once with the gallery;
//   scopeProject()       the project a pick applies to, or "" (the board's);
//   syncScope()          labels, checked radio and the clear button, again
//                        (the gallery calls it on every change; it touches
//                        the DOM only when something differs);
//   onScope(fn)          fn() when the choice changes.
// The choice is kept per project for the page: a poll or re-render never
// resets it; it starts on "This project" when the project has its own
// theme, else on "All projects" (a pick then changes what it did before).
import { el, feature } from "/core.js";
import { announce } from "/keys.js";
import { boardTheme, chooseTheme, projectTheme, shownProject, themeName } from "/theme-name.js";
import { endPreview } from "/theme-preview.js";

var field = null, group = null, radios = {}, subs = {}, clearBtn = null, mainLabel = null;
var chosen = { project: null, scope: "all" };
var listeners = [];

export function onScope(fn) { listeners.push(fn); }

function scopeNow() {
  var p = shownProject();
  if (!p) return "all";
  if (chosen.project !== p) chosen = { project: p, scope: projectTheme(p) ? "project" : "all" };
  return chosen.scope;
}

export function scopeProject() { return scopeNow() === "project" ? shownProject() : ""; }

function setText(n, t) { if (n.textContent !== t) n.textContent = t; }
function setAttr(n, k, v) { if (n.getAttribute(k) !== v) n.setAttribute(k, v); }

var syncedFor = null;   // the project last shown: another one re-marks the cards

export function syncScope() {
  if (!field) return;
  var p = shownProject(), scope = scopeNow(), own = p ? projectTheme(p) : null;
  if (field.hidden !== !p) field.hidden = !p;
  var moved = syncedFor !== null && syncedFor !== p;
  syncedFor = p;
  if (p) syncLabels(p, scope, own);
  if (moved) tell();
}

function syncLabels(p, scope, own) {
  setText(mainLabel.project, "This project (" + p + ")");
  setText(subs.project, own ? themeName(own) : "No theme of its own");
  setText(subs.all, themeName(boardTheme()));
  ["project", "all"].forEach(function (k) {
    var on = k === scope;
    setAttr(radios[k], "aria-checked", String(on));
    var stop = on ? 0 : -1;
    if (radios[k].tabIndex !== stop) radios[k].tabIndex = stop;
  });
  var hide = !own;
  if (hide && clearBtn === document.activeElement) radios.project.focus();
  if (clearBtn.hidden !== hide) clearBtn.hidden = hide;
  setAttr(clearBtn, "title", own ? "Clear " + p + "'s own theme: it shows the board's theme, " + themeName(boardTheme()) : "");
}

// The command menu's "Theme for this project: show all themes" opens the
// gallery on "This project".
export function useScope(k) {
  var p = shownProject();
  if (p) chosen = { project: p, scope: k === "project" ? "project" : "all" };
  syncScope();
  tell();
}

function tell() { listeners.slice().forEach(function (fn) { fn(); }); }

function choose(k) {
  var p = shownProject();
  if (!p || scopeNow() === k) return;
  chosen = { project: p, scope: k };
  syncScope();
  tell();
}

function onKey(e) {
  var k = e.target && e.target.dataset ? e.target.dataset.scope : null;
  if (!k || e.altKey || e.ctrlKey || e.metaKey) return;
  var other = k === "project" ? "all" : "project";
  if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "ArrowLeft" || e.key === "ArrowUp") {
    e.preventDefault();
    choose(other);
    radios[other].focus();
  } else if (e.key === " " || e.key === "Enter") {
    e.preventDefault();
    choose(k);
  }
}

function radio(k, sub) {
  var b = el("button", "tg-scope-opt");
  b.type = "button";
  b.setAttribute("role", "radio");
  b.dataset.scope = k;
  var name = el("span", "tg-scope-name", k === "all" ? "All projects" : "This project");
  name.id = "tg-scope-" + k + "-name";
  var s = el("span", "tg-scope-sub", sub);
  s.id = "tg-scope-" + k + "-sub";
  b.setAttribute("aria-labelledby", name.id);
  b.setAttribute("aria-describedby", s.id);
  b.append(name, s);
  b.addEventListener("click", function () { choose(k); });
  radios[k] = b;
  subs[k] = s;
  return { button: b, name: name };
}

function clearOwn() {
  var p = shownProject();
  if (!p || !projectTheme(p)) return;
  endPreview();
  chooseTheme(null, p);
  announce(p + " now uses the board's theme, " + themeName(boardTheme()));
  syncScope();
}

export function scopeField() {
  field = el("div", "tg-scope");
  var label = el("p", "settings-label tg-scope-label", "A pick applies to");
  label.id = "tg-scope-label";
  group = el("div", "settings-theme tg-scope-group");
  group.setAttribute("role", "radiogroup");
  group.setAttribute("aria-labelledby", label.id);
  var pr = radio("project", ""), al = radio("all", "");
  mainLabel = { project: pr.name };
  group.append(pr.button, al.button);
  group.addEventListener("keydown", onKey);
  clearBtn = el("button", "tg-scope-clear", "Use the board's theme");
  clearBtn.type = "button";
  clearBtn.addEventListener("click", clearOwn);
  var help = el("p", "muted small settings-help",
    "A project's own theme shows whenever that project is open, in every browser, so you can tell projects apart at a glance. All projects is the board's theme, for every project without its own.");
  field.append(label, group, clearBtn, help);
  syncScope();
  return field;
}

feature({ name: "theme-scope", order: 709, render: syncScope });
