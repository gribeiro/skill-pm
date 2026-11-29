// PM local board: the shortcuts dialog's layout (`?`, keys.js). The server
// fills the dialog with one <h3> and <dl class="keys"> per section, merged
// from static/shortcuts/*.html (board_assets.py) in their order. Read top
// to bottom that is a 2,400 px wall, so this sorts the sections into three
// groups, each a heading over its sections in two columns from 1024 px
// (css/050-keys.css):
//   - "Anywhere and on the board": Anywhere, On the board, Needs you list,
//     Command menu;
//   - "Cards": On a card, With cards selected, Quick edits, Move menu,
//     Favourites row;
//   - "Pages and dialogs": every other section in their order, then the
//     plugins' keys (plugins.js's #plugin-keys, moved in when it appears).
// A row of three buttons under the title jumps to a group; the head stays
// put while the groups scroll. In Anywhere the "G then" rows sit together,
// "G then a letter" first. Every row and its text stay as served (tests and
// README_AGENTS.md read them); runs once, at bind: the dialog's content is
// static.
import { $, el, feature } from "/core.js";

var GROUPS = [
  ["keys-g-board", "Anywhere and on the board", ["Anywhere", "On the board", "Needs you list", "Command menu"]],
  ["keys-g-cards", "Cards", ["On a card", "With cards selected", "Quick edits", "Move menu", "Favourites row"]],
  ["keys-g-pages", "Pages and dialogs", null]
];

function groupOf(title) {
  for (var i = 0; i < GROUPS.length - 1; i++) {
    var names = GROUPS[i][2];
    for (var j = 0; j < names.length; j++) {
      if (title === names[j] || title.indexOf(names[j] + " (") === 0) return i;
    }
  }
  return GROUPS.length - 1;
}

// Anywhere: the "G then ..." rows together at the end, "G then a letter" first.
function goRowsTogether(dl) {
  var pairs = [], go = [];
  dl.querySelectorAll(":scope > dt").forEach(function (dt) {
    var dd = dt.nextElementSibling, text = dt.textContent.replace(/\s+/g, " ").trim();
    var pair = [dt, dd && dd.tagName === "DD" ? dd : null];
    if (/^G then /.test(text)) (text === "G then a letter" ? go.unshift(pair) : go.push(pair));
    else pairs.push(pair);
  });
  pairs.concat(go).forEach(function (p) { dl.append(p[0]); if (p[1]) dl.append(p[1]); });
}

// One section: its <h3> becomes an <h4> under the group's heading.
function section(h3, dl) {
  var sec = el("section", "keys-sec");
  var h4 = el("h4", null);
  while (h3.firstChild) h4.append(h3.firstChild);
  h3.remove();
  sec.append(h4, dl);
  return sec;
}

export function layoutHelp() {
  var box = document.querySelector("#shortcuts .shortcuts");
  if (!box || box.querySelector(".keys-body")) return;
  var heads = Array.prototype.slice.call(box.querySelectorAll(":scope > h3"));
  if (!heads.length) return;
  var nav = el("div", "keys-nav");
  nav.setAttribute("role", "group");
  nav.setAttribute("aria-label", "Jump to a group");
  var body = el("div", "keys-body");
  var groups = GROUPS.map(function (g) {
    var s = el("section", "keys-group");
    s.id = g[0];
    s.setAttribute("aria-labelledby", g[0] + "-h");
    var h = el("h3", "keys-group-h", g[1]);
    h.id = g[0] + "-h";
    h.tabIndex = -1;
    var cols = el("div", "keys-cols");
    s.append(h, cols);
    var b = el("button", "quiet", g[1]);
    b.type = "button";
    b.setAttribute("aria-controls", g[0]);
    b.addEventListener("click", function () {
      h.scrollIntoView({ block: "start" });
      h.focus({ preventScroll: true });
    });
    return { box: s, cols: cols, button: b };
  });
  heads.forEach(function (h3) {
    var dl = h3.nextElementSibling;
    if (!dl || dl.tagName !== "DL") return;
    var title = h3.textContent.replace(/\s+/g, " ").trim();
    if (title === "Anywhere") goRowsTogether(dl);
    groups[groupOf(title)].cols.append(section(h3, dl));
  });
  groups.forEach(function (g) {
    if (!g.cols.children.length) return;
    body.append(g.box);
    nav.append(g.button);
  });
  box.append(nav, body);
  // plugins.js appends its "Plugins" keys (#plugin-keys) to the dialog
  // when they load: they join the last group, like any page's section.
  var last = groups[groups.length - 1];
  function adopt() {
    var p = box.querySelector(":scope > #plugin-keys");
    if (!p) return;
    last.cols.append(p);
    if (!last.box.isConnected) { body.append(last.box); nav.append(last.button); }
  }
  adopt();
  if (window.MutationObserver) new MutationObserver(adopt).observe(box, { childList: true });
}

function bind() {
  layoutHelp();
  // Each opening starts at the top.
  var d = $("shortcuts");
  if (d) d.addEventListener("close", function () { var b = d.querySelector(".keys-body"); if (b) b.scrollTop = 0; });
}

feature({ name: "keys-help", order: 81, bind: bind });
