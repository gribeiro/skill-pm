// PM local board: the transcript viewer, a full-height panel (a modal
// <dialog> built here) over /api/transcript/<project>/<slug>.
//   - header: task title, run (a picker when several runs have one), model,
//     state (Live with the elapsed time, or Finished), counts;
//   - the conversation: agent text as prose, tool calls as one-line rows
//     that expand to their input and (cut) output, errors marked by a label
//     and a border, not by colour alone;
//   - live tail: while the run is open it asks for `after=<next>` every 2 s,
//     backing off to 20 s while nothing comes, and stops once it finished;
//     it follows the end unless the user scrolled up ("Jump to latest");
//   - filter: a search box and All / Tools / Errors; Copy per row;
//   - keys: J/K or arrows between rows, Enter expands, Esc closes;
//   - only the last WINDOW matching rows are in the DOM ("Show earlier"),
//     so a 5,000-item transcript stays quick.
// Transcript text is untrusted: rows are built with el()/textContent only.
import { api, el, enc, errorText, feature } from "/core.js";
import { announce, typing } from "/keys.js";
import { duration } from "/runs.js";
import { addItems, copyText, countsText, model, passes, row, toggle } from "/transcript-items.js";

var WINDOW = 200, PAGE = 1000, FAST = 2000, SLOW = 20000;
var dlg = null, N = {};      // the dialog and its parts by name
var cur = null;              // {project, slug, title, run, gen, ...} of what is shown
var gen = 0, opener = null, timer = null, ticker = null;
var filter = { q: "", only: "all" };
var win = WINDOW, stuck = true, active = null, unseen = 0;

function build() {
  dlg = el("dialog", "tx-dialog");
  dlg.id = "transcript";
  dlg.setAttribute("aria-labelledby", "tx-title");
  var panel = el("div", "tx-panel"), head = el("header", "tx-header");
  var bar = el("div", "sheet-head");
  N.title = el("h2", null, "Transcript");
  N.title.id = "tx-title";
  N.title.tabIndex = -1;
  N.close = el("button", "icon", "×");
  N.close.type = "button";
  N.close.setAttribute("aria-label", "Close transcript");
  bar.append(N.title, N.close);
  var meta = el("div", "tx-meta");
  N.runs = el("select", "tx-runs");
  N.runs.setAttribute("aria-label", "Run");
  N.run = el("span", "tx-run");
  N.model = el("span", "tx-model muted");
  N.state = el("span", "tx-state");
  N.counts = el("span", "tx-counts muted");
  meta.append(N.run, N.runs, N.model, N.state, N.counts);
  var tools = el("div", "tx-tools");
  N.q = el("input", "tx-q");
  N.q.type = "search";
  N.q.placeholder = "Search this transcript";
  N.q.setAttribute("aria-label", "Search this transcript");
  N.q.autocomplete = "off";
  var group = el("div", "tx-only");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Show");
  N.only = [["all", "All"], ["tools", "Tools only"], ["errors", "Errors only"]].map(function (o) {
    var b = el("button", null, o[1]);
    b.type = "button";
    b.dataset.only = o[0];
    b.setAttribute("aria-pressed", o[0] === "all" ? "true" : "false");
    group.append(b);
    return b;
  });
  tools.append(N.q, group);
  N.msg = el("p", "tx-msg");
  N.msg.hidden = true;
  head.append(bar, meta, tools, N.msg);
  N.scroll = el("div", "tx-scroll");
  N.earlier = el("button", "tx-earlier", "Show earlier");
  N.earlier.type = "button";
  N.earlier.hidden = true;
  N.list = el("ol", "tx-list");
  N.list.setAttribute("aria-label", "Transcript items");
  N.empty = el("p", "tx-empty muted");
  N.empty.hidden = true;
  N.scroll.append(N.earlier, N.list, N.empty);
  N.jump = el("button", "tx-jump", "Jump to latest");
  N.jump.type = "button";
  N.jump.hidden = true;
  panel.append(head, N.scroll, N.jump);
  dlg.append(panel);
  document.body.append(dlg);
  wire();
}

