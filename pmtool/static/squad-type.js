// PM local board: a squad's type on the Squads list and the squad's page
// (docs/squad-types.md; docs/design/squads.md section 19). The words are
// squad-type-words.js's; this module draws them:
//   - on a list row (squads.js), a quiet tag with the type's name beside
//     the squad's name (none for `build`, the type of every squad that
//     names none);
//   - on the squad's page (squad-page-head.js), "Type research" at the end
//     of the lead panel's top line: a button (aria-expanded) that opens the
//     type as you would accept it: where it comes from, its digest (short;
//     full in its title and Copy), what it delivers, how it is reviewed,
//     what it asks for, and its Lead, Worker and Done when text, fetched
//     once per version from the squad-types read and drawn as text only;
//   - in both, where refusals show (under the actions), why the lead won't
//     start or resume because of its type, with the command to run in a
//     terminal and Copy (the board can't accept a type or grant a tool).
// The open disclosure survives polls; the button is never rebuilt, and a
// focused Copy inside the box gets its focus back when the box is redrawn.
import { api, el, enc, feature, state } from "/core.js";
import { command, copyCommand } from "/squad-lead-actions.js";
import { badgeWord, facts, notes, shortDigest } from "/squad-type-words.js";

var open = {};    // [project, squad name] -> its disclosure is open
var texts = {};   // [project, type name, origin, path] -> fetched text

function textKey(project, t) { return JSON.stringify([project, t.name, t.origin, t.path]); }

// ------------------------------------------------------------ the lines

// The type's lines in a squad's `conf` (under the actions), after the
// cap note and what came of an action; rebuilt only when they change. The
// first line that stops a launch describes the state's Start or Resume,
// disabled while it stops it (lead_controls.type_refusal; `id` is unique
// to this holder), so the reason is that line, not a second one.
function paintNotes(squad, t, conf, acts, id) {
  var list = notes(squad, t);
  describe(acts, list.some(function (x) { return x.bad; }) ? id : "");
  var have = [].slice.call(conf.querySelectorAll(":scope > .sq-type-note"));
  if (have.map(function (n) { return n.dataset.sig; }).join("\n") === list.map(function (x) { return JSON.stringify(x); }).join("\n")) return;
  var a = document.activeElement, back = a && have.some(function (n) { return n.contains(a); }) ? a.getAttribute("aria-label") : null;
  have.forEach(function (n) { n.remove(); });
  var after = [].slice.call(conf.children).filter(function (n) {
    return n.classList.contains("sq-cap") || n.classList.contains("sq-act-note");
  }).pop();
  var first = true;
  list.forEach(function (x) {
    var p = el("p", "sq-line sq-type-note" + (x.bad ? " sq-bad" : ""));
    if (x.bad && first) { p.id = id; first = false; }
    p.dataset.sig = JSON.stringify(x);
    p.dataset.key = x.key;
    p.append(el("span", null, x.text));
    if (x.fix) p.append(" ", command(x.fix));
    if (after) after.after(p); else conf.prepend(p);
    after = p;
  });
  if (back) {
    var b = [].filter.call(conf.querySelectorAll(".sq-type-note button"), function (n) { return n.getAttribute("aria-label") === back; })[0];
    if (b) b.focus({ preventScroll: true });
  }
}

// The state's Start or Resume, refused because of its type, is described
// by the type's line; any other action is not.
function describe(acts, id) {
  var act = acts && acts.querySelector(":scope > .sq-act");
  if (!act) return;
  var want = id && act.dataset.refused === "type" ? id : "";
  if ((act.getAttribute("aria-describedby") || "") === want) return;
  if (want) act.setAttribute("aria-describedby", want); else act.removeAttribute("aria-describedby");
}

function safeId(name) { return String(name).replace(/[^\w-]/g, "_"); }

// ------------------------------------------------------------ the list row

// The tag beside the squad's name, and the lines under its actions.
export function paintTypeRow(r, p) {
  var t = r.type || null, word = badgeWord(t);
  var tag = p.name.querySelector(":scope > .sq-type");
  if (word && !tag) {
    tag = el("span", "tag sq-type");
    var sr = el("span", "sr-only", "type "), w = el("span", "sq-type-word");
    tag.append(sr, w);
    p.name.append(" ", tag);
  }
  if (tag && !word) { tag.remove(); tag = null; }
  if (tag) {
    var wn = tag.querySelector(".sq-type-word");
    if (wn.textContent !== word) wn.textContent = word;
    tag.title = "Squad type " + word + ": its text is on the squad's page";
  }
  paintNotes(r.name, t, p.conf, p.acts, "sq-type-why-" + safeId(r.name));
}

// ------------------------------------------------------------ the squad's page

function fetchText(t, project, key) {
  var name = t.name, have = texts[key];
  if (have && (have.state === "loading" || have.digest === (t.digest || null))) return;
  var mine = texts[key] = { digest: t.digest || null, state: "loading" };
  api("GET", "/api/squad-types/" + enc(name) + "?project=" + enc(project)).then(function (d) {
    if (texts[key] !== mine) return;
    mine.state = "ok";
    mine.data = d && d.type;
    // The file changed between the squads read and this one: the next poll
    // brings the row's new digest, and this text is kept for it.
    if (mine.data && mine.data.digest !== mine.digest) mine.digest = mine.data.digest;
    repaint();
  }, function (err) {
    if (texts[key] !== mine) return;
    mine.state = "error";
    mine.error = (err && err.message) || "it didn't load";
    repaint();
  });
}

