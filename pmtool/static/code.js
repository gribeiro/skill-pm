// PM local board: a task's git branch, commits and merge (GET /api/code).
//   - cards: a "3 commits" or "merged abc1234" chip from /api/code/<project>
//     (one request per project; the server batches the git calls and caches
//     them), refetched when a poll brings events and every 30 s;
//   - the detail sheet's Code section from /api/code/<project>/<slug>: the
//     branch, ahead/behind the base, the diff stat, the commits, the merge
//     commit and a git command to see the diff, with a Copy button.
// Read-only. It imports only core.js; board.js and detail.js call in.
import { ALL, ago, api, el, enc, feature, state, ui, when } from "/core.js";

var REFRESH_MS = 30000;
var chips = {};       // project -> {slug: {merged, into} | {commits, branch}}
var chipScope = null; // the scope chips were fetched for
var chipEvents = null, chipAt = 0, inflight = null, again = false;
var sheet = null;     // {id, project, slug, sig, data, error} for the open sheet

// ------------------------------------------------------------ cards

function scopeKey() { return state.gen + "|" + state.project; }

// Called from board render(): fetch when the scope moved or events arrived.
export function syncCode() {
  if (!state.projects.length) return;
  if (scopeKey() !== chipScope || state.latestId !== chipEvents ||
      Date.now() - chipAt >= REFRESH_MS) loadChips();
}

function loadChips() {
  if (inflight) { again = true; return; }
  var sk = scopeKey(), seen = state.latestId;
  var projects = state.project !== ALL ? [state.project]
    : state.projects.map(function (p) { return p.name; });
  chipEvents = seen;
  chipAt = Date.now();
  inflight = Promise.all(projects.map(function (p) {
    return api("GET", "/api/code/" + enc(p)).then(function (d) {
      return [p, (d && d.tasks) || {}];
    }, function (err) {
      if (err.status === 404) return [p, {}];
      throw err;
    });
  })).then(function (res) {
    if (sk !== scopeKey()) return;
    var next = {};
    res.forEach(function (r) { next[r[0]] = r[1]; });
    var changed = JSON.stringify(next) !== JSON.stringify(chips) || chipScope !== sk;
    chips = next;
    chipScope = sk;
    if (changed) ui.render();
  }).catch(function () { chipAt = 0; /* keep the old chips; retry next render */ })
    .then(function () {
      inflight = null;
      if (again) { again = false; syncCode(); }
    });
}

function entry(t) {
  if (chipScope !== scopeKey()) return null;
  var p = chips[t.project];
  return (p && p[t.slug]) || null;
}

// Part of board.js's card key: the card is rebuilt only when this changes.
export function codeKey(t) {
  var e = entry(t);
  return e ? (e.merged ? "m" + e.merged : "c" + e.commits) : "";
}

function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

// The card's chip, or null.
export function codeChip(t) {
  var e = entry(t);
  if (!e) return null;
  var c;
  if (e.merged) {
    c = el("span", "run-chip code merged", "merged " + e.merged);
    c.title = "Merged into " + (e.into || "the base branch") + " (" + e.merged + ")";
  } else {
    c = el("span", "run-chip code", plural(e.commits, "commit"));
    c.title = plural(e.commits, "commit") + " on " + e.branch + " not yet merged";
  }
  return c;
}

// The end of the card's description: ", 3 commits", ", merged abc1234" or "".
export function codeLabel(t) {
  var e = entry(t);
  if (!e) return "";
  return e.merged ? ", merged " + e.merged : ", " + plural(e.commits, "commit");
}

// ------------------------------------------------------------ detail sheet

// detail.js's renderDetail(): show `t`'s Code section, refetching when the
// task or the events moved (the server answers from its cache otherwise).
export function renderCode(t) {
  if (!sheet || sheet.id !== t.id) {
    sheet = { id: t.id, project: t.project, slug: t.slug, sig: null, data: null, error: null };
    draw();
  }
  var sig = t.updated + "|" + t.status + "|" + state.latestId;
  if (sheet.sig !== sig) { sheet.sig = sig; fetchSheet(); }
}

function fetchSheet() {
  var s = sheet;
  if (!s) return;
  api("GET", "/api/code/" + enc(s.project) + "/" + enc(s.slug)).then(function (d) {
    if (sheet !== s) return;
    var changed = JSON.stringify(d) !== JSON.stringify(s.data) || s.error;
    s.data = d;
    s.error = null;
    if (changed) draw();
  }, function (err) {
    if (sheet !== s || s.data) return; // keep what's shown
    s.error = err.message;
    draw();
  });
}