// ------------------------------------------------------------ opening

// Open the viewer on run `run` (null: the latest with a transcript) of a task.
export function openTranscript(task, run, from) {
  if (!dlg) build();
  opener = from || document.activeElement;
  cur = { project: task.project, slug: task.slug, title: task.title || task.slug, run: run || null };
  N.title.textContent = "Transcript: " + cur.title;
  filter = { q: "", only: "all" };
  N.q.value = "";
  N.only.forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.only === "all" ? "true" : "false"); });
  load();
  clearInterval(ticker);
  ticker = setInterval(function () { if (dlg.open && cur) tick(); }, 1000);
  if (!dlg.open) { if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", ""); }
  N.title.focus();
}

export function closeTranscript() { if (dlg && dlg.open) dlg.close(); }

function load() {
  stop();
  cur.gen = ++gen;
  cur.m = model();
  cur.next = null;
  cur.data = null;
  cur.loaded = 0;
  win = WINDOW;
  stuck = true;
  unseen = 0;
  active = null;
  N.list.replaceChildren();
  N.jump.hidden = true;
  say("Loading the transcript…");
  page(true);
}

function url() {
  var q = "?limit=" + PAGE + (cur.run ? "&run=" + cur.run : "") + (cur.next ? "&after=" + enc(cur.next) : "");
  return "/api/transcript/" + enc(cur.project) + "/" + enc(cur.slug) + q;
}

// Fetch the next page; `first` while the first load still runs.
function page(first) {
  var g = cur.gen;
  return api("GET", url()).then(function (d) {
    if (!cur || g !== cur.gen) return;
    if (!cur.run && d.run) cur.run = d.run.run;
    cur.data = d;
    var got = (d.items || []).length;
    cur.loaded += got;
    if (d.next) cur.next = d.next;
    var touched = addItems(cur.m, d.items);
    header();
    if (d.state === "missing") { say(d.message + ".", true); render(); return; }
    say("");
    if (first && d.more) { say("Loading… " + cur.loaded.toLocaleString() + " of " + (d.total || 0).toLocaleString() + " items"); }
    update(touched, !first);
    if (d.more) { page(first); return; }
    if (first) say("");
    if (!first && got) announce(got === 1 ? "1 new item" : got + " new items");
    if (d.run && d.run.open) { cur.wasOpen = true; schedule(got ? FAST : Math.min(SLOW, (cur.delay || FAST) * 1.6)); }
    else if (cur.wasOpen) { cur.wasOpen = false; render(); announce("The run finished"); }
  }, function (err) {
    if (!cur || g !== cur.gen) return;
    if (first) say(errorText("Couldn't load the transcript: ", err), true);
    if (cur.data && cur.data.run && cur.data.run.open) schedule(SLOW);
  });
}

function schedule(ms) {
  cur.delay = ms;
  clearTimeout(timer);
  timer = setTimeout(function () {
    if (!dlg.open) return;
    if (document.hidden) { schedule(ms); return; }
    page(false);
  }, ms);
}

function stop() { clearTimeout(timer); timer = null; }

function say(text, isError) {
  N.msg.textContent = text || "";
  N.msg.hidden = !text;
  N.msg.classList.toggle("error", !!isError);
}

// ------------------------------------------------------------ header

function header() {
  var d = cur.data, r = d && d.run;
  N.run.textContent = r ? "Run " + r.run : "";
  var withT = ((d && d.runs) || []).filter(function (x) { return x.has_transcript || x.run === (r && r.run); });
  N.runs.hidden = withT.length < 2;
  N.run.hidden = !N.runs.hidden;
  if (withT.length >= 2) {
    var sig = withT.map(function (x) { return x.run + (x.open ? "o" : ""); }).join(",");
    if (N.runs.dataset.sig !== sig) {
      N.runs.replaceChildren();
      withT.slice().reverse().forEach(function (x) { N.runs.append(new Option("Run " + x.run + (x.open ? " (live)" : ""), x.run)); });
      N.runs.dataset.sig = sig;
    }
    N.runs.value = String(r.run);
  }
  N.model.textContent = r && r.model ? r.model : "";
  N.model.hidden = !N.model.textContent;
  tick();
  N.counts.textContent = d && d.counts ? countsText(d.counts) : "";
}

