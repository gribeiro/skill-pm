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
//     Board, Squads and Insights) that obeys the header's width rules
//     (docs/design/direction.md, Header): it shows only while the row keeps
//     its items' sizes and rows, 16 px to spare and no overflow with it,
//     measured after every render and resize (the current page's link is
//     tried first). Otherwise it is hidden and "Go to <title>" in the
//     command menu is the way there. On a phone (640 px and less) it is
//     never in the row (css/640-plugin-nav-phone.css): it is a row of the
//     Filters disclosure instead, with Inbox, Insights and Settings;
//   - opened directly (address bar, reload) a plugin page shows "Loading…"
//     until its plugin mounts, and says so if it never does.
import { $, ALL, el, feature, state } from "/core.js";
import { applyRoute, dropPageRoute, go, pagePath, pageRoute, pageView, parseRoute, routeUrl } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { PHONE_QUERY } from "/phone.js";

var PATH_RE = /^\/[a-z][a-z0-9-]{0,31}$/;
var SPARE = 16;           // px the header row keeps free with a plugin link
var pages = {};           // path -> page
var links = [];           // nav links, in registration order
var pending = null, waitBox = null, waitTimer = null, fitQueued = false;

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
  p.section = el("section", "plugin-page");
  p.section.dataset.plugin = plugin;
  p.section.hidden = true;
  p.heading = el("h2", "plugin-page-title", str(spec.title));
  p.heading.id = "plugin-page-" + path.slice(1);
  p.heading.tabIndex = -1;
  p.section.setAttribute("aria-labelledby", p.heading.id);
  p.box = el("div", "plugin-page-body");
  p.section.append(p.heading, p.box);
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
    fitSoon();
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
    waitBox = el("section", "plugin-page plugin-page-wait");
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
    waitBox.replaceChildren(el("h2", "plugin-page-title", "Page not available"), p);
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
  fit();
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
  a.setAttribute("aria-current", "false");
  var nav = document.querySelector("header.top nav.views");
  if (nav) nav.append(a);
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
    fitSoon();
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

// The width the page must keep within: the layout viewport, not the page's
// own width (on a phone's browser innerWidth grows with an overflowing row).
function screenWidth() {
  return Math.min(window.innerWidth, document.documentElement.clientWidth || window.innerWidth);
}

// The size and row of every shown header item but the views (whose width
// the links change), the spacer (which takes what is left) and /squads's
// summary line (which takes the spacer's place: see lines()).
function layout(bar) {
  var out = [];
  Array.prototype.forEach.call(bar.children, function (c) {
    if (c.matches("nav.views, .spacer, .summary") || c.hidden || getComputedStyle(c).display === "none") return;
    var r = c.getBoundingClientRect();
    if (r.width >= 2) out.push([c, r.width, (r.top + r.bottom) / 2]);
  });
  return out;
}

function spare(bar) {
  var s = bar.querySelector(":scope > .spacer");
  return s && getComputedStyle(s).display !== "none" ? s.getBoundingClientRect().width : null;
}

// The lines of /squads's summary, null when it isn't shown. It fills the row
// instead of the spacer (css/010-header.css) and gives up room by wrapping:
// a link may take its room while it keeps to two lines (or the lines it had).
function lines(bar) {
  var s = bar.querySelector(":scope > .summary");
  if (!s || s.hidden || getComputedStyle(s).display === "none") return null;
  var lh = parseFloat(getComputedStyle(s).lineHeight) || 16;
  return Math.round(s.getBoundingClientRect().height / lh);
}

function fits(bar, base) {
  if (document.documentElement.scrollWidth > screenWidth()) return false;
  var views = bar.querySelector("nav.views");
  if (views && base.views !== null && Math.abs(views.getBoundingClientRect().top - base.views) > 4) return false;
  var now = layout(bar);
  if (now.length !== base.items.length) return false;
  for (var i = 0; i < now.length; i++) {
    if (now[i][0] !== base.items[i][0] || now[i][1] < base.items[i][1] - 0.5 || Math.abs(now[i][2] - base.items[i][2]) > 4) return false;
  }
  var l = lines(bar);
  if (l !== null && base.lines !== null && l > Math.max(2, base.lines)) return false;
  var s = spare(bar);
  return s === null || base.spare === null || s >= Math.min(SPARE, base.spare);
}

// Show the links that fit, the current page's first. Layout reads only.
export function fit() {
  var bar = document.querySelector("header.top .bar");
  if (!bar || !links.length) return;
  links.forEach(function (n) { n.a.classList.add("plugin-nav-nofit"); });
  if (window.matchMedia && window.matchMedia(PHONE_QUERY).matches) return; // never in a phone's row
  var views = bar.querySelector("nav.views");
  var base = { items: layout(bar), spare: spare(bar), lines: lines(bar), views: views ? views.getBoundingClientRect().top : null };
  var overflowBefore = document.documentElement.scrollWidth > screenWidth();
  var order = links.filter(function (n) { return n.a.getAttribute("aria-current") === "page"; })
    .concat(links.filter(function (n) { return n.a.getAttribute("aria-current") !== "page"; }));
  order.forEach(function (n) {
    n.a.classList.remove("plugin-nav-nofit");
    if (overflowBefore || !fits(bar, base)) n.a.classList.add("plugin-nav-nofit");
  });
}

function fitSoon() {
  if (fitQueued) return;
  fitQueued = true;
  requestAnimationFrame(function () { fitQueued = false; fit(); });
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
  window.addEventListener("resize", fitSoon);
  var head = document.querySelector("header.top");
  if (head && window.MutationObserver) {
    new MutationObserver(fitSoon).observe(head, { attributes: true, attributeFilter: ["class"] });
    // A count or button that changes outside a board render (the Inbox,
    // Triage and Requests counts) can take the link's room: fit again. fit()
    // only toggles the links' classes, which this doesn't watch.
    var bar = head.querySelector(".bar");
    if (bar) new MutationObserver(fitSoon).observe(bar, { subtree: true, childList: true, characterData: true,
                                                         attributes: true, attributeFilter: ["hidden"] });
  }
  if ($("live") && document.fonts && document.fonts.ready) document.fonts.ready.then(fitSoon);
}

feature({ name: "plugin-pages", order: 600, bind: bind, render: render });
