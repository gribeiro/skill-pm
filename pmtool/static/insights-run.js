// PM local board: the analyst's run on the Insights page (docs/design/
// insights-2.md, sections 5.5, 7 and 8; the store's run: docs/insights-
// store.md, 3.1 and 3.4): the page head's sentence (who wrote the insights,
// when, from what) and Look again; the band under it while a run reads the
// project or after one failed; the box that says what the analyst does
// before it has written anything; the line for a run that found nothing.
//   buildRun(head, acts)     the band, the box and the line (returned) and
//                            Look again (into `acts`)
//   paintRun(d, caps, reload) from GET /api/insights/<project>/current
// "Look again" and "Write insights now" start a run
// (POST /api/insights/<project>/run, insights-analyst-run). When this pm
// has no such route (probed by insights-react.js) they are off, and the
// page says so in its own words instead of failing on a click.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { getPref, onPref } from "/prefs.js";
import { say } from "/undo.js";
import { dayTime, plural } from "/insights-receipts.js";
import { OFF_REACT } from "/insights-react.js";

export var NONE_YET = "Conclusions about how this project goes, written by an AI analyst from the project's own records. None yet.";
export var NOT_HERE = "Insights can't be written from this board yet: the analyst that writes them comes with a newer version of pm. " +
  "Until then, the findings below are what pm counts from the same records.";
var RUN_OFF = "Insights can't be written from this board yet: looking again comes with a newer version of pm.";
var BOTH_OFF = "This board shows the insights but can't change them yet: looking again, acting on an insight, " +
  "dismissing it and marking it wrong come with a newer version of pm.";
var WHAT = "The analyst reads this project's sprints, QA reports, knowledge base and the findings below, and writes three to " +
  "five conclusions: what keeps happening, why, and what to change, each with the records it rests on.";
var WHEN = "It runs by itself when a sprint closes. It only writes here: it cannot change tasks, settings or code. " +
  "It uses the same model and budget as the assistant behind Ask the PM.";
var OFF = "The analyst uses the assistant, which is off for this project (the project setting assistant.enabled). " +
  "Turn it on with pm prefs set assistant.enabled true.";

var sub, again, againOff, band, bandText, bandSub, retry, box, boxBtn, boxHint, nothing, reloadFn = null;
var last = null, lastCaps = null, timer = null, starting = false;

