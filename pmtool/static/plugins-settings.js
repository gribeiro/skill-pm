// PM local board: Settings > Plugins. Lists the installed plugins from
// GET /api/plugins (plugins.js keeps the list): name, version, origin,
// whether it is enabled, its status and last error, with a switch that
// enables or disables an installed plugin (PUT /api/plugins/<name>; the
// server enables only plugins it already trusts, and says why not
// otherwise). Adding a plugin stays `pm plugin add PATH` in a terminal.
// Below the list, the sections plugins add with board.settingsSection().
import { api, el, enc, errorText, feature } from "/core.js";
import { settingsSection } from "/settings.js";
import { applyPluginList, loadPlugins, onPluginsChanged, pluginList, pluginRegs,
         reportPluginError } from "/plugins.js";

var STATUS_TEXT = {
  mounted: "Running", enabled: "Enabled, not loaded yet", available: "Installed, off",
  disabled: "Off", failed: "Failed", blocked: "Blocked", changed: "Files changed",
  invalid: "Invalid manifest", incompatible: "Incompatible", replaced: "Replaced",
  unmounted: "Stopped"
};
var list = null, state = null, extra = null, sig = null, busy = {};

function rowSig(rows) {
  return JSON.stringify(rows.map(function (p) {
    return [p.name, p.version, p.origin, p.enabled, p.status, p.error, p.can_enable, p.enable_note];
  })) + "|" + pluginList.error + "|" + pluginList.safeMode + "|" + JSON.stringify(busy);
}

function fact(dl, name, value) { dl.append(el("dt", null, name), el("dd", null, value)); }

function row(p) {
  var li = el("li", "plugin-row" + (p.enabled ? "" : " is-off"));
  li.dataset.plugin = p.name;
  var head = el("div", "plugin-head");
  var name = el("h4", "plugin-name", p.name);
  name.id = "plugin-n-" + p.name;
  head.append(name, el("span", "plugin-version", p.version ? "v" + p.version : ""),
              el("span", "plugin-status plugin-status-" + (p.status || "unknown"), STATUS_TEXT[p.status] || p.status || ""));
  li.append(head);
  if (p.description) li.append(el("p", "muted small plugin-desc", p.description));
  var dl = el("dl", "plugin-facts");
  fact(dl, "Origin", p.origin || "unknown");   // on or off: the status and the switch say it
  li.append(dl);
  if (p.error) li.append(el("p", "field-error plugin-error", p.error));

  var sw = el("div", "settings-switch plugin-switch");
  var label = el("label");
  var box = el("input");
  box.type = "checkbox";
  box.setAttribute("role", "switch");
  box.id = "plugin-on-" + p.name;
  box.checked = !!p.enabled;
  box.disabled = !!busy[p.name] || (!p.enabled && !p.can_enable);
  var note = el("p", "muted small settings-help", "");
  note.id = "plugin-note-" + p.name;
  note.setAttribute("role", "status");
  if (busy[p.name]) note.textContent = "Saving…";
  else if (!p.enabled && !p.can_enable && p.enable_note) note.textContent = "Can't be enabled here: " + p.enable_note + ".";
  box.setAttribute("aria-describedby", note.id);
  box.addEventListener("change", function () { toggle(p.name, box.checked, note); });
  label.append(box, document.createTextNode(" Enabled"));
  sw.append(label, note);
  li.append(sw);
  return li;
}

function toggle(name, on, note) {
  busy[name] = true;
  note.textContent = "Saving…";
  api("PUT", "/api/plugins/" + enc(name), { enabled: on }).then(function (d) {
    delete busy[name];
    applyPluginList(d);
    var others = (d.changed || []).filter(function (n) { return n !== name; });
    var msg = (on ? "Enabled " : "Disabled ") + name + (others.length ? " and " + others.join(", ") : "") + ".";
    var again = document.getElementById("plugin-note-" + name);
    if (again) again.textContent = msg;
  }, function (err) {
    delete busy[name];
    sig = null;
    render();
    var again = document.getElementById("plugin-note-" + name);
    if (again) again.textContent = errorText("Not saved: ", err);
  });
}

function build(box) {
  var intro = el("p", "muted settings-intro", "Plugins are local code that runs as you. Add one with ");
  intro.append(el("code", "mono", "pm plugin add PATH"), document.createTextNode(" in a terminal; here you can turn installed plugins on and off."));
  box.append(intro);
  state = el("p", "muted small");
  state.setAttribute("role", "status");
  list = el("ul", "plugins-list");
  list.setAttribute("aria-label", "Installed plugins");
  extra = el("div", "plugins-extra");
  box.append(state, list, extra);
  onPluginsChanged(render);
}

function show() { loadPlugins(); render(); }

function renderList() {
  var rows = pluginList.rows || [];
  var s = rowSig(rows);
  if (s === sig) return;
  sig = s;
  var had = document.activeElement && list.contains(document.activeElement) ? document.activeElement.id : null;
  state.textContent = pluginList.error ? "Couldn't load the plugins: " + pluginList.error
    : pluginList.safeMode ? "Plugins are off: the server runs with PM_NO_PLUGINS set."
    : !pluginList.loadedAt ? "Loading…"
    : rows.length ? "" : "No plugins installed.";
  list.replaceChildren.apply(list, rows.map(row));
  if (had) {
    var again = document.getElementById(had);
    if (again) again.focus();
  }
}

// The plugins' own sections: built once, render() after every poll.
function renderExtra() {
  var regs = pluginRegs("settings");
  regs.forEach(function (r) {
    if (!r.box) {
      r.box = el("section", "plugin-settings");
      r.box.dataset.plugin = r.plugin;
      var h = el("h4", "plugin-settings-title", r.spec.title + " (plugin " + r.plugin + ")");
      var body = el("div", "plugin-settings-body");
      r.box.append(h, body);
      extra.append(r.box);
      try { r.spec.build(body); } catch (e) {
        reportPluginError(r.plugin, "settings section", e);
        body.replaceChildren(el("p", "field-error", "This plugin's settings failed to show."));
        r.broken = true;
      }
    }
    if (!r.broken && typeof r.spec.render === "function") {
      try { r.spec.render(r.box.lastChild); } catch (e) { r.broken = true; reportPluginError(r.plugin, "settings section", e); }
    }
  });
}

function render() {
  if (!list || !list.isConnected) return;
  renderList();
  renderExtra();
}

settingsSection({ id: "plugins", title: "Plugins", order: 50, keywords: "plugins extensions add-ons enable disable",
                  build: build, show: show, render: render });

feature({ name: "plugins-settings", order: 901 });
