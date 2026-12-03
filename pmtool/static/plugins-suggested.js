// PM local board: Settings > Plugins from suggestions. The plugins built
// from the project's plugin suggestions that `pm merge` recorded as arrived
// (GET /api/plugin-suggestions/<project>/arrived, pmtool/
// plugin_suggest_arrive.py; docs/spikes/plugin-suggestions.md, section 9).
// The board does not discover project plugins (it has no repository root),
// so this reads the arrival events, not GET /api/plugins. Each one not
// enabled yet says "Built from a suggestion, not enabled yet", the command
// that enables it, its task (whose Code section links the merged code) and
// the suggestion's evidence on the Insights page. There is no switch:
// enabling a project plugin is `pm plugin enable NAME` in a terminal, by
// you only (agents are refused).
import { api, el, enc, errorText, feature, findTask, go, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { settingsProject, settingsSection } from "/settings.js";

var box = null, status = null, list = null, done = null;
var data = null, error = null, loadedFor = null, sig = null;

function para(cls, parts) {
  var p = el("p", cls);
  parts.forEach(function (x) { p.append(typeof x === "string" ? document.createTextNode(x) : x); });
  return p;
}

function code(text) { return el("code", "mono", text); }

function fact(dl, name, value) { dl.append(el("dt", null, name), el("dd", null, value)); }

function day(iso) { return iso ? String(iso).slice(0, 10) : "?"; }

function openTask(project, slug) {
  var id = project + "--" + slug;
  if (project === state.project && findTask(id) && ui.openDetail) ui.openDetail(id);
  else announce("The task " + slug + " isn't on the board: it may be archived, or in another project.");
}

function row(project, p) {
  var li = el("li", "plugin-row" + (p.enabled ? "" : " is-off"));
  li.dataset.plugin = p.plugin;
  var head = el("div", "plugin-head");
  var name = el("h4", "plugin-name", p.plugin);
  name.id = "plugin-sugg-n-" + p.plugin;
  head.append(name, el("span", "plugin-version", p.version ? "v" + p.version : ""),
              el("span", "plugin-status plugin-status-" + (p.enabled ? "enabled" : "available"),
                 p.enabled ? "Enabled on " + day(p.enabled.at) : "Built from a suggestion, not enabled yet"));
  li.append(head);
  if (!p.enabled) {
    li.append(para("settings-help", ["Read its code in ", code(".pm/plugins/" + p.plugin + "/"),
      " of the repository, then run ", code("pm plugin enable " + p.plugin),
      " in a terminal there. Only you can enable it: agents are refused, and nothing turns it on by itself."]));
  }
  var dl = el("dl", "plugin-facts");
  fact(dl, "Arrived", day(p.arrived_at));
  fact(dl, "Kind", p.kind || "?");
  li.append(dl);
  var links = el("p", "small");
  if (p.task) {
    var t = el("button", "link", "Open task " + p.task);
    t.type = "button";
    t.setAttribute("aria-label", "Open task " + p.task + ", whose Code section links the plugin's merged code");
    t.addEventListener("click", function () { openTask(project, p.task); });
    links.append(t, document.createTextNode(" "));
  }
  var ev = el("a", null, "The suggestion's evidence");
  ev.href = "/insights?project=" + enc(project);
  ev.setAttribute("aria-label", "The evidence for the suggestion " + p.id + ", on the Insights page");
  ev.addEventListener("click", function (e) {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    go(ev.getAttribute("href"));
  });
  links.append(ev);
  li.append(links);
  return li;
}

function build(b) {
  box = b;
  b.append(para("muted settings-intro", [
    "A plugin built from a plugin suggestion (Insights > Suggested plugins) arrives disabled when its task is merged. Nothing runs until you read it and enable it; in a terminal, ",
    code("pm insights plugins"), " shows the same."]));
  status = el("p", "muted small");
  status.setAttribute("role", "status");
  list = el("ul", "plugins-list");
  list.setAttribute("aria-label", "Plugins built from a suggestion, not enabled yet");
  done = el("ul", "plugins-list");
  done.setAttribute("aria-label", "Plugins built from a suggestion, enabled");
  b.append(status, list, done);
}

function load(project) {
  loadedFor = project;
  data = null; error = null; sig = null;
  draw();
  api("GET", "/api/plugin-suggestions/" + enc(project) + "/arrived").then(function (d) {
    if (loadedFor !== project) return;
    data = d; draw();
  }, function (err) {
    if (loadedFor !== project) return;
    error = errorText("Couldn't load them: ", err); draw();
  });
}

function draw() {
  if (!list) return;
  var p = settingsProject();
  var rows = data && data.plugins ? data.plugins : [];
  var s = JSON.stringify([p ? p.name : null, error, !!data, rows]);
  if (s === sig) return;
  sig = s;
  var had = document.activeElement && box.contains(document.activeElement) ? document.activeElement : null;
  var hadText = had ? had.textContent : null;
  var off = rows.filter(function (r) { return !r.enabled; });
  var on = rows.filter(function (r) { return r.enabled; });
  status.textContent = !p ? "Pick a project above to see the plugins built from its suggestions."
    : error ? error : !data ? "Loading…"
    : !rows.length ? "No plugin built from a suggestion has arrived in " + p.name + "."
    : off.length ? "" : "Every plugin built from a suggestion here is enabled.";
  list.replaceChildren.apply(list, p ? off.map(function (r) { return row(p.name, r); }) : []);
  done.replaceChildren.apply(done, p ? on.map(function (r) { return row(p.name, r); }) : []);
  if (had && !had.isConnected) {
    var again = Array.prototype.filter.call(box.querySelectorAll("button, a"), function (n) { return n.textContent === hadText; })[0];
    if (again) again.focus();
  }
}

function show() {
  var p = settingsProject();
  if (p) load(p.name);
  else { loadedFor = null; data = null; draw(); }
}

function render() {
  var p = settingsProject();
  if ((p ? p.name : null) !== loadedFor) show();
  else draw();
}

settingsSection({ id: "suggested", title: "Plugins from suggestions", order: 51,
                  keywords: "plugins suggestions suggested built arrived enable disabled insights",
                  build: build, show: show, render: render });

feature({ name: "plugins-suggested", order: 902 });
