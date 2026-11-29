// PM local board: plugins. Loads the board modules and stylesheets of the
// mounted plugins (GET /api/plugins, served under /x/<plugin>/) after the
// core modules, and hands each module a small API. A plugin module is:
//   export function mount(board) { ...; return function unmount() {}; }
// with board (docs/plugins/design.md, "Board modules"):
//   board.name                        the plugin's name
//   board.api(method, path, body)     fetch /api/x/<name>/<path> (JSON)
//   board.onEvents(fn)                fn(events) on each poll's new events
//   board.command(spec)               a command-menu row: {id?, title,
//                                     keywords?, hint?, when?(ctx), run(ctx)}
//   board.shortcut(spec)              {key: "a".."z"/"0".."9", title, run(e)};
//                                     the board's own keys win (reservedKeys)
//   board.goKey(spec)                 {key, title, run()}: G then key; a
//                                     letter the board has is refused
//   board.reservedKeys()              {keys: [{key, where}], go_keys: [{key,
//                                     what}]}: the board's own keys
//   board.detailSection(spec)         {title, render(box, task)} in the sheet
//   board.cardChip(fn)                fn(task) -> null | text | {text, title,
//                                     className?, label?, row?}
//   board.sprintStrip(fn)             fn(sprint, inSquad) after each sprint strip render (sprint.js)
//   board.onRender(fn)                fn() after each render (and once at once if added after one)
//   board.refresh()                   re-apply the card chips now
//   board.settingsSection(spec)       {title, build(box), render?(box)} in Settings > Plugins
//   board.page(spec), board.navLink(spec)  {path, title, render(box)} / {title,
//                                     href}: a page, a header link (plugin-pages.js)
//   board.el, board.enc, board.state, board.findTask   core.js helpers
// Every registration returns an off() and is dropped when the plugin is unloaded (disabled,
// failed, or gone from the list). A module that fails to import, or a mount() or callback
// that throws, shows a banner and never breaks the board. The list is refetched when a
// plugins.* pref changes, every REFRESH_MS while the tab shows, and when Settings > Plugins opens.
import { $, api, boardEl, el, enc, feature, findTask, state } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { placeChips } from "/plugins-chips.js";
import { typing } from "/keys.js";
import { dropGoKey, goKey, goKeyTaken } from "/go-keys.js";
import { addNavLink, addPage } from "/plugin-pages.js";

var REFRESH_MS = 30000;
var KEY_RE = /^[a-z0-9]$/;
var loaded = {};        // name -> {name, key, links, unmounts}
var regs = [];          // {plugin, kind, spec, off}
var failures = {};      // name -> "what: message" (the banner)
var listeners = [];
var inflight = null, again = false, banner = null, keyList = null;
var lastSprint = null, renders = 0; // the last sprint strip render's arguments; render() calls so far
var reserved = { keys: [], go_keys: [] }; // GET /api/plugins's reserved_keys

// The last GET /api/plugins, for Settings > Plugins (plugins-settings.js).
export var pluginList = { rows: [], safeMode: false, error: null, loadedAt: 0 };

export function onPluginsChanged(fn) { listeners.push(fn); }

function notify() { listeners.forEach(function (fn) { try { fn(); } catch (e) { if (window.console) console.error(e); } }); }

// ------------------------------------------------------------ errors

export function reportPluginError(name, what, e) {
  if (window.console) console.error("plugin " + name + ": " + what + " failed", e);
  failures[name] = what + ": " + ((e && e.message) || String(e));
  renderBanner();
}

function guard(name, what, fn) { try { return fn(); } catch (e) { reportPluginError(name, what, e); return undefined; } }

function renderBanner() {
  var wrap = document.querySelector("main .wrap");
  if (!banner && wrap) {
    banner = el("div", "plugins-banner");
    banner.id = "plugins-banner";
    banner.setAttribute("role", "status");
    wrap.prepend(banner);
  }
  if (!banner) return;
  var names = Object.keys(failures).sort();
  banner.hidden = !names.length;
  if (!names.length) { banner.replaceChildren(); return; }
  var text = el("span", "plugins-banner-text", names.map(function (n) {
    return "Plugin " + n + " failed (" + failures[n] + ")";
  }).join("; ") + ". The board works without it.");
  var link = el("a", null, "Plugin settings");
  link.href = "/settings/plugins";
  link.dataset.route = "";
  var close = el("button", "icon", "×");
  close.type = "button";
  close.setAttribute("aria-label", "Dismiss plugin errors");
  close.addEventListener("click", function () { failures = {}; renderBanner(); });
  banner.replaceChildren(text, " ", link, close);
}