function line(cls, text) { return el("p", "code-line" + (cls ? " " + cls : ""), text); }

function stamp(iso) {
  var tm = el("time", null, ago(iso));
  tm.dateTime = iso || "";
  tm.dataset.ts = iso || ""; // tickAgo() (reconcile.js)
  tm.title = when(iso);
  return tm;
}

function summary(d) {
  var p = line("code-sum");
  p.append(el("code", "code-branch", d.branch));
  var m = d.merge;
  if (d.state === "merged" || (m && !m.found && d.state === "none")) {
    p.append(" merged into " + (m.into || d.base) + " as ", el("code", "code-sha", m.short));
    if (m.time) p.append(" ", stamp(m.time));
    if (!m.found) p.append(el("span", "muted", " (that commit isn't in this repository)"));
  } else if (d.state === "branch") {
    var parts = [plural(d.ahead || 0, "commit") + " ahead of " + d.base];
    if (d.behind) parts.push(d.behind + " behind");
    p.append(" " + parts.join(", "));
  } else {
    p.append(el("span", "muted", " doesn't exist yet"));
  }
  return p;
}

function commitList(d) {
  var ol = el("ol", "code-commits");
  ol.setAttribute("aria-label", "Commits");
  d.commits.forEach(function (c) {
    var li = el("li");
    li.append(el("code", "code-sha", c.short), el("span", "code-subject", c.subject), stamp(c.time));
    ol.append(li);
  });
  return ol;
}

function copyRow(cmd) {
  var wrap = el("div", "code-cmd");
  var code = el("code", null, cmd);
  code.id = "detail-code-cmd";
  var btn = el("button", null, "Copy");
  btn.type = "button";
  btn.id = "detail-code-copy";
  btn.setAttribute("aria-label", "Copy the git command");
  var msg = el("span", "muted small", "");
  msg.setAttribute("role", "status");
  btn.addEventListener("click", function () {
    copy(cmd, code).then(function () { msg.textContent = "Copied"; },
      function () { msg.textContent = "Couldn't copy: select the command and copy it"; });
  });
  var label = el("p", "code-line muted small", "See the diff:");
  wrap.append(code, btn);
  var box = document.createDocumentFragment();
  box.append(label, wrap, msg);
  return box;
}

function copy(text, node) {
  if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
  return new Promise(function (ok, fail) {
    var r = document.createRange();
    r.selectNodeContents(node);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
    try { if (document.execCommand("copy")) ok(); else fail(); } catch (e) { fail(e); }
  });
}

function draw() {
  var box = document.getElementById("detail-code");
  var wrap = document.getElementById("detail-code-wrap");
  if (!box || !wrap) return;
  var refocus = document.activeElement && document.activeElement.id === "detail-code-copy";
  var d = sheet && sheet.data;
  wrap.hidden = !sheet;
  var out = [];
  if (!d) {
    out.push(line("muted small", sheet && sheet.error ? "Couldn't load code: " + sheet.error : "Loading…"));
  } else if (!d.available) {
    var why = line("muted small", "Code isn't shown: " + (d.reason || "unknown reason"));
    if (d.merge) why.append(" (merged as ", el("code", "code-sha", d.merge.short), ")");
    out.push(why);
  } else {
    out.push(summary(d));
    var df = d.diff;
    if (df && (df.files || d.commits.length)) {
      out.push(line("muted small", plural(df.files, "file") + " changed, +" + df.insertions + " −" + df.deletions));
    }
    if (d.commits.length) out.push(commitList(d));
    if (d.commits_total > d.commits.length) {
      out.push(line("muted small", "and " + (d.commits_total - d.commits.length) + " more"));
    }
    if (d.diff_command) out.push(copyRow(d.diff_command));
  }
  box.replaceChildren.apply(box, out);
  if (refocus && document.getElementById("detail-code-copy")) document.getElementById("detail-code-copy").focus();
}

// ------------------------------------------------------------ timer

// Commits land without events: refetch the chips and the open sheet's
// section every 30 s while the page is visible.
export function bindCode() {
  setInterval(function () {
    if (document.hidden || !state.ready) return;
    if (Date.now() - chipAt >= REFRESH_MS - 1000) loadChips();
    if (sheet && state.openId === sheet.id) fetchSheet();
  }, REFRESH_MS / 2);
}

feature({ name: "code", order: 110, bind: bindCode });
