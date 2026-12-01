// PM local board: Settings > Project's "Repository" line, the repository
// pm's own knowledge base page names (pmtool/kb_setup.py). A project set up
// from the board alone has none pm could see, so its setup page says "not
// known yet" until a pm command runs inside the repository; this line says
// so here, with the command. It reads GET /api/projects/<name>/kb-setup and
// reads it again when a poll brings a write to that page. Read-only; hidden
// when the project has no setup page or the knowledge base is off.
import { api, el, enc, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";

var info = {};   // project -> GET payload or "loading"
var row = null;  // {wrap, value, help}

function fetchFor(name) {
  info[name] = "loading";
  api("GET", "/api/projects/" + enc(name) + "/kb-setup").then(function (d) {
    info[name] = d;
    var p = settingsProject();
    if (p && p.name === name) show(d);
  }, function () {
    delete info[name];
    var p = settingsProject();
    if (p && p.name === name) row.wrap.hidden = true;
  });
}

function setHelp(parts) {
  var sig = parts.join("\u0000");
  if (row.help.dataset.sig === sig) return;  // a poll changes nothing
  row.help.dataset.sig = sig;
  row.help.textContent = "";
  parts.forEach(function (t, i) {
    row.help.append(i % 2 ? el("code", "mono", t) : document.createTextNode(t));
  });
}

function show(d) {
  var known = d.state === "known", unknown = d.state === "unknown";
  row.wrap.hidden = !(known || unknown);
  if (row.wrap.hidden) return;
  var text = known ? d.shown : "Not known yet";
  if (row.value.textContent !== text) row.value.textContent = text;
  row.value.classList.toggle("mono", known);
  row.value.classList.toggle("is-unknown", unknown);
  if (known) {
    setHelp(["Where pm saw this project's main checkout. The knowledge base page ",
             d.page, " names it."]);
  } else {
    setHelp(["pm can't see the repository from the board, so the knowledge base page ", d.page,
             " says “not known yet”. Run ", "pm project set",
             " inside the repository and pm records it (so do ", "pm kb setup",
             " and a worker's ", "pm kb brief", " run there)."]);
  }
}

function build() {
  var wrap = el("div", "settings-field settings-kb-setup");
  wrap.hidden = true;  // until read
  var line = el("p", "settings-label", "Repository ");
  var value = el("span", "settings-kb-root");
  line.append(value);
  var help = el("p", "muted small settings-help");
  wrap.append(line, help);
  row = { wrap: wrap, value: value, help: help, for: null };
  return wrap;
}

function render(p) {
  if (!row) return;
  if (row.for !== p.name) { row.for = p.name; row.wrap.hidden = true; }
  var d = info[p.name];
  if (!d) fetchFor(p.name);
  else if (d !== "loading") show(d);
}

// pm wrote its setup page (pm project set, pm kb brief, Settings): read it
// again. Its events carry the page's slug; any kb write to it counts.
function onEvents(events) {
  (events || []).forEach(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    var c = info[e.project];
    if (!c || c === "loading") return;
    var page = /^kb_/.test(e.kind || "") && (d.setup || (c.page && d.entry === c.page));
    if (page) delete info[e.project];
  });
  var p = settingsProject();
  if (p && row && state.view === "settings" && !info[p.name]) fetchFor(p.name);
}

projectRow({ after: "conventions", build: build, render: render });

feature({ name: "settings-kb-setup", order: 375, onEvents: onEvents });