// ------------------------------------------------------------ registry

export function pluginRegs(kind) {
  return regs.filter(function (r) { return r.kind === kind; });
}

function add(entry, kind, spec, ok, need) {
  if (!ok) throw new Error("board." + kind + "() needs " + need);
  if (loaded[entry.name] !== entry) return function () {}; // unloaded meanwhile
  var r = { plugin: entry.name, kind: kind, spec: spec };
  r.off = function () {
    var i = regs.indexOf(r);
    if (i < 0) return;
    regs.splice(i, 1);
    if (r.box) r.box.remove();
    if (kind === "shortcut") renderKeys();
    if (kind === "chip") decorate();
    if (kind === "go") dropGoKey(spec.key, spec.go);
    notify();
  };
  regs.push(r);
  if (kind === "go") goKey(spec.key, String(spec.title), spec.go);
  if (kind === "shortcut") {
    var where = boardKeyWhere(spec.key);
    if (where && window.console) console.warn("plugin " + entry.name + ": key " + spec.key + " is the board's own in " + where);
  }
  if (kind === "shortcut") renderKeys();
  if (kind === "chip") decorate();
  if (kind === "detail") syncSheet(true);
  if (kind === "settings") notify();
  if (kind === "sprint" && lastSprint) runSprint(r, lastSprint);
  if (kind === "render" && renders) catchUp(r);
  return r.off;
}

function fn(x) { return typeof x === "function"; }

// A registration with its own DOM: mount() throws on bad input, returns an undo.
function own(entry, kind, spec, mount) {
  if (loaded[entry.name] !== entry) return function () {};
  var undo = mount(), r = { plugin: entry.name, kind: kind, spec: spec };
  r.off = function () { var i = regs.indexOf(r); if (i >= 0) { regs.splice(i, 1); undo(); notify(); } };
  regs.push(r);
  return r.off;
}

// Where the board uses plain key `k` itself ("On a card, Needs you list"), or "".
function boardKeyWhere(k) {
  var r = (reserved.keys || []).filter(function (x) { return x.key === k; })[0];
  return r ? r.where.join(", ") : "";
}

function boardFor(entry) {
  var name = entry.name;
  return {
    name: name,
    api: function (method, path, body) {
      return api(method, "/api/x/" + enc(name) + "/" + String(path || "").replace(/^\/+/, ""), body);
    },
    onEvents: function (f) { return add(entry, "events", f, fn(f), "a function"); },
    command: function (s) { return add(entry, "command", s, s && s.title && fn(s.run), "{title, run}"); },
    shortcut: function (s) {
      return add(entry, "shortcut", s, s && KEY_RE.test(s.key || "") && s.title && fn(s.run),
                 "{key: one of a-z 0-9, title, run}");
    },
    goKey: function (s) {
      var ok = s && KEY_RE.test(s.key || "") && s.title && fn(s.run);
      if (ok && goKeyTaken(s.key)) throw new Error("board.goKey(): G then " + s.key.toUpperCase() + " is taken");
      var go = function () { guard(name, "goKey " + s.key, function () { s.run(); }); };
      return add(entry, "go", ok ? Object.assign({}, s, { go: go }) : s, ok, "{key: one of a-z 0-9, title, run}");
    },
    reservedKeys: function () { return JSON.parse(JSON.stringify(reserved)); },
    detailSection: function (s) { return add(entry, "detail", s, s && s.title && fn(s.render), "{title, render}"); },
    cardChip: function (f) { return add(entry, "chip", f, fn(f), "a function"); },
    sprintStrip: function (f) { return add(entry, "sprint", f, fn(f), "a function"); },
    onRender: function (f) { return add(entry, "render", f, fn(f), "a function"); },
    refresh: function () { if (loaded[name] === entry) decorate(); },
    settingsSection: function (s) { return add(entry, "settings", s, s && s.title && fn(s.build), "{title, build}"); },
    page: function (s) {
      if (!s || !s.title || !fn(s.render)) throw new Error("board.page() needs {path, title, render}");
      return own(entry, "page", s, function () { return addPage(name, s, entry.pages, function (w, f) { return guard(name, w, f); }); });
    },
    navLink: function (s) { return own(entry, "nav", s, function () { return addNavLink(name, s || {}); }); },
    el: el, enc: enc, state: state, findTask: findTask
  };
}

// ------------------------------------------------------------ loading

function key(p) { return [p.version, (p.modules || []).join(","), (p.css || []).join(","), (p.pages || []).join(",")].join("|"); }

