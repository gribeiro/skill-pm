// PM local board: Settings > Board (how the board looks for you) and
// Settings > Server (read-only facts about the running `pm serve`).
// Board keeps no copy of the choices: each control calls its module's own
// setter and reads its getter at every render; every one of them is saved
// with the prefs API (prefs.js), so every browser shows the same, except the
// theme and the mode, which are per device. The theme is the gallery of
// theme-gallery.js (through ui, as Simple view), with the mode at its top; the mode buttons carry
// data-theme-choice, so theme.js applies and keeps a click on them as on
// the header's (and theme-pref.js saves it as the default for new
// browsers); card density is display.js's changeDisplay() (the project's
// board.display pref, as the Display popover saves it); "Show closed
// sprints" is closed.js's setShowClosed(); the Activity rail is
// activity-rail.js's setActivityRail(); Simple view is simple-view.js's
// setSimpleView() (through ui, so this module doesn't import it). Plugins add their own switches with
// boardOption() (the burn-up graph's fold, while the burnup plugin is
// mounted). Server reads GET /api/info (build, database, address) and the
// key store from GET /api/models.
import { api, el, feature, state, ui } from "/core.js";
import { showHelp } from "/keys.js";
import { settingsSection } from "/settings.js";
import { backendText, loadModels } from "/settings-models.js";
import { setShowClosed } from "/closed.js";
import { changeDisplay, getDisplay } from "/display.js";
import { activityRailShown, setActivityRail } from "/activity-rail.js";

var MODES = [["system", "System", "Follow the computer's light or dark setting"], ["light", "Light", ""], ["dark", "Dark", ""]];
var DENSITY = [["comfortable", "Comfortable"], ["compact", "Compact"]];
var OPTIONS = [];      // boardOption() specs, in the order added
var switches = [];     // {spec, input}
var densityGroup = null, optionBox = null;

function modeNow() { return document.documentElement.getAttribute("data-theme") || "system"; }

// A switch another module (a plugin) adds to Settings > Board:
// {id, label, help, get() -> bool, set(bool)}. Returns off().
export function boardOption(spec) {
  OPTIONS.push(spec);
  fillOptions();
  return function off() {
    var i = OPTIONS.indexOf(spec);
    if (i >= 0) OPTIONS.splice(i, 1);
    fillOptions();
  };
}

function segmented(labelText, id, items, attr, current) {
  var field = el("div", "settings-field");
  var label = el("p", "settings-label", labelText);
  label.id = id + "-label";
  var group = el("div", "settings-theme");
  group.setAttribute("role", "group");
  group.setAttribute("aria-labelledby", label.id);
  items.forEach(function (t) {
    var b = el("button", null, t[1]);
    b.type = "button";
    b.setAttribute(attr, t[0]);
    b.setAttribute("aria-pressed", t[0] === current ? "true" : "false");
    if (t[2]) b.title = t[2];
    group.append(b);
  });
  field.append(label, group);
  return { field: field, group: group };
}

function switchRow(spec) {
  var id = "set-" + spec.id;
  var wrap = el("div", "settings-field settings-switch");
  var l = el("label");
  var input = el("input");
  input.type = "checkbox";
  input.id = id;
  input.setAttribute("aria-describedby", id + "-help");
  input.checked = !!spec.get();
  l.append(input, document.createTextNode(" " + spec.label));
  var help = el("p", "muted small settings-help", spec.help);
  help.id = id + "-help";
  wrap.append(l, help);
  input.addEventListener("change", function () { spec.set(input.checked); });
  switches.push({ spec: spec, input: input });
  return wrap;
}

function fillOptions() {
  if (!optionBox) return;
  var had = document.activeElement && optionBox.contains(document.activeElement) ? document.activeElement.id : "";
  switches = switches.filter(function (s) { return !optionBox.contains(s.input); });
  optionBox.replaceChildren.apply(optionBox, OPTIONS.map(switchRow));
  optionBox.hidden = !OPTIONS.length;
  if (had && document.getElementById(had)) document.getElementById(had).focus();
}

