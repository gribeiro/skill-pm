// PM local board: a squad's own page head (/squad/<name>;
// docs/design/squads.md section 9). The crumb (Squads / name) gets the
// lead's state as a badge beside the name and, at its right, the same
// action group as the squad's row on the Squads page: the state's one
// action (Answer, Resume, Start, See why), Messages (squad-thread-entry.js's
// crumb button, moved into the group), Stop while the lead runs, Archive
// (squad-archive.js's). Under the head, the lead panel: "Lead" and since
// when, the state's sentence (task titles open their sheet, the lead's
// question in its words) and the facts line (last active, spend, turns,
// budget, refused commands: their names a tap away). The Stop and Archive
// confirms and what came of an action open inside the panel. The words are squad-state.js's, the
// actions squad-lead-actions.js's: nothing is copied from the list. An
// archived squad keeps its banner (squad-archive-page.js) in the panel's
// place; the board below is unchanged. Updated in place on every render,
// so a poll moves nothing and focus stays on the action.
import { $, ALL, SUPERVISOR, el, feature, state } from "/core.js";
import { questionFor } from "/squad-thread-data.js";
import { isArchived } from "/squad-archive-data.js";
import { facts, leadView, panelSince } from "/squad-state.js";
import { paintActions } from "/squad-lead-actions.js";
import { archiveFoot } from "/squad-archive.js";
import { sayParts } from "/squads.js";
import { paintTypeHead } from "/squad-type.js";

var h = null;   // the head's nodes, made once
var refusedOpen = false;   // the refused commands' names shown (a tap)

function current() {
  var n = state.squad;
  return state.view === "board" && n && n !== ALL && n !== SUPERVISOR && !state.squadMissing ? n : null;
}

function rowOf(name) {
  return state.squadRows.filter(function (r) { return r.name === name && !r.supervisor; })[0] || null;
}

function build() {
  h = { name: null };
  h.word = el("span", "badge sq-word sq-head-word");
  h.word.id = "sq-head-word";
  h.word.hidden = true;
  h.acts = el("span", "sq-acts sq-head-acts");
  h.acts.setAttribute("role", "group");
  h.acts.hidden = true;
  var st = $("crumb-status");
  st.after(h.word);
  $("crumb").append(h.acts);
  h.panel = el("section", "sq-head-panel");
  h.panel.id = "sq-head-panel";
  h.panel.hidden = true;
  var top = el("p", "sq-head-top"), label = el("span", "sq-head-label", "Lead");
  label.id = "sq-head-label";
  h.since = el("span", "sq-since sq-head-since");
  top.append(label, " ", h.since);
  h.panel.setAttribute("aria-labelledby", "sq-head-label");
  h.say = el("p", "sq-say sq-head-say");
  h.say.id = "sq-head-say";
  h.panel.setAttribute("aria-describedby", "sq-head-word sq-head-say");
  h.facts = el("p", "sq-meta meta-line sq-head-facts");
  h.refused = el("p", "sq-refused-list");
  h.refused.id = "sq-refused-list";
  h.refused.hidden = true;
  h.conf = el("div", "sq-conf sq-head-conf");
  h.panel.append(top, h.say, h.facts, h.refused, h.conf);
  $("goal").after(h.panel);
}

// Children of `node` rebuilt only when `sig` changed; a focused task link
// inside gets its focus back.
function fill(node, sig, build) {
  if (node.dataset.sig === sig) return;
  var a = document.activeElement, k = a && node.contains(a) ? a.dataset.slug || a.dataset.key || "" : null;
  node.dataset.sig = sig;
  node.replaceChildren.apply(node, build());
  if (k) {
    var back = node.querySelector('[data-slug="' + CSS.escape(k) + '"], [data-key="' + CSS.escape(k) + '"]');
    if (back) back.focus({ preventScroll: true });
  }
}

function factParts(list) {
  var out = [];
  list.forEach(function (f) {
    if (out.length) out.push(el("span", "sr-only", ", "));
    out.push(f.title ? refusedButton(f) : el("span", null, f.text));
  });
  return out;
}