function tick() {
  var d = cur && cur.data, r = d && d.run;
  if (!r) { N.state.textContent = ""; return; }
  var text, st;
  if (r.open) {
    var secs = (Date.now() - Date.parse(r.started)) / 1000;
    text = "Live" + (isFinite(secs) ? " · " + duration(secs) : "");
    st = "live";
  } else {
    text = "Finished" + (r.outcome ? " · " + r.outcome : "") + (d.state === "archived" ? " · saved copy" : "");
    st = d.state === "missing" ? "missing" : "done";
  }
  if (N.state.textContent !== text) N.state.textContent = text;
  N.state.dataset.state = st;
}

// ------------------------------------------------------------ the list

function matches() { return cur.m.entries.filter(function (e) { return passes(e, filter); }); }

function rowFor(e) {
  var li = row(e, { live: !!(cur.data && cur.data.run && cur.data.run.open) });
  li.tabIndex = -1;
  li._entry = e;
  return li;
}

// Rebuild the window: the last `win` matching entries.
function render() {
  var all = matches(), shown = all.slice(-win), keep = active;
  var open = {};
  N.list.querySelectorAll(".tx-row").forEach(function (li) {
    var b = li.querySelector(".tx-body");
    if (b && !b.hidden) open[li.dataset.key] = true;
  });
  N.list.replaceChildren.apply(N.list, shown.map(function (e) {
    var li = rowFor(e);
    if (open[e.key]) toggle(li, e, true);
    return li;
  }));
  N.earlier.hidden = all.length <= shown.length;
  N.earlier.textContent = "Show earlier (" + (all.length - shown.length).toLocaleString() + " more)";
  var d = cur.data;
  N.empty.hidden = !!shown.length || !d || d.state === "missing";
  N.empty.textContent = cur.m.entries.length ? "Nothing matches this filter." : "No items yet.";
  roving(keep && N.list.querySelector('[data-key="' + keep + '"]') || null);
  if (stuck) toEnd();
}

// New or changed entries from a poll: replace changed rows in place and
// append new matching ones (no full rebuild, so focus and scroll stay).
function update(touched, live) {
  if (!live) { render(); return; }
  var added = 0;
  touched.forEach(function (e) {
    var old = N.list.querySelector('[data-key="' + e.key + '"]');
    if (old) {
      var li = rowFor(e), wasOpen = old.querySelector(".tx-body") && !old.querySelector(".tx-body").hidden;
      if (wasOpen) toggle(li, e, true);
      li.tabIndex = old.tabIndex;
      var had = document.activeElement === old;
      old.replaceWith(li);
      if (had) li.focus({ preventScroll: true });
      if (active === e.key) roving(li);
    } else if (passes(e, filter)) {
      N.list.append(rowFor(e));
      added++;
    }
  });
  var extra = N.list.children.length - win;
  if (extra > 0 && stuck) for (var i = 0; i < extra; i++) N.list.firstElementChild.remove();
  N.empty.hidden = N.list.children.length > 0;
  if (!added) return;
  if (stuck) toEnd();
  else { unseen += added; N.jump.hidden = false; N.jump.textContent = "Jump to latest (" + unseen + " new)"; }
}

function toEnd() {
  N.scroll.scrollTop = N.scroll.scrollHeight;
  unseen = 0;
  N.jump.hidden = true;
}

function rows() { return Array.prototype.slice.call(N.list.children); }

function roving(li) {
  rows().forEach(function (r) { r.tabIndex = r === li ? 0 : -1; });
  if (!li) { var last = N.list.lastElementChild; if (last) last.tabIndex = 0; }
  active = li ? li.dataset.key : null;
}

function focusRow(li) {
  if (!li) return;
  roving(li);
  li.focus({ preventScroll: true });
  li.scrollIntoView({ block: "nearest" });
}

