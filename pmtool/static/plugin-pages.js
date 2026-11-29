// PM local board: plugin pages and header links (plugins.js hands them to
// plugin modules as board.page() and board.navLink(); docs/plugins/
// authoring.md, "Pages and header links").
//   - board.page({path, title, render(box)}): a page at `path`, one of the
//     plugin's provides.pages that the server serves (GET /api/plugins's
//     `pages`), routed like /inbox (route.js pageRoute). While it shows,
//     html.view-plugin hides the board's own parts (css/600-plugin-pages.css,
//     one rule for every plugin page); `render(box)` runs each time the page
//     opens, into an emptied box under an h2 of `title`. A "Go to <title>"
//     command-menu entry leads to it;
//   - board.navLink({title, href}): a link in the header's views (after
//     Board, Roadmap and Squads, before Insights) that follows the
//     header's rule for view links (nav-room.js; docs/design/direction.md,
//     Header): from 1024 px
//     it shows on every view in the same place, the row's later items
//     giving way for it; only if they can't is it hidden, and "Go to
//     <title>" in the command menu is the way there. On a phone (640 px
//     and less) it is never in the row (css/640-plugin-nav-phone.css): it
//     is a row of the Filters disclosure instead, with Inbox, Insights and
//     Settings;
//   - opened directly (address bar, reload) a plugin page shows "Loading…"
//     until its plugin mounts, and says so if it never does.
import { $, ALL, el, feature, state } from "/core.js";
import { applyRoute, dropPageRoute, go, pagePath, pageRoute, pageView, parseRoute, routeUrl } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { fitNav, fitNavSoon } from "/nav-room.js";

var PATH_RE = /^\/[a-z][a-z0-9-]{0,31}$/;
var pages = {};           // path -> page
var links = [];           // nav links, in registration order
var pending = null, waitBox = null, waitTimer = null;

function str(x) { return x === undefined || x === null ? "" : String(x); }

// ------------------------------------------------------------ pages

// spec {path, title, render}; allowed: the plugin's served pages; guard(what,
// fn) runs a plugin callback, reporting what throws. Returns off().
export function addPage(plugin, spec, allowed, guard) {
  var path = str(spec.path);
  if (!PATH_RE.test(path)) throw new Error("board.page(): path must look like \"/hello\"");
  if ((allowed || []).indexOf(path) < 0) {
    throw new Error("board.page(): " + path + " is not one of this plugin's pages; declare it in pm-plugin.json's " +
                    "provides.pages (a path the board has itself is refused: see pm plugin doctor)");
  }
  if (pages[path] || pageView(path)) throw new Error("board.page(): " + path + " is taken");
  var view = "plugin" + path;
  var p = { plugin: plugin, spec: spec, path: path, view: view, guard: guard, on: false };
  p.section = el("section", "plugin-page page");
  p.section.dataset.plugin = plugin;
  p.section.hidden = true;
  p.heading = el("h2", "plugin-page-title", str(spec.title));
  p.heading.id = "plugin-page-" + path.slice(1);
  p.heading.tabIndex = -1;
  p.section.setAttribute("aria-labelledby", p.heading.id);
  p.box = el("div", "plugin-page-body");
  // The shared page head (css/820-page-head.css): a plugin may put its one
  // sentence under the title as a .page-head-sub in .page-head-titles.
  var head = el("div", "page-head"), titles = el("div", "page-head-titles");
  titles.append(p.heading);
  head.append(titles);
  p.section.append(head, p.box);
  var wrap = document.querySelector("main .wrap");
  if (wrap) wrap.append(p.section);
  pages[path] = p;
  pageRoute(view, path);
  if (pending === path || pagePath().replace(/\/$/, "") === path) { pending = null; applyRoute(); }
  else render();
  return function () {
    if (pages[path] !== p) return;
    delete pages[path];
    dropPageRoute(view);
    p.section.remove();
    if (state.view === view) { pending = path; applyRoute(); waitFor(); }
    fitNavSoon();
  };
}

function current() {
  for (var k in pages) if (pages[k].view === state.view) return pages[k];
  return null;
}

// A path the server served index.html for that is none of the board's own
// views: a plugin page whose plugin hasn't mounted (yet).
function unknownPath() {
  var path = pagePath().replace(/\/$/, ""), r = parseRoute();
  return PATH_RE.test(path) && r.view === "board" && r.squad === ALL && !pages[path] ? path : null;
}