function buildBoard(box) {
  var mode = segmented("Mode", "set-mode", MODES, "data-theme-choice", modeNow());
  mode.field.append(el("p", "muted small settings-help", "Light or dark, in any theme. Also in the header. Kept on this device; your latest pick is also the mode a new browser starts with."));
  var theme = { field: ui.themeGallery ? ui.themeGallery(mode.field) : mode.field };

  var density = segmented("Card density", "set-density", DENSITY, "data-density-choice", getDisplay().density);
  densityGroup = density.group;
  density.field.append(el("p", "muted small settings-help",
    "Compact cards are tighter and leave out the notes. Saved for every browser, for the project picked in the header (under All projects, for every project without its own); also under Display in the filter row."));
  densityGroup.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-density-choice]");
    if (b) changeDisplay({ density: b.getAttribute("data-density-choice") });
  });

  var simple = switchRow({ id: "simple-view", label: "Simple view", get: function () { return !!(ui.simpleViewOn && ui.simpleViewOn()); },
    set: function (on) { if (ui.setSimpleView) ui.setSimpleView(on); },
    help: "Cards show only the title, priority, sprint and labels (a card that needs you, yours or waiting on you, keeps its purple left edge), and the Activity rail and the extra header and filter controls are hidden. Your display options stay as they are. Also the Simple view button in the filter row, M, or the command menu. Remembered for every browser, per project (the one picked in the header)." });
  var closed = switchRow({ id: "show-closed", label: "Show closed sprints", get: function () { return state.showClosed; },
    set: setShowClosed, help: "Lists closed sprints in the Sprint picker and shows their tasks under All sprints. Also next to the Sprint picker. Saved for every browser." });
  var rail = switchRow({ id: "activity-rail", label: "Show the Activity rail on wide screens", get: activityRailShown,
    set: setActivityRail, help: "On: from 1280 px wide, the Activity feed stays open next to the lanes. Off: it opens from the Activity button in the header, as on smaller screens, and the lanes get the width. Saved for every browser." });
  optionBox = el("div", "settings-form settings-board-options");
  fillOptions();
  box.append(el("p", "muted settings-intro", "How the board looks for you. Saved with your board preferences, so every browser shows the same; only the theme and the mode are kept per device. Nothing here changes what the PM does."),
             theme.field, density.field, simple, closed, rail, optionBox);
}

function renderBoard() {
  if (densityGroup) {
    var d = getDisplay().density;
    densityGroup.querySelectorAll("button").forEach(function (b) {
      var on = b.getAttribute("data-density-choice") === d ? "true" : "false";
      if (b.getAttribute("aria-pressed") !== on) b.setAttribute("aria-pressed", on);
    });
  }
  switches.forEach(function (s) {
    var v = !!s.spec.get();
    if (s.input.checked !== v) s.input.checked = v;
  });
}

// ------------------------------------------------------------ server

var facts = null;

function fact(dl, name, value, mono) {
  dl.append(el("dt", null, name), el("dd", mono ? "mono" : null, value));
}

function buildServer(box) {
  facts = el("dl", "settings-facts");
  var keys = el("button", null, "Show keyboard shortcuts");
  keys.type = "button";
  keys.addEventListener("click", function () { showHelp(); });
  box.append(el("p", "muted settings-intro", "The board server this page talks to (pm serve). Read-only."), facts, keys);
}

function showServer() {
  facts.textContent = "";
  facts.append(el("p", "muted", "Loading…"));
  Promise.all([api("GET", "/api/info"), loadModels(true).catch(function () { return null; })]).then(function (res) {
    var info = res[0] || {}, models = res[1];
    facts.textContent = "";
    fact(facts, "Address", info.url || window.location.origin, true);
    fact(facts, "Port", window.location.port || (window.location.protocol === "https:" ? "443" : "80"), true);
    fact(facts, "Database", info.db || "unknown", true);
    fact(facts, "Build", info.build || "unknown", true);
    fact(facts, "Process id", info.pid ? String(info.pid) : "unknown", true);
    fact(facts, "API keys stored in", models ? backendText(models.key_backend) : "unknown");
  }, function (err) {
    facts.textContent = "";
    facts.append(el("p", "field-error", err.network ? err.message : "Couldn't reach the server: " + err.message));
  });
}

settingsSection({ id: "board", title: "Board", order: 20, keywords: "theme themes gallery colours colors fonts palette mode appearance dark light density compact simple closed sprints activity rail feed burn-up display",
                  build: buildBoard, render: renderBoard });
settingsSection({ id: "server", title: "Server", order: 40, keywords: "server database port build version keyboard shortcuts",
                  build: buildServer, show: showServer });

feature({ name: "settings-board", order: 212 });