var last = null;   // what paintTypeHead drew last, to draw again
function repaint() { if (last && last.project === state.project) paintTypeHead(last.r, last.h); }

function head(h) {
  if (h.type) return h.type;
  var x = h.type = {};
  x.wrap = el("span", "sq-type-head");
  x.btn = el("button", "sq-type-btn");
  x.btn.type = "button";
  x.btn.id = "sq-type-btn";
  x.btn.setAttribute("aria-controls", "sq-type-box");
  x.btn.setAttribute("aria-expanded", "false");
  x.key = el("span", "sq-type-key", "Type");
  x.tag = el("span", "tag sq-type");
  x.caret = el("span", "sq-type-caret");
  x.caret.setAttribute("aria-hidden", "true");
  x.btn.append(x.key, " ", x.tag, x.caret);
  x.wrap.append(x.btn);
  h.panel.querySelector(".sq-head-top").append(x.wrap);
  x.box = el("div", "sq-type-box");
  x.box.id = "sq-type-box";
  x.box.setAttribute("role", "region");
  x.box.hidden = true;
  h.panel.insertBefore(x.box, h.conf);
  x.btn.addEventListener("click", function () {
    if (!last || last.project !== state.project) return;
    var squadKey = JSON.stringify([last.project, h.name]), t = last.r.type;
    open[squadKey] = !open[squadKey];
    // Ask again when a disclosure whose text failed is reopened.
    var typeKey = t && textKey(last.project, t);
    if (open[squadKey] && texts[typeKey] && texts[typeKey].state === "error") delete texts[typeKey];
    repaint();
  });
  return x;
}

function factNode(f) {
  var dt = el("dt", null, f[0]), dd = el("dd");
  if (f[2] === "digest") {
    var code = el("code", "sq-type-digest", shortDigest(f[1]));
    code.title = f[1];
    var b = el("button", "quiet sq-copy", "Copy");
    b.type = "button";
    b.dataset.key = "sq-type-digest";
    b.setAttribute("aria-label", "Copy the digest " + f[1]);
    b.addEventListener("click", function () { copyCommand(f[1], b); });
    dd.append(code, " ", b);
  } else if (f[2] === "code") {
    dd.append(el("code", null, f[1]));
  } else {
    dd.append(f[1]);
  }
  if (f[3]) dd.append(", ", el("code", "sq-type-path", f[3]));
  return [dt, dd];
}

function boxParts(t, got) {
  var out = [], full = got && got.state === "ok" ? got.data : null;
  var desc = (full && full.description) || t.description;
  if (desc) out.push(el("p", "sq-type-desc", desc));
  var dl = el("dl", "sq-type-facts");
  facts(t, full).forEach(function (f) { dl.append.apply(dl, factNode(f)); });
  out.push(dl);
  if (!got || got.state === "loading") {
    out.push(el("p", "sq-type-wait", "Loading the type's text…"));
  } else if (got.state === "error") {
    out.push(el("p", "sq-line sq-type-err", "Couldn't load the type's text: " + got.error));
  } else if (full) {
    [["Lead", full.lead], ["Worker", full.worker], ["Done when", full.done_when]].forEach(function (s) {
      out.push(el("h4", "sq-type-h", s[0]), el("div", "sq-type-text", s[1] || ""));
    });
    if (full.masked) out.push(el("p", "sq-type-wait", "Something that looked like a secret was masked in this text; the file itself is unchanged."));
  }
  return out;
}

// The type's line and disclosure in the lead panel `h` (squad-page-head.js),
// and the lines under the panel's actions.
export function paintTypeHead(r, h) {
  var project = state.project, squadKey = JSON.stringify([project, h.name]);
  last = { r: r, h: h, project: project };
  var t = r.type || null, x = head(h);
  x.wrap.hidden = !t || !t.name;
  paintNotes(r.name, t, h.conf, h.acts, "sq-head-type-why");
  if (!t || !t.name) { x.box.hidden = true; return; }
  var isOpen = !!open[squadKey];
  if (x.tag.textContent !== t.name) x.tag.textContent = t.name;
  x.caret.textContent = isOpen ? " ▾" : " ▸";
  x.btn.setAttribute("aria-expanded", String(isOpen));
  x.btn.title = isOpen ? "Hide the type's text" : "Show the type's text";
  x.box.setAttribute("aria-label", "Squad type " + t.name);
  x.box.hidden = !isOpen;
  if (!isOpen) return;
  var unseen = !t.digest && !t.usable;
  var key = textKey(project, t);
  if (!unseen) fetchText(t, project, key);
  var got = unseen ? null : texts[key];
  var sig = JSON.stringify([t, got && got.state, got && got.data && got.data.digest, got && got.error]);
  if (x.box.dataset.sig === sig) return;
  var a = document.activeElement, k = a && x.box.contains(a) ? a.dataset.key : null;
  x.box.dataset.sig = sig;
  x.box.replaceChildren.apply(x.box, unseen
    ? [el("p", "sq-type-wait", "The board has no text for this type: " + (t.problem || "it can't find it").replace(/\.$/, "") + ".")]
    : boxParts(t, got));
  if (k) {
    var back = x.box.querySelector('[data-key="' + CSS.escape(k) + '"]');
    if (back) back.focus({ preventScroll: true });
  }
}

feature({ name: "squad-type", order: 837 });