function withVersion(url, p) { return url + "?v=" + enc(p.version || ""); }

function load(p) {
  var entry = { name: p.name, key: key(p), links: [], unmounts: [], pages: p.pages || [] };
  loaded[p.name] = entry;
  delete failures[p.name];
  (p.css || []).forEach(function (url) {
    var link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = withVersion(url, p);
    link.dataset.plugin = p.name;
    link.addEventListener("error", function () { reportPluginError(p.name, "loading " + url, new Error("not found")); });
    document.head.append(link);
    entry.links.push(link);
  });
  var board = boardFor(entry);
  (p.modules || []).forEach(function (url) {
    var pending;
    try { pending = import(withVersion(url, p)); } catch (e) { reportPluginError(p.name, "loading " + url, e); return; }
    pending.then(function (m) {
      if (loaded[p.name] !== entry || !m || !fn(m.mount)) return;
      var off = guard(p.name, "mount()", function () { return m.mount(board); });
      if (fn(off)) entry.unmounts.push(off);
    }, function (e) {
      if (loaded[p.name] === entry) reportPluginError(p.name, "loading " + url, e);
    });
  });
}

function unload(name) {
  var entry = loaded[name];
  if (!entry) return;
  delete loaded[name];
  entry.unmounts.forEach(function (off) { guard(name, "unmount", off); });
  regs.filter(function (r) { return r.plugin === name; }).forEach(function (r) { r.off(); });
  entry.links.forEach(function (l) { l.remove(); });
  delete failures[name];
  renderBanner();
}

function apply(data) {
  var rows = (data && data.plugins) || [];
  pluginList.rows = rows;
  pluginList.safeMode = !!(data && data.safe_mode);
  pluginList.error = null;
  pluginList.loadedAt = Date.now();
  if (data && data.reserved_keys) reserved = data.reserved_keys;
  var want = {};
  rows.forEach(function (p) { if (p.status === "mounted") want[p.name] = p; });
  Object.keys(loaded).forEach(function (n) { if (!want[n] || key(want[n]) !== loaded[n].key) unload(n); });
  Object.keys(want).sort().forEach(function (n) { if (!loaded[n]) load(want[n]); });
  notify();
}

// Fetch the list and load or unload what changed. Resolves when done.
export function loadPlugins() {
  if (inflight) { again = true; return inflight; }
  inflight = api("GET", "/api/plugins").then(apply, function (e) {
    pluginList.error = e.message;
    notify();
  }).then(function () {
    inflight = null;
    if (again) { again = false; return loadPlugins(); }
  });
  return inflight;
}

// A toggle's answer carries the new list (PUT /api/plugins/<name>).
export function applyPluginList(data) { apply(data); }

// ------------------------------------------------------------ hooks

function onEvents(events) {
  var prefs = events.some(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    return /^pref_(set|unset)$/.test(e.kind || "") && /^plugins\./.test(String(d.key || ""));
  });
  if (prefs) loadPlugins();
  pluginRegs("events").forEach(function (r) { guard(r.plugin, "onEvents", function () { r.spec(events); }); });
}

// Card chips, after every board render (and renders that skip ui.render).
// A chip is {text, title?, className?, label?, row?} (plugins-chips.js).
function decorate() {
  var chips = pluginRegs("chip").filter(function (r) { return !r.broken; });
  boardEl.querySelectorAll(".card").forEach(function (c) {
    var t = findTask(c.dataset.id), items = [];
    if (t) chips.forEach(function (r) {
      var v;
      try { v = r.spec(t); } catch (e) { r.broken = true; reportPluginError(r.plugin, "card chip", e); return; }
      if (v === null || v === undefined || v === false || v === "") return;
      if (typeof v !== "object") v = { text: String(v) };
      if (v.text) {
        items.push([r.plugin, String(v.text), v.title ? String(v.title) : "",
                    v.className ? String(v.className) : "", v.label ? String(v.label) : "", !!v.row]);
      }
    });
    placeChips(c, items);
  });
}

