// PM local board: a squad's action group, in its row on the Squads page and
// in its page's head (squad-page-head.js) (docs/design/squads.md sections
// 4.2, 7 and 9; README_AGENTS.md "Starting,
// stopping and resuming a lead from the board"). The state's one action
// (Answer, Resume, Start, See why), then Messages (squad-thread-entry.js),
// Stop while the lead runs, and Archive (squad-archive.js).
//   - Start and Resume: no confirm (the user's decision): one click posts,
//     the button says "Starting…" or "Resuming…" until the row's
//     lead_action is no longer starting or stopping; a second click
//     meanwhile does nothing new and says the first one's state.
//   - Stop: a confirm in place (squad-stop-confirm.js).
//   - What came of it in place under the actions: the answer's
//     action.text, or a refusal's sentence and the command that fixes it.
//   - At a budget or turn cap: the cap note with the exact command to
//     raise it (Resume from here reuses the stored cap).
// Buttons are enabled from the row's lead_controls.can_*.
import { api, el, enc, feature, refresh, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { say } from "/undo.js";
import { openThread } from "/squad-thread.js";
import { questionFor } from "/squad-thread-data.js";
import { setStopper, stopConfirm } from "/squad-stop-confirm.js";

var pending = {};   // name -> {verb, tries, timer}
var notes = {};     // name -> {bad, text, fix, key}
var FOLLOW_MS = 1000, FOLLOW_TRIES = 120;

function url(name, verb) {
  return "/api/squads/" + enc(state.project) + "/" + enc(name) + (verb ? "/" + verb : "");
}

// The row as the server now has it, in the page's list (then a render).
function merge(row) {
  if (!row || !row.name) return;
  var list = state.squadRows;
  for (var i = 0; i < list.length; i++) {
    if (list[i].name === row.name) { list[i] = Object.assign({}, list[i], row); break; }
  }
}

// What came of the row's last action. A refusal stays until the next try;
// a good outcome until the lead's state changes after it (paintActions),
// never on a timer: a line that goes away moves what is under the pointer.
function note(name, bad, text, fix) {
  if (!text) { delete notes[name]; return; }
  notes[name] = { bad: bad, text: text, fix: fix || null };
}

function rerender() { if (ui.render) ui.render(); }

export function busy(name) { return pending[name] ? pending[name].verb : null; }

var DOING = { start: "Starting the lead of squad ", resume: "Resuming the lead of squad ", stop: "Stopping the lead of squad " };

export function run(name, verb) {
  var p = pending[name];
  if (p) {
    // A second click: nothing new; the first one's state, again.
    var n = notes[name];
    announce(n ? n.text : DOING[p.verb] + name + ".");
    return Promise.resolve(null);
  }
  pending[name] = { verb: verb, tries: 0, timer: null };
  note(name, false, "");
  rerender();
  if (verb !== "stop") say(DOING[verb] + name + ".");
  return api("POST", url(name, verb), {}).then(function (res) {
    var a = (res && res.action) || {};
    merge(res && res.squad);
    note(name, false, a.text || "");
    rerender();
    follow(name, a);
    return res;
  }, function (err) {
    delete pending[name];
    var b = err.body || {};
    merge(b.squad);
    note(name, true, b.error || err.message, b.fix);
    announce("Squad " + name + ": " + (b.error || err.message));
    rerender();
    return null;
  });
}

function follow(name, a) {
  var p = pending[name];
  if (!p) return;
  if (a && (a.state === "starting" || a.state === "stopping") && p.tries < FOLLOW_TRIES) {
    p.timer = setTimeout(function () {
      p.tries += 1;
      api("GET", url(name)).then(function (d) {
        var row = d && d.squad;
        merge(row);
        rerender();
        follow(name, (row && row.lead_action) || null);
      }, function () { follow(name, a); });
    }, FOLLOW_MS);
    return;
  }
  delete pending[name];
  if (a && a.ok === false) {
    note(name, true, a.text || "It didn't work.", a.fix);
    announce("Squad " + name + ": " + (a.text || "it didn't work"));
  } else {
    note(name, false, (a && a.text) || "");
    if (p.verb === "stop") say("Stopped the lead of squad " + name + ".");
    announce("Squad " + name + ": " + (p.verb === "stop" ? "stopped" : "running"));
  }
  rerender();
  refresh();
}

// ------------------------------------------------------------ the pieces

export function copyCommand(text, btn) {
  function done(ok) { say(ok ? "Copied: " + text : "Couldn't copy; select the command and copy it."); btn.focus(); }
  function fallback() {
    var area = el("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    area.remove();
    done(ok);
  }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
  else fallback();
}

// A command to run in a terminal: selectable, with Copy (squad-type.js too).
export function command(text, cls) {
  var box = el("span", "sq-cmd " + (cls || "")), code = el("code", null, text), b = el("button", "quiet sq-copy", "Copy");
  b.type = "button";
  b.setAttribute("aria-label", "Copy the command " + text);
  b.addEventListener("click", function () { copyCommand(text, b); });
  box.append(code, b);
  return box;
}

function setLine(holder, key, sig, build) {
  var n = holder.querySelector(":scope > ." + key);
  if (!sig) { if (n) n.remove(); return; }
  if (n && n.dataset.sig === sig) return;
  var fresh = build();
  fresh.classList.add(key);
  fresh.dataset.sig = sig;
  if (n) n.replaceWith(fresh); else holder.prepend(fresh);
}

function button(cls, text) {
  var b = el("button", cls, text);
  b.type = "button";
  return b;
}

// The action group and the lines under it, for row `r` drawn as view `v`
// (squad-state.js leadView) in parts `p` ({acts, conf}).
export function paintActions(r, v, p) {
  var name = r.name, acts = p.acts, a = v.action, mine = busy(name);
  var act = acts.querySelector(":scope > .sq-act");
  if (a && a.kind !== "restore") {
    if (!act || act.dataset.kind !== a.kind) {
      var fresh = button("sq-act", a.label);
      fresh.dataset.kind = a.kind;
      fresh.addEventListener("click", function () { activate(name, fresh); });
      if (act) act.replaceWith(fresh); else acts.prepend(fresh);
      act = fresh;
    }
    var running = !!(mine && mine !== "stop" && a.post);
    var label = running ? a.busy : a.label;
    if (act.textContent !== label) act.textContent = label;
    act.classList.toggle("primary", !!a.primary);
    act.setAttribute("aria-label", label.replace("…", "") + " squad " + name);
    var off = !!running || (a.post && !a.enabled);
    if (off) act.setAttribute("aria-disabled", "true"); else act.removeAttribute("aria-disabled");
    act.title = !a.post || a.enabled || running ? ""
      : a.refused ? "Its type stops it: the line under the actions says what to run in a terminal"
      : "Not now: the board can't " + a.post + " this lead in its current state";
    act.dataset.refused = a.refused && !running ? "type" : "";
  } else if (act) {
    act.remove();
  }
  // Stop, after Messages and before Archive, while the lead runs.
  var stop = acts.querySelector(":scope > .sq-stop"), conf = stopConfirm(name, r);
  var showStop = v.stop && mine !== "stop";
  if (showStop && !stop) {
    stop = button("quiet sq-stop", "Stop");
    stop.setAttribute("aria-label", "Stop the lead of squad " + name);
    stop.setAttribute("aria-expanded", "false");
    stop.addEventListener("click", function () { conf.open(stop, p.conf); });
    acts.insertBefore(stop, acts.querySelector(":scope > .sq-arch-btn"));
  } else if (!showStop && stop) {
    stop.remove();
    stop = null;
  }
  if (stop) stop.setAttribute("aria-expanded", String(conf.isOpen()));
  if (!showStop && conf.isOpen()) conf.close(false);
  conf.update(r);
  if (conf.isOpen() && conf.node.parentNode !== p.conf) p.conf.append(conf.node);
  // The lines under the actions: the cap note, what came of an action.
  var cap = v.cap;
  setLine(p.conf, "sq-cap", cap ? JSON.stringify(cap) : "", function () {
    var box = el("p", "sq-line");
    box.append(el("span", null, cap.text + (cap.fix ? " " : "")));
    if (cap.fix) box.append(command(cap.fix));
    return box;
  });
  var n = notes[name];
  if (n && !n.bad && !mine) {
    if (n.key === undefined) n.key = v.key;
    else if (n.key !== v.key) { delete notes[name]; n = null; }
  }
  setLine(p.conf, "sq-act-note", n ? JSON.stringify(n) : "", function () {
    var box = el("p", "sq-line" + (n.bad ? " sq-bad" : ""));
    box.setAttribute("role", n.bad ? "alert" : "status");
    box.append(el("span", null, n.text));
    if (n.fix) box.append(" ", command(n.fix));
    return box;
  });
  var live = p.conf.querySelector(":scope > .sq-act-note");
  if (live && p.conf.firstChild !== live && !conf.isOpen()) p.conf.prepend(live);
}

function activate(name, b) {
  var r = state.squadRows.filter(function (x) { return x.name === name; })[0];
  var kind = b.dataset.kind;
  if (kind === "answer") { openThread(name, { from: b, question: !!questionFor(name) }); return; }
  if (kind === "see") { openThread(name, { from: b }); return; }
  if (b.getAttribute("aria-disabled") === "true" && !pending[name]) {
    // Refused because of its type: say why (the line under the actions).
    var why = b.dataset.refused && b.getAttribute("aria-describedby");
    var line = why && document.getElementById(why);
    if (line) announce("Squad " + name + ": " + line.textContent);
    return;
  }
  if (!r) return;
  run(name, kind === "start" ? "start" : "resume");
}

setStopper(run);

feature({ name: "squad-lead-actions", order: 833 });