function button(text, cls, onClick) {
  var b = el("button", cls, text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

export function buildRun(subEl, acts) {
  sub = subEl;
  again = button("Look again", "ins-again", function () { start(again); });
  again.id = "ins-again";
  // Why Look again or the insights' own controls are off, once for the
  // page (every control that is off names it with aria-describedby).
  againOff = el("p", "ins-off ins-page-off");
  againOff.id = "ins-off";
  againOff.hidden = true;
  acts.classList.add("ins-head-acts");
  acts.append(again);

  band = el("div", "ins-run");
  band.id = "ins-run";
  band.hidden = true;
  bandText = el("span", "ins-run-text");
  bandSub = el("span", "ins-run-sub");
  var p = el("p");
  p.append(bandText, bandSub);
  retry = button("Try again", "ins-retry", function () { start(retry); });
  band.append(el("span", "ins-pulse"), p, retry);

  box = el("div", "ins-empty");
  box.id = "ins-empty";
  box.hidden = true;
  boxBtn = button("Write insights now", "primary", function () { start(boxBtn); });
  boxBtn.id = "ins-write";
  boxHint = el("p", "hint");
  boxHint.id = "ins-empty-hint";
  boxBtn.setAttribute("aria-describedby", boxHint.id);
  box.append(el("p", null, WHAT), boxBtn, boxHint);

  nothing = el("p", "ins-nothing");
  nothing.hidden = true;
  onPref("assistant.enabled", function () { if (last !== undefined && reloadFn) paintRun(last, lastCaps, reloadFn); });
  return [againOff, band, box, nothing];
}

function age(iso) {
  var s = (Date.now() - Date.parse(iso)) / 1000;
  if (!(s >= 60)) return "less than a minute";
  if (s < 3600) return plural(Math.round(s / 60), "minute");
  if (s < 86400 * 1.5) return plural(Math.round(s / 3600), "hour");
  return plural(Math.round(s / 86400), "day");
}

// "24 sprints, 7 QA reports, 36 knowledge base entries and the 5 findings
// below": what pm counted for the run (its `sources`).
function read(src) {
  src = src || {};
  var bits = [];
  if (src.sprints) bits.push(plural(src.sprints, "sprint"));
  if (src.qa_reports) bits.push(plural(src.qa_reports, "QA report"));
  if (src.kb_entries) bits.push(plural(src.kb_entries, "knowledge base entry", "knowledge base entries"));
  if (src.findings) bits.push(src.findings === 1 ? "the finding below" : "the " + src.findings + " findings below");
  if (!bits.length) return "the project's records";
  return bits.length < 2 ? bits[0] : bits.slice(0, -1).join(", ") + " and " + bits[bits.length - 1];
}

function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

function headSentence(d) {
  var run = d && d.run, n = d ? (d.insights || []).length : 0;
  if (!d) return [""];
  if (!run) return [NONE_YET];
  if (!n) return [NONE_YET.replace(" None yet.", "")];
  return [plural(n, "conclusion"), " the analyst, an AI, drew on " + dayTime(run.ended || run.started) + " from " +
          read(run.sources) + ". Every figure links to where it comes from."];
}

export function paintRun(d, caps, reload) {
  last = d;
  lastCaps = caps;
  reloadFn = reload;
  var parts = headSentence(d), key = parts.join("");
  if (sub.dataset.text !== key) {
    sub.dataset.text = key;
    sub.replaceChildren();
    if (parts.length > 1) sub.append(el("strong", null, parts[0]), parts[1]); else sub.append(parts[0]);
  }
  if (!d) { band.hidden = box.hidden = nothing.hidden = again.hidden = true; againOff.hidden = true; return; }
  var run = d.run, latest = d.latest, newer = latest && (!run || latest.id !== run.id) ? latest : null;
  var running = !!(newer && newer.state === "running"), failed = !!(newer && newer.state === "failed");
  var canRun = !!(caps && caps.run), assistantOff = getPref("assistant.enabled", true, state.project) === false;
  var shown = !!(run && (d.insights || []).length), canReact = !!(caps && caps.react);
  var why = !caps || !shown ? "" : !canRun && !canReact ? BOTH_OFF : !canRun ? RUN_OFF : !canReact ? OFF_REACT : "";
  if (caps && shown && assistantOff) why = (why ? why + " " : "") + OFF;

  // The band: reading now, or stopped.
  band.hidden = !running && !failed;
  band.dataset.state = running ? "running" : failed ? "failed" : "";
  band.setAttribute("role", failed ? "alert" : "status");
  var shownAt = run ? dayTime(run.ended || run.started) : "";
  if (running) {
    setText(bandText, "The analyst is reading the project" + (newer.activity ? ": " + newer.activity : "") + ". ");
    setText(bandSub, "Started " + age(newer.started) + " ago. " + (run && (d.insights || []).length
      ? "The insights below are from " + shownAt + "; the new ones replace them when it finishes."
      : "Its insights show here when it finishes."));
  } else if (failed) {
    setText(bandText, "The analyst stopped before it finished: " + String(newer.reason || "no reason was given").replace(/\.$/, "") + ". ");
    setText(bandSub, "Nothing it wrote was kept." + (run && (d.insights || []).length ? " The insights below are from " + shownAt + "." : ""));
  }
  retry.hidden = !failed;
  retry.disabled = !canRun || assistantOff;
  if (retry.disabled) retry.setAttribute("aria-describedby", "ins-off"); else retry.removeAttribute("aria-describedby");

  // The head's button: Look again once something was written.
  var first = !run;
  again.hidden = first;
  again.disabled = running || !canRun || assistantOff || starting;
  again.title = running ? "The analyst is already reading" : "";
  setText(againOff, why);
  againOff.hidden = !why;
  if (why && again.disabled) again.setAttribute("aria-describedby", againOff.id); else again.removeAttribute("aria-describedby");

  // Nothing written yet: what the analyst is and does.
  box.hidden = !first || running;
  boxBtn.hidden = failed;
  boxBtn.disabled = !canRun || assistantOff || starting;
  setText(boxHint, !caps ? WHEN : !canRun ? NOT_HERE : assistantOff ? OFF : WHEN);
  nothing.hidden = !(run && !(d.insights || []).length);
  setText(nothing, run ? "The analyst found nothing worth a conclusion on " + dayTime(run.ended || run.started).split(" at ")[0] + "." : "");

  if (timer) clearTimeout(timer);
  timer = running ? setTimeout(function () { if (last === d) paintRun(d, lastCaps, reloadFn); }, 30000) : null;
}

function start(from) {
  if (starting || !lastCaps || !lastCaps.run) return;
  starting = true;
  from.disabled = true;
  api("POST", "/api/insights/" + enc(state.project) + "/run", {}).then(function () {
    starting = false;
    say("The analyst is reading the project");
    if (reloadFn) reloadFn();
  }, function (err) {
    starting = false;
    from.disabled = false;
    say(err.status === 409 ? "The analyst is already reading the project" : errorText("Couldn't start the analyst: ", err));
    if (reloadFn) reloadFn();
  });
}

feature({ name: "insights-run", order: 541 });