// Detail-sheet sections, before "Recent events". render(box, task) runs when
// the sheet opens or its task changes; returning false hides the section.
function syncSheet(force) {
  var dlg = $("detail"), events = $("detail-events");
  var anchor = events && events.closest("section");
  if (!dlg || !anchor) return;
  var t = dlg.open && state.openId ? findTask(state.openId) : null;
  pluginRegs("detail").forEach(function (r) {
    if (!r.box) {
      r.box = el("section", "plugin-detail");
      r.box.dataset.plugin = r.plugin;
      r.box.hidden = true;
      r.body = el("div", "plugin-detail-body");
      r.box.append(el("h3", null, r.spec.title), r.body);
      anchor.before(r.box);
    }
    if (!t) { r.box.hidden = true; r.key = null; return; }
    var k = t.id + "|" + (t.updated || "");
    if (!force && r.key === k) return;
    r.key = k;
    r.body.replaceChildren();
    try {
      r.box.hidden = r.spec.render(r.body, t) === false;
    } catch (e) {
      reportPluginError(r.plugin, "detail section", e);
      r.body.replaceChildren(el("p", "muted small", "This plugin's section failed to show."));
      r.box.hidden = false;
    }
  });
}

// The sprint strip (sprint.js calls ui.renderSprintPlugins after drawing it):
// sprint is the strip's sprint row (null when it shows no single sprint),
// inSquad whether the board is filtered to a squad. A hook registered later
// gets the last call's arguments at once, so it doesn't wait for a render.
function runSprint(r, args) { guard(r.plugin, "sprint strip", function () { r.spec(args[0], args[1]); }); }

function renderSprintPlugins(sprint, inSquad) {
  lastSprint = [sprint || null, !!inSquad];
  pluginRegs("sprint").forEach(function (r) { runSprint(r, lastSprint); });
}

// Command-menu rows, rebuilt each time the menu lists them.
registerCommand(function (c) {
  return pluginRegs("command").map(function (r) {
    var s = r.spec;
    return {
      id: "plugin:" + r.plugin + ":" + (s.id || s.title), title: String(s.title),
      group: "Plugin: " + r.plugin, hint: s.hint, keywords: "plugin " + r.plugin + " " + (s.keywords || ""),
      when: function (ctx) { return !fn(s.when) || !!guard(r.plugin, "command " + s.title, function () { return s.when(ctx); }); },
      run: function (ctx) { guard(r.plugin, "command " + s.title, function () { s.run(ctx); }); }
    };
  });
});

// Plugin keys: one letter or digit, no modifier, not while typing or with a
// dialog open. On window in the bubble phase, so the board's own keys (which
// call preventDefault) go first.
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var k = (e.key || "").toLowerCase();
  var r = pluginRegs("shortcut").filter(function (x) { return x.spec.key === k; })[0];
  if (!r) return;
  e.preventDefault();
  guard(r.plugin, "shortcut " + k, function () { r.spec.run(e); });
}

// A "Plugins" list in the shortcuts dialog, while some plugin has keys.
function renderKeys() {
  var dlg = $("shortcuts"), wrap = dlg && dlg.querySelector(".shortcuts");
  if (!wrap) return;
  if (!keyList) {
    keyList = el("div", "plugin-keys");
    keyList.id = "plugin-keys";
    wrap.append(keyList);
  }
  var rows = pluginRegs("shortcut");
  keyList.hidden = !rows.length;
  var dl = el("dl", "keys");
  rows.forEach(function (r) {
    var dt = el("dt");
    dt.append(el("kbd", null, r.spec.key.toUpperCase()));
    var where = boardKeyWhere(r.spec.key);
    dl.append(dt, el("dd", null, String(r.spec.title) + " (plugin " + r.plugin +
                     (where ? "; not in: " + where + ", where the board uses it" : "") + ")"));
  });
  keyList.replaceChildren(el("h3", null, "Plugins"), dl);
}

function bindPlugins() {
  window.addEventListener("keydown", onKey);
  var dlg = $("detail");
  if (window.MutationObserver) {
    new MutationObserver(decorate).observe(boardEl, { childList: true });
    if (dlg) new MutationObserver(function () { syncSheet(false); }).observe(dlg, { attributes: true, attributeFilter: ["open"] });
  }
  setInterval(function () { if (!document.hidden) loadPlugins(); }, REFRESH_MS);
  loadPlugins();
}

function runHook(r) { guard(r.plugin, "onRender", function () { r.spec(); }); }
// A hook added after a render (plugins mount after the first) runs once for the board already
// drawn, after mount() returns, unless a render ran it first or it was dropped.
function catchUp(r) {
  var at = renders;
  Promise.resolve().then(function () { if (renders === at && regs.indexOf(r) >= 0) runHook(r); });
}

function render() {
  renders++;
  pluginRegs("render").forEach(runHook);
  decorate();
  syncSheet(false);
}

feature({ name: "plugins", order: 900, bind: bindPlugins, onEvents: onEvents, render: render,
          ui: { renderSprintPlugins: renderSprintPlugins },
          taskFetched: function (t) { if (t && t.id === state.openId) syncSheet(true); } });