function waitFor() {
  if (!pending) return;
  if (!waitBox) {
    waitBox = el("section", "plugin-page plugin-page-wait page");
    waitBox.setAttribute("role", "status");
    var wrap = document.querySelector("main .wrap");
    if (wrap) wrap.append(waitBox);
  }
  waitBox.hidden = false;
  waitBox.replaceChildren(el("p", "muted", "Loading…"));
  clearTimeout(waitTimer);
  waitTimer = setTimeout(function () {
    if (!pending || !waitBox) return;
    var link = el("a", null, "Settings > Plugins");
    link.href = "/settings/plugins";
    link.dataset.route = "";
    var p = el("p", null, "No plugin shows a page at " + pending + ": the plugin that adds it is off, failed or not installed. See ");
    p.append(link, ".");
    var head = el("div", "page-head"), titles = el("div", "page-head-titles");
    titles.append(el("h2", "plugin-page-title", "Page not available"), p);
    head.append(titles);
    p.className = "page-head-sub";
    waitBox.replaceChildren(head);
  }, 6000);
}

function render() {
  var cur = current(), path = cur ? null : unknownPath();
  if (path !== pending) { pending = path; waitFor(); }
  if (!pending && waitBox) waitBox.hidden = true;
  document.documentElement.classList.toggle("view-plugin", !!(cur || pending));
  Object.keys(pages).forEach(function (k) {
    var p = pages[k], on = p === cur;
    if (p.section.hidden === on) p.section.hidden = !on;
    if (on && !p.on) {
      p.box.replaceChildren();
      p.guard("page " + p.path, function () { p.spec.render(p.box); });
      p.heading.focus({ preventScroll: true });
    }
    p.on = on;
  });
  if (cur) document.title = str(cur.spec.title) + " · ServicePM";
  links.forEach(function (n) {
    var c = cur && cur.path === n.href ? "page" : "false";
    var href = pages[n.href] ? routeUrl(pages[n.href].view) : n.href;
    [n.a, n.row].forEach(function (a) {
      if (a.getAttribute("aria-current") !== c) a.setAttribute("aria-current", c);
      if (a.getAttribute("href") !== href) a.setAttribute("href", href);
    });
  });
  fitNav();
}

// ------------------------------------------------------------ header links

// spec {title, href}: href a path on this board ("/hello"). Returns off().
export function addNavLink(plugin, spec) {
  var href = str(spec.href), title = str(spec.title);
  if (!/^\/(?!\/)/.test(href) || !title) throw new Error("board.navLink() needs {title, href: \"/a-path\"}");
  var a = el("a", "plugin-nav", title);
  a.href = href;
  a.dataset.route = "";
  a.dataset.plugin = plugin;
  a.dataset.navFit = "";
  a.setAttribute("aria-current", "false");
  // Before a built-in link kept last (data-nav-fit="end": Insights).
  var nav = document.querySelector("header.top nav.views");
  if (nav) nav.insertBefore(a, nav.querySelector(':scope > a[data-nav-fit="end"]'));
  // The phone's Filters row (before Settings, as Insights's).
  var row = el("a", "plugin-nav-row");
  row.href = href;
  row.dataset.route = "";
  row.dataset.plugin = plugin;
  row.setAttribute("aria-current", "false");
  row.append(pageIcon(), el("span", null, title));
  var gear = $("settings-open"), bar = document.querySelector("header.top .bar");
  if (gear && gear.parentNode === bar) gear.before(row); else if (bar) bar.append(row);
  var n = { plugin: plugin, spec: spec, href: href.replace(/[?#].*$/, ""), a: a, row: row };
  links.push(n);
  render();
  return function () {
    var i = links.indexOf(n);
    if (i < 0) return;
    links.splice(i, 1);
    a.remove();
    row.remove();
    fitNavSoon();
  };
}

// A page, in the header icons' style (16 px, 1.5 px strokes).
function pageIcon() {
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"],
   ["class", "header-icon"]].forEach(function (x) { svg.setAttribute(x[0], x[1]); });
  p.setAttribute("d", "M4 1.75h5.5L12.25 4.5v9.75h-8.5zM9.5 1.75V4.5h2.75M6 8h4M6 10.5h4");
  svg.append(p);
  return svg;
}

// ------------------------------------------------------------ commands

registerCommand(function () {
  var out = [], seen = {};
  Object.keys(pages).forEach(function (k) {
    var p = pages[k];
    seen[p.path] = true;
    out.push({ id: "plugin-page:" + p.path, title: "Go to " + str(p.spec.title), group: "Plugin: " + p.plugin,
               keywords: "page plugin " + p.plugin, when: function () { return state.view !== p.view; },
               run: function () { go(routeUrl(p.view)); } });
  });
  links.forEach(function (n) {
    if (seen[n.href]) return;
    seen[n.href] = true;
    out.push({ id: "plugin-link:" + n.href, title: "Go to " + str(n.spec.title), group: "Plugin: " + n.plugin,
               keywords: "link plugin " + n.plugin, run: function () { n.a.click(); } });
  });
  return out;
});

function bind() {
  pending = unknownPath();
  if (pending) { document.documentElement.classList.add("view-plugin"); waitFor(); }
}

feature({ name: "plugin-pages", order: 600, bind: bind, render: render });
