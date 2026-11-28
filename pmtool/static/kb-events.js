// PM local board: the knowledge base's events in the Activity feed, and its
// G key (pmtool/kb.py, `pm kb`; docs/kb/design.md section 8; the page is the
// built-in plugin's, pmtool/plugins/builtin/kb/static/kb.js).
//   - kb_add, kb_attempt and kb_outcome get a sentence; while the knowledge
//     base page is on the board (the plugin mounted and on for the project)
//     their feed row is a link that opens the entry. They are logged
//     project-wide with no task id and change no board row (board: false);
//   - kb_edit, kb_link, kb_unlink, kb_remove, kb_restore and kb_purge are
//     quiet: no feed row (the entry's own history has them);
//   - G then K opens the page: the plugin turns the key on and off with
//     knowledgeKey() as it adds and drops the page, so the key is there
//     exactly when the page is (its shortcuts row: shortcuts/700-kb.html).
import { $, ALL, applyRoute, eventKind, feature, state } from "/core.js";
import { dropGoKey, goKey } from "/go-keys.js";
import { pageView, routeUrl } from "/route.js";

var PATH = "/kb";
var links = {};        // event id -> {project, entry}, from the sentences
var keyRun = null;

function entry(d) { return d.entry || ""; }

function note(ev, d) {
  if (ev && ev.id && d.entry) links[ev.id] = { project: ev.project || "", entry: d.entry };
}

eventKind("kb_add", { board: false, sentence: function (d, T, ev) {
  note(ev, d);
  return ["Added " + (d.kind === "page" ? "page " : "knowledge entry ") + (d.title || entry(d))];
} });
eventKind("kb_attempt", { board: false, sentence: function (d, T, ev) {
  note(ev, d);
  return ["Attempt " + (d.attempt || "") + " on " + entry(d) + (d.status ? ": " + d.status : "")];
} });
eventKind("kb_outcome", { board: false, sentence: function (d, T, ev) {
  note(ev, d);
  return ["Attempt " + (d.attempt || "") + " on " + entry(d) + (d.corrects ? " corrected to " : ": ") + (d.status || "")];
} });
eventKind("kb_edit", { quiet: true });
eventKind("kb_link", { quiet: true });
eventKind("kb_unlink", { quiet: true });
eventKind("kb_remove", { quiet: true });
eventKind("kb_restore", { quiet: true });
eventKind("kb_purge", { quiet: true });

// The URL of an entry on the page: /kb?project=P#entry=SLUG (the hash also
// names the project when the board shows all of them).
export function entryUrl(project, slug) {
  var view = pageView(PATH);
  var base = view ? routeUrl(view) : PATH;
  var h = "entry=" + encodeURIComponent(slug);
  if (state.project === ALL && project) h += "&project=" + encodeURIComponent(project);
  return base + "#" + h;
}

// In-page navigation that keeps the hash (go() and data-route drop it).
export function openUrl(url) {
  try { history.pushState(null, "", url); } catch (e) { window.location.assign(url); return; }
  applyRoute();
  window.dispatchEvent(new Event("kb-route"));
}

// ------------------------------------------------------------ feed rows

function upgrade() {
  var list = $("activity-list");
  if (!list || !pageView(PATH)) return;
  list.querySelectorAll("div.feed-row[data-ev]").forEach(function (box) {
    var l = links[box.dataset.ev];
    if (!l) return;
    var a = document.createElement("a");
    a.className = box.className + " kb-feed-link";
    a.dataset.ev = box.dataset.ev;
    if (box.dataset.tone) a.dataset.tone = box.dataset.tone;
    a.href = entryUrl(l.project, l.entry);
    a.title = "Open " + l.entry + " in the knowledge base";
    a.append.apply(a, Array.prototype.slice.call(box.childNodes));
    a.addEventListener("click", function (e) {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      var aside = $("activity");
      if (aside && aside.classList.contains("open") && $("activity-close")) $("activity-close").click();
      openUrl(entryUrl(l.project, l.entry));
    });
    box.replaceWith(a);
  });
}

// ------------------------------------------------------------ G then K

function openPage() {
  var view = pageView(PATH);
  if (view) openUrl(routeUrl(view));
}

// The plugin's switch: on while its page is on the board.
export function knowledgeKey(on) {
  if (on && !keyRun) {
    keyRun = openPage;
    goKey("k", "Knowledge base", keyRun);
    // The feed may have drawn its kb rows before the page was added (the
    // plugin mounts after the first poll): make those rows links now.
    upgrade();
  } else if (!on && keyRun) {
    dropGoKey("k", keyRun);
    keyRun = null;
  }
}

function bind() {
  var list = $("activity-list");
  if (list && window.MutationObserver) new MutationObserver(upgrade).observe(list, { childList: true });
}

feature({ name: "kb-events", order: 700, bind: bind, render: upgrade });