function copy(e) {
  var text = copyText(e);
  var done = function () { announce("Copied"); }, fail = function () { announce("Couldn't copy"); };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fail);
  else {
    var ta = el("textarea");
    ta.value = text;
    dlg.append(ta);
    ta.select();
    try { if (document.execCommand("copy")) done(); else fail(); } catch (x) { fail(); }
    ta.remove();
  }
}

// ------------------------------------------------------------ wiring

function wire() {
  N.close.addEventListener("click", closeTranscript);
  dlg.addEventListener("close", function () {
    stop();
    clearInterval(ticker);
    cur = null;
    var o = opener;
    opener = null;
    // The opener may have been rebuilt meanwhile (the sheet's section
    // refreshes): find its replacement by its accessible name.
    var name = o && o.getAttribute && o.getAttribute("aria-label");
    if (o && !o.isConnected && name) o = document.querySelector('[aria-label="' + name.replace(/["\\]/g, "\\$&") + '"]');
    if (o && o.isConnected && o.focus) o.focus();
  });
  N.runs.addEventListener("change", function () { cur.run = Number(N.runs.value); load(); });
  N.q.addEventListener("input", function () { filter.q = N.q.value; win = WINDOW; stuck = true; render(); });
  N.only.forEach(function (b) {
    b.addEventListener("click", function () {
      filter.only = b.dataset.only;
      N.only.forEach(function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
      win = WINDOW;
      stuck = true;
      render();
      announce(N.list.children.length ? b.textContent : "Nothing matches this filter");
    });
  });
  N.earlier.addEventListener("click", function () {
    var before = N.scroll.scrollHeight;
    win += WINDOW;
    stuck = false;
    render();
    N.scroll.scrollTop += N.scroll.scrollHeight - before;
  });
  N.jump.addEventListener("click", function () { stuck = true; toEnd(); focusRow(N.list.lastElementChild); });
  N.scroll.addEventListener("scroll", function () {
    stuck = N.scroll.scrollHeight - N.scroll.scrollTop - N.scroll.clientHeight < 48;
    if (stuck) { unseen = 0; N.jump.hidden = true; }
  });
  N.list.addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-act]") : null;
    var li = ev.target.closest ? ev.target.closest(".tx-row") : null;
    if (!li) return;
    roving(li);
    if (!b) return;
    if (b.dataset.act === "toggle") toggle(li, li._entry);
    else if (b.dataset.act === "copy") copy(li._entry);
  });
  N.list.addEventListener("focusin", function (ev) {
    var li = ev.target.closest ? ev.target.closest(".tx-row") : null;
    if (li && li.dataset.key !== active) roving(li);
  });
  dlg.addEventListener("keydown", onKey);
}

function onKey(e) {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
  var k = e.key, inList = N.list.contains(e.target);
  if (typing(e.target)) {
    if (k === "ArrowDown" && e.target === N.q) { e.preventDefault(); focusRow(N.list.lastElementChild); }
    return;
  }
  if (k === "/") { e.preventDefault(); N.q.focus(); return; }
  var list = rows(), li = e.target.closest ? e.target.closest(".tx-row") : null;
  var at = li ? list.indexOf(li) : -1;
  if (k === "j" || k === "J" || k === "ArrowDown" || k === "k" || k === "K" || k === "ArrowUp") {
    if (!list.length || (!inList && k.indexOf("Arrow") === 0)) return;
    e.preventDefault();
    var down = k === "j" || k === "J" || k === "ArrowDown";
    if (at < 0) { focusRow(down ? list[0] : list[list.length - 1]); return; }
    var next = list[at + (down ? 1 : -1)];
    if (!next && !down && !N.earlier.hidden) { N.earlier.click(); list = rows(); next = list[list.indexOf(li) - 1]; }
    focusRow(next || li);
  } else if ((k === "Home" || k === "End") && inList) {
    e.preventDefault();
    focusRow(k === "Home" ? list[0] : list[list.length - 1]);
  } else if (k === "Enter" && li && e.target === li) {
    e.preventDefault();
    if (toggle(li, li._entry)) announce(li.querySelector(".tx-body").hidden ? "Collapsed" : "Expanded");
  }
}

feature({ name: "transcript", order: 220, bind: function () {} });