// "2 commands refused": the names were only in a tooltip, out of reach of
// a finger; a tap (or Enter) shows them on a line under the facts.
function refusedButton(f) {
  var b = el("button", "sq-refused", f.text);
  b.type = "button";
  b.title = f.title;
  b.dataset.key = "sq-refused";
  b.setAttribute("aria-controls", "sq-refused-list");
  b.setAttribute("aria-expanded", String(refusedOpen));
  b.addEventListener("click", function () {
    refusedOpen = !refusedOpen;
    b.setAttribute("aria-expanded", String(refusedOpen));
    h.refused.hidden = !refusedOpen;
  });
  return b;
}

// Another squad's page (the Squad filter): its buttons and lines go.
function forget() {
  [].slice.call(h.acts.querySelectorAll(":scope > .sq-act, :scope > .sq-stop, :scope > .sq-arch-btn"))
    .forEach(function (n) { n.remove(); });
  h.conf.replaceChildren();
  h.say.dataset.sig = h.facts.dataset.sig = "";
  refusedOpen = false;
}

// Messages first (the state's action goes before it), Archive last.
function place(name) {
  var msg = $("crumb").querySelector(".sq-crumb-btn");
  if (msg && msg.parentNode !== h.acts) {
    var act = h.acts.querySelector(":scope > .sq-act");
    if (act) act.after(msg); else h.acts.prepend(msg);
  }
  var f = archiveFoot(name);
  if (f.btn.parentNode !== h.acts || h.acts.lastElementChild !== f.btn) h.acts.append(f.btn);
  if (f.node.parentNode !== h.conf) h.conf.append(f.node);
}

function hide() {
  var crumb = $("crumb");
  crumb.classList.remove("sq-head");
  h.word.hidden = h.acts.hidden = h.panel.hidden = true;
  // Messages back where it was, at the crumb's end.
  var msg = h.acts.querySelector(".sq-crumb-btn");
  if (msg) crumb.append(msg);
}

export function paintHead() {
  if (!state.ready) return;
  var name = current();
  if (!name && !h) return;
  if (!h) build();
  var r = name ? rowOf(name) : null;
  // An archived squad (no live row) keeps the crumb's "Archived" and its
  // banner; a row not loaded yet shows nothing new.
  if (!r || isArchived(name)) { hide(); return; }
  if (h.name !== name) { forget(); h.name = name; }
  var had = (h.acts.contains(document.activeElement) || h.panel.contains(document.activeElement));
  var now = Date.now(), v = leadView(r, questionFor(name), now);
  $("crumb").classList.add("sq-head");
  h.word.hidden = h.acts.hidden = h.panel.hidden = false;
  if (h.word.textContent !== v.word) h.word.textContent = v.word;
  h.word.dataset.tone = v.tone;
  h.word.dataset.state = v.key;
  if (v.live) h.word.dataset.live = ""; else delete h.word.dataset.live;
  h.acts.setAttribute("aria-label", "Actions for squad " + name);
  h.panel.dataset.state = v.key;
  if (v.rule) h.panel.dataset.act = v.rule; else delete h.panel.dataset.act;
  var since = panelSince(v);
  if (h.since.textContent !== since) h.since.textContent = since;
  fill(h.say, JSON.stringify(v.sentence), function () { return sayParts(v.sentence); });
  var list = facts(r, v.key, now);
  fill(h.facts, JSON.stringify(list), function () { return factParts(list); });
  var names = list.filter(function (f) { return f.title; }).map(function (f) { return f.title; })[0] || "";
  if (h.refused.textContent !== names) h.refused.textContent = names;
  h.refused.hidden = !(names && refusedOpen);
  place(name);
  paintActions(r, v, { acts: h.acts, conf: h.conf });
  paintTypeHead(r, h);   // "Type research" in the top line, its text a click away
  // A state change took the focused button away: Messages, never the page.
  if (had && (!document.activeElement || document.activeElement === document.body)) {
    var m = h.acts.querySelector(".sq-crumb-btn");
    if (m) m.focus({ preventScroll: true });
  }
}

feature({ name: "squad-page-head", order: 836, render: paintHead, ui: { paintSquadHead: paintHead } });
