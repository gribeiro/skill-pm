// PM local board: the theme gallery in Settings > Board. One card per theme
// from GET /api/themes (theme-name.js's listThemes(), the default first):
// a miniature board drawn in that theme's own colours for the current mode
// (the API's preview colours as light-dark() custom properties on the
// card, since a theme's tokens only resolve on <html>; the page's
// color-scheme picks the side, so the cards follow the mode by themselves),
// its fonts and corners, its name
// and credit. The cards are an ARIA radio group: the theme in use is
// checked; arrow keys (Home, End) move, Enter or Space picks, a click
// picks. Picking applies the theme at once and saves it (chooseTheme():
// this device, and the default for a new browser, like the mode), or, with
// "This project" chosen above the cards (theme-scope.js), as the project's
// own theme; the checked card is the theme the chosen scope has.
// Try before you pick: resting on a card (the mouse for a moment, or
// keyboard focus) puts that theme on the whole page (theme-preview.js,
// never saved); moving off the gallery or Esc goes back. The System /
// Light / Dark mode buttons are the first field of Settings > Board
// (settings-board.js), above the other choices; the gallery is last.
import { el, errorText, feature } from "/core.js";
import { fitWords } from "/word-fit.js";
import { announce } from "/keys.js";
import { boardTheme, chooseTheme, listThemes, onThemeChange, projectTheme, themeName } from "/theme-name.js";
import { endPreview, onPreview, previewTheme, previewed, themeInUse } from "/theme-preview.js";
import { onScope, scopeField, scopeProject, syncScope } from "/theme-scope.js";

var HOVER_MS = 450, FOCUS_MS = 300;   // how long a card is rested on before its preview
var grid = null, status = null, cards = [], timer = null, hovered = null;

// The credit's first clause, up to its first URL or "palette from ..."
// ("Based on the Nord palette by Sven Greb (Arctic Ice Studio)"), else the
// author. The card's title has the whole credit.
function creditText(r) {
  var c = String(r.credit || "").split(/(?:https?:\/\/|www\.)/)[0]
    .replace(/,\s*(?:palette|values|latin subset)\b[\s\S]*$/i, "").replace(/[\s,;:(]+$/, "").trim();
  return c ? c.charAt(0).toUpperCase() + c.slice(1) : "By " + r.author;
}

function bar(cls) { return el("span", "tg-m-" + cls); }

// The miniature board: page, a header with the accent mark, two lanes,
// three cards with the three priorities, an in-progress mark, an accent
// button. Decorative: the card's name says which theme it is.
function mini() {
  var m = el("span", "tg-mini");
  m.setAttribute("aria-hidden", "true");
  var head = el("span", "tg-m-head");
  head.append(bar("logo"), bar("line"));
  var lanes = el("span", "tg-m-lanes");
  var a = el("span", "tg-m-lane"), b = el("span", "tg-m-lane");
  a.append(el("span", "tg-m-title", "Aa"), card("p0", "focus"), card("p1", ""));
  b.append(el("span", "tg-m-title", "Ag"), card("p2", "you"), el("span", "tg-m-btn", "Aa"));
  lanes.append(a, b);
  m.append(head, lanes);
  return m;
}

function card(pri, mark) {
  var c = el("span", "tg-m-card");
  c.append(el("span", "tg-m-pri tg-m-" + pri), bar("text"));
  if (mark) c.append(el("span", "tg-m-mark tg-m-" + mark));
  return c;
}

// A theme's bundled fonts (r.fonts, the families of its @font-face rules)
// are fetched only once its card is on screen: until then the card's stacks
// skip them, showing the fallback the theme names next. Opening the gallery
// no longer fetches every theme's font files.
var seen = null;
function onScreen() {
  if (!seen) seen = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      var full = e.target.tpFonts || {};
      Object.keys(full).forEach(function (k) { e.target.style.setProperty("--tp-" + k, full[k]); });
      seen.unobserve(e.target);
    });
  });
  return seen;
}

