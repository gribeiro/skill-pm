// PM local board: Settings > Board (how this browser shows the board) and
// Settings > Server (read-only facts about the running `pm serve`).
// Board drives the existing controls instead of keeping a copy of their
// state: the theme buttons carry data-theme-choice, so theme.js applies and
// saves a click on them as on the header's; "Show closed sprints" toggles
// closed.js's header checkbox. These choices stay in this browser, as before.
// Server reads GET /api/info (build, database, address) and the key store
// from GET /api/models.
import { $, api, el, feature, state } from "/core.js";
import { showHelp } from "/keys.js";
import { settingsSection } from "/settings.js";
import { backendText, loadModels } from "/settings-models.js";

var THEMES = [["system", "System", "Follow the computer's setting"], ["light", "Light", ""], ["dark", "Dark", ""]];
var closedBox = null;

function themeNow() { return document.documentElement.getAttribute("data-theme") || "system"; }

function buildBoard(box) {
  var theme = el("div", "settings-field");
  var label = el("p", "settings-label", "Theme");
  label.id = "set-theme-label";
  var group = el("div", "settings-theme");
  group.setAttribute("role", "group");
  group.setAttribute("aria-labelledby", "set-theme-label");
  THEMES.forEach(function (t) {
    var b = el("button", null, t[1]);
    b.type = "button";
    b.setAttribute("data-theme-choice", t[0]);
    b.setAttribute("aria-pressed", themeNow() === t[0] ? "true" : "false");
    if (t[2]) b.title = t[2];
    group.append(b);
  });
  theme.append(label, group, el("p", "muted small settings-help", "Also in the header. Kept in this browser."));

  var closed = el("div", "settings-field settings-switch");
  var l = el("label");
  closedBox = el("input");
  closedBox.type = "checkbox";
  closedBox.id = "set-show-closed";
  closedBox.setAttribute("aria-describedby", "set-show-closed-help");
  l.append(closedBox, document.createTextNode(" Show closed sprints"));
  var help = el("p", "muted small settings-help", "Lists closed sprints in the Sprint picker and shows their tasks under All sprints. Kept in this browser.");
  help.id = "set-show-closed-help";
  closed.append(l, help);
  closedBox.addEventListener("change", function () {
    var head = $("closed-toggle");
    if (!head) return;
    head.checked = closedBox.checked;
    head.dispatchEvent(new Event("change", { bubbles: true }));
  });
  box.append(el("p", "muted settings-intro", "How this browser shows the board. Nothing here changes what the PM does."), theme, closed);
}

function renderBoard() {
  if (closedBox && closedBox.checked !== state.showClosed) closedBox.checked = state.showClosed;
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
    facts.append(el("p", "field-error", "Couldn't reach the server: " + err.message));
  });
}

settingsSection({ id: "board", title: "Board", order: 20, keywords: "theme dark light closed sprints display",
                  build: buildBoard, render: renderBoard });
settingsSection({ id: "server", title: "Server", order: 40, keywords: "server database port build version keyboard shortcuts",
                  build: buildServer, show: showServer });

feature({ name: "settings-board", order: 212 });