function unbundled(stack, fams) {
  var rest = stack.split(",").filter(function (f) { return fams.indexOf(f.trim().replace(/^["']|["']$/g, "")) < 0; });
  return rest.join(",").trim() || stack;
}

// The theme's colours (both modes), fonts and corners, as --tp-* on the card.
function paint(node, r) {
  var p = r.preview || {}, lt = p.light || {}, dk = p.dark || {}, style = p.style || {};
  var fams = window.IntersectionObserver ? r.fonts || [] : [], full = {};
  Object.keys(lt).forEach(function (k) {
    node.style.setProperty("--tp-" + k, "light-dark(" + lt[k] + ", " + (dk[k] || lt[k]) + ")");
  });
  Object.keys(style).forEach(function (k) {
    var v = style[k];
    if (!v) return;
    if (fams.length && k.indexOf("font-") === 0 && unbundled(v, fams) !== v) { full[k] = v; v = unbundled(v, fams); }
    node.style.setProperty("--tp-" + k, v);
  });
  if (Object.keys(full).length) { node.tpFonts = full; onScreen().observe(node); }
}

function build(r) {
  var c = el("div", "tg-card");
  c.setAttribute("role", "radio");
  c.dataset.themeId = r.id;
  c.setAttribute("aria-label", r.name);
  var cid = "tg-c-" + r.id, did = "tg-d-" + r.id;
  c.setAttribute("aria-describedby", did + " " + cid);
  var name = el("span", "tg-name", r.name);
  var top = el("span", "tg-top");
  var tag = el("span", "tg-tag");
  tag.setAttribute("aria-hidden", "true");   // aria-checked says it
  top.append(name, tag);
  var credit = el("span", "tg-credit", creditText(r));
  credit.id = cid;
  // What the theme looks like, then who made it. The line on the card ends
  // at a word (clampDesc); the whole description is the hidden twin the
  // card's description reads, and its title.
  var desc = el("span", "tg-desc", r.description || "");
  desc.setAttribute("aria-hidden", "true");
  var full = el("span", "tg-desc-full", r.description || "");
  full.id = did;
  full.hidden = true;
  c.descText = r.description || "";
  c.title = r.name + ": " + (r.description || "") + (r.credit ? "\n" + r.credit : "") + (r.licence ? "\nLicence: " + r.licence : "");
  c.append(mini(), top, desc, credit, full);
  paint(c, r);
  return c;
}

// Two lines of description that end at a word: CSS line-clamp alone puts
// its ellipsis wherever it fits, often mid-word ("ice-blue lanes with an
// ice-…"). Each card gets the most whole words that fit with "…", measured
// against the CSS clamp (which stays as the fallback). Again when the cards
// change width, the page font changes (a theme picked or tried) or a font
// arrives.
var clampKey = "", clampFrame = 0, clampLater = 0;

// The cut is word-fit.js's, shared with the board's one-line ellipses.
function clampDesc(node, text) { fitWords(node, text); }

function clampAll() {
  clampFrame = 0;
  var first = cards[0] && cards[0].querySelector(".tg-desc");
  if (!first || !first.isConnected || !first.clientWidth) return;
  var cs = getComputedStyle(first);
  var key = first.clientWidth + "|" + cs.fontFamily + "|" + cs.fontSize;
  if (key === clampKey) return;
  clampKey = key;
  cards.forEach(function (c) { clampDesc(c.querySelector(".tg-desc"), c.descText); });
}

function clampSoon(again) {
  if (again) {
    clampKey = "";
    clearTimeout(clampLater);
    clampLater = setTimeout(function () { clampKey = ""; clampAll(); }, 500);   // a theme's stylesheet or font may land later
  }
  if (!clampFrame) clampFrame = requestAnimationFrame(clampAll);
}

function cardOf(node) { return node && node.closest ? node.closest(".tg-card") : null; }

// The theme the chosen scope has: the project's own (else the board's,
// which it shows), or the board's.
function scopeTheme() {
  var p = scopeProject();
  return (p && projectTheme(p)) || boardTheme();
}

// Checked, tag and tab stop: after a pick, a preview, a load.
function mark() {
  if (!grid) return;
  syncScope();
  var use = themeInUse(), pv = previewed(), pick = scopeTheme();
  var focus = cardOf(document.activeElement);
  if (focus && !grid.contains(focus)) focus = null;
  cards.forEach(function (c) {
    var id = c.dataset.themeId, on = id === pick;
    if (c.getAttribute("aria-checked") !== String(on)) c.setAttribute("aria-checked", String(on));
    var t = on ? (id === use ? "In use" : "All projects") : id === pv ? "Trying" : "";
    var tag = c.querySelector(".tg-tag");
    if (tag.textContent !== t) tag.textContent = t;
    c.toggleAttribute("data-trying", id === pv);
    var stop = focus ? c === focus : on;
    c.tabIndex = stop ? 0 : -1;
  });
  if (!cards.some(function (c) { return c.tabIndex === 0; }) && cards[0]) cards[0].tabIndex = 0;
  var text = pv ? "Trying " + themeName(pv) + ". Click or Enter keeps it; Esc goes back to " + themeName(use) + "." : "";
  if (status.textContent !== text) status.textContent = text;
}

function pick(c) {
  if (!c) return;
  var id = c.dataset.themeId, p = scopeProject();
  clearTimeout(timer);
  endPreview();
  if (p && id !== projectTheme(p)) {
    chooseTheme(id, p);
    announce("Using the " + themeName(id) + " theme for project " + p);
  } else if (!p && id !== boardTheme()) {
    chooseTheme(id);
    var own = projectTheme();
    announce("Using the " + themeName(id) + " theme" + (own ? " for all projects; this project keeps " + themeName(own) : ""));
  }
  mark();
}

function later(id, ms) {
  clearTimeout(timer);
  timer = setTimeout(function () { previewTheme(id); }, ms);
}

function stopTrying() { clearTimeout(timer); hovered = null; endPreview(); }

// The cards in a row: those level with the first.
function columns() {
  var top = cards.length ? cards[0].offsetTop : 0, n = 0;
  while (n < cards.length && cards[n].offsetTop === top) n++;
  return Math.max(1, n);
}

function onKey(e) {
  var c = cardOf(e.target);
  if (!c || e.altKey || e.ctrlKey || e.metaKey) return;
  var i = cards.indexOf(c), n = cards.length, cols = columns(), to = -1;
  if (e.key === "ArrowRight") to = Math.min(n - 1, i + 1);
  else if (e.key === "ArrowLeft") to = Math.max(0, i - 1);
  else if (e.key === "ArrowDown") to = Math.min(n - 1, i + cols);
  else if (e.key === "ArrowUp") to = Math.max(0, i - cols);
  else if (e.key === "Home") to = 0;
  else if (e.key === "End") to = n - 1;
  else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(c); return; }
  else if (e.key === "Escape") {
    if (!previewed()) return;
    stopTrying();
    e.preventDefault();
    e.stopPropagation();
    return;
  } else return;
  e.preventDefault();
  if (to >= 0 && cards[to] !== c) {
    cards.forEach(function (x) { x.tabIndex = x === cards[to] ? 0 : -1; });
    cards[to].focus();
  }
}

// Esc while the pointer rests on a card ends the preview wherever focus is
// (the line under the cards says so); the grid's onKey handles it on a
// card. The card stays the one hovered, so the preview does not restart
// until the pointer moves to another card. A dialog or menu keeps its Esc.
var docKey = false;
function onDocKey(e) {
  if (e.key !== "Escape" || e.defaultPrevented || !previewed() || !grid || !grid.isConnected) return;
  var t = e.target && e.target.closest ? e.target : null;
  if (t && (cardOf(t) || t.closest("dialog[open], [role=menu], [role=listbox]"))) return;
  var still = hovered;
  stopTrying();
  hovered = still;
  e.preventDefault();
}

function wire() {
  if (!docKey) { docKey = true; document.addEventListener("keydown", onDocKey); }
  grid.addEventListener("keydown", onKey);
  grid.addEventListener("click", function (e) { pick(cardOf(e.target)); });
  grid.addEventListener("pointerover", function (e) {
    var c = cardOf(e.target);
    if (!c || e.pointerType !== "mouse" || c === hovered) return;
    hovered = c;
    later(c.dataset.themeId, HOVER_MS);
  });
  grid.addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") stopTrying(); });
  grid.addEventListener("focusin", function (e) {
    var c = cardOf(e.target);
    if (c) { later(c.dataset.themeId, FOCUS_MS); mark(); }
  });
  grid.addEventListener("focusout", function (e) {
    if (!e.relatedTarget || !grid.contains(e.relatedTarget)) { stopTrying(); setTimeout(mark, 0); }
  });
  onThemeChange(function () { mark(); clampSoon(true); });
  onPreview(function () { mark(); clampSoon(true); });
  onScope(mark);
  if (window.ResizeObserver) new ResizeObserver(function () { clampSoon(false); }).observe(grid);
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", function () { clampSoon(true); });
}

function fill(list) {
  if (seen) seen.disconnect();
  cards = list.map(build);
  grid.replaceChildren.apply(grid, cards);
  grid.setAttribute("aria-busy", "false");
  mark();
  clampSoon(true);
}

// The gallery's field for Settings > Board. Settings > Board puts the
// System / Light / Dark group first in the section, on its own; a
// `modeField` passed here is shown at the gallery's top instead.
export function themeGallery(modeField) {
  var field = el("div", "settings-field tg-field");
  var label = el("p", "settings-label", "Theme");
  label.id = "set-theme-name-label";
  var help = el("p", "muted small settings-help",
    "Colours, fonts and corners for the whole board, each in light and dark. Rest the pointer on a theme, or move to it with the arrow keys, to try it here; click it or press Enter to keep it. Kept on this device, like the mode.");
  help.id = "set-theme-name-help";
  status = el("p", "small tg-status");
  status.setAttribute("role", "status");
  grid = el("div", "tg-grid");
  grid.setAttribute("role", "radiogroup");
  grid.setAttribute("aria-labelledby", label.id);
  grid.setAttribute("aria-describedby", help.id);
  grid.setAttribute("aria-busy", "true");
  grid.append(el("p", "muted small", "Loading themes…"));
  field.append(label, help);
  if (modeField) field.append(modeField);
  field.append(scopeField(), grid, status);
  wire();
  listThemes().then(fill, function (err) {
    grid.setAttribute("aria-busy", "false");
    grid.replaceChildren(el("p", "field-error", "! " + errorText("Couldn't load the themes: ", err)));
  });
  return field;
}

// Focus the theme in use (the command menu's "Theme: show all themes").
export function focusGallery() {
  var c = cards.filter(function (x) { return x.getAttribute("aria-checked") === "true"; })[0] || cards[0];
  if (c && c.offsetParent) { c.focus({ preventScroll: true }); c.scrollIntoView({ block: "nearest" }); return true; }
  return false;
}

feature({ name: "theme-gallery", order: 711, ui: { themeGallery: themeGallery } });
