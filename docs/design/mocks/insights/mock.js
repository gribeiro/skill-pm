// The Insights mock's renderer (docs/design/insights.md). Plain script, no
// modules (they do not load from file://). It renders a findings payload
// (data.js) the way the built page should, so the design can be judged on
// real sentences; the build writes its own module on the board's helpers.
// The hash picks the state: #state=today|rich|none|acted&window=sprint|3|all
// &mode=light|dark&traces=on|off&bare=1 (bare hides the mock bar).
(function () {
  "use strict";
  var SHOW = 3;                    // task links shown before "and N more"
  var STATUS = { backlog: ["Backlog", "neutral"], in_progress: ["In progress", "progress"], review: ["In review", "you"], blocked: ["Blocked", "danger"], done: ["Done", "accent"] };
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var SVGNS = "http://www.w3.org/2000/svg";
  var uid = 0;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function svg(tag, attrs) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function day(iso) { var d = new Date(iso + (iso.length === 10 ? "T12:00:00Z" : "")); return d.getUTCDate() + " " + MONTHS[d.getUTCMonth()]; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  function dur(s) {
    if (s < 3600) return plural(Math.round(s / 60), "minute");
    if (s < 86400 * 1.5) return plural(Math.round(s / 3600), "hour");
    return plural(Math.round(s / 86400), "day");
  }
  function durShort(s) { return s < 3600 ? Math.round(s / 60) + " min" : s < 129600 ? Math.round(s / 3600) + " h" : Math.round(s / 86400) + " d"; }
  function money(v) { return v >= 10 ? "$" + Math.round(v) : "$" + v.toFixed(2); }
  function lower(t) { return t.charAt(0).toLowerCase() + t.slice(1); }
  function andList(xs) { return xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1]; }

  // The claim is the sentence up to its first "; " (the engine's shape for
  // every kind; PROPOSED: the engine returns claim and detail itself).
  function split(f) {
    if (f.claim) return [f.claim, f.detail || ""];
    var s = f.sentence, i = s.indexOf("; ");
    return i < 0 ? [s, ""] : [s.slice(0, i), s.slice(i)];
  }

  // ------------------------------------------------------------ traces
  var GLYPH = 13;
  function glyph(g, x, outcome) {
    var cx = x + 5, cy = 8;
    if (outcome === "worked" || outcome === "ok") g.append(svg("circle", { cx: cx, cy: cy, r: 4.5, "class": "t-ok" }));
    else if (outcome === "failed" || outcome === "stop") {
      g.append(svg("path", { d: "M" + (cx - 3.5) + " " + (cy - 3.5) + "l7 7m0 -7l-7 7", "class": "t-fail" }));
    } else if (outcome === "mixed") {
      g.append(svg("circle", { cx: cx, cy: cy, r: 4, "class": "t-mixed" }));
      g.append(svg("path", { d: "M" + cx + " " + (cy - 4) + "a4 4 0 0 0 0 8z", "class": "t-mixed-fill" }));
    } else if (outcome === "abandoned") g.append(svg("path", { d: "M" + (cx - 3.5) + " " + cy + "h7", "class": "t-gone" }));
    else g.append(svg("circle", { cx: cx, cy: cy, r: 4, "class": "t-none" }));
  }
  var WORDS = { worked: "worked", failed: "failed", mixed: "partly worked", pending: "no outcome yet", ok: "passed", running: "running", abandoned: "abandoned" };

  // -> [svg element, caption, label for screen readers]
  function trace(f) {
    var t = f.evidence.trail;
    if (!t) return null;
    var s = svg("svg", { "class": "trace", width: 124, height: 16, viewBox: "0 0 124 16", "aria-hidden": "true", focusable: "false" });
    if (t.kind === "attempts" || t.kind === "runs" || t.kind === "stops") {
      var items = t.items.map(function (x) { return t.kind === "attempts" ? x.outcome : t.kind === "stops" ? "stop" : x; });
      var shown = items.slice(-9);
      shown.forEach(function (o, i) { glyph(s, i * GLYPH, o); });
      s.setAttribute("width", shown.length * GLYPH);
      s.setAttribute("viewBox", "0 0 " + shown.length * GLYPH + " 16");
      var noun = { attempts: "attempt", runs: "worker run", stops: "early stop" }[t.kind];
      var cap = t.kind === "attempts" ? plural(items.length, "attempt") + ", oldest first"
        : t.kind === "runs" ? plural(items.length, "worker run")
        : plural(items.length, "early stop");
      var label = t.kind === "stops" ? cap + " in the window"
        : cap.charAt(0).toUpperCase() + cap.slice(1) + (t.kind === "runs" ? ", oldest first" : "") + ": " + items.map(function (o) { return WORDS[o]; }).join(", ") + ".";
      return [s, cap, label];
    }
    if (t.kind === "sightings") {
      var from = Date.parse(t.from), to = Date.parse(t.to), W = 118;
      var x = function (d) { return 3 + W * (Date.parse(d) - from) / (to - from); };
      s.append(svg("line", { x1: 0, x2: 124, y1: 8, y2: 8, "class": "t-track" }));
      var fx = t.fixed ? x(t.fixed.at) : null;
      if (t.fixed) s.append(svg("line", { x1: fx, x2: fx, y1: 1, y2: 15, "class": "t-fix" }));
      t.items.forEach(function (d) { s.append(svg("circle", { cx: x(d), cy: 8, r: 3.5, "class": fx != null && x(d) < fx ? "t-before" : "t-after" })); });
      var after = t.fixed ? t.items.filter(function (d) { return Date.parse(d) > Date.parse(t.fixed.at); }).length : 0;
      var c = t.fixed ? plural(after, "flake") + " after the fix" : plural(t.items.length, "flake");
      var l = "Flakes on " + andList(t.items.map(day)) + (t.fixed ? "; fixed on " + day(t.fixed.at) + " by " + t.fixed.task + ", " + plural(after, "flake") + " since." : ".");
      return [s, c, l];
    }
    if (t.kind === "bugs") {
      t.items.forEach(function (b, i) {
        var cx = i * GLYPH + 5;
        s.append(svg("circle", b.open ? { cx: cx, cy: 8, r: 4, "class": b.p0 ? "t-open-p0" : "t-open" } : { cx: cx, cy: 8, r: 4.5, "class": "t-ok" }));
      });
      var open = t.items.filter(function (b) { return b.open; }).length;
      s.setAttribute("width", t.items.length * GLYPH);
      s.setAttribute("viewBox", "0 0 " + t.items.length * GLYPH + " 16");
      return [s, plural(t.items.length, "bug") + ", " + open + " open", "Bugs in the order QA filed them: " + t.items.map(function (b) { return b.open ? "open" : "fixed"; }).join(", ") + "."];
    }
    if (t.kind === "wait" || t.kind === "amount") {
      var max = Math.max(t.now, t.usual), U = Math.max(3, 124 * t.usual / max), N = 124 * t.now / max;
      s.setAttribute("height", 14); s.setAttribute("viewBox", "0 0 124 14");
      s.append(svg("rect", { x: 0, y: 0, width: N, height: 5, rx: 1, "class": t.on === "you" ? "t-now-you" : "t-now" }));
      s.append(svg("rect", { x: 0, y: 9, width: U, height: 5, rx: 1, "class": "t-usual" }));
      var f1 = t.unit === "usd" ? money : durShort;
      var now = f1(t.now), usual = f1(t.usual);
      return [s, (t.kind === "wait" ? "Waiting " : "") + now + ", usual " + usual,
        (t.kind === "wait" ? "Waiting " + now + " so far" : now + " this time") + ", against " + usual + " usually."];
    }
    return null;
  }

  // ------------------------------------------------------------ evidence
  function link(text, title) {
    var a = el("a", null, text);
    a.href = "#";
    a.title = title;
    a.addEventListener("click", function (e) { e.preventDefault(); toast(title); });
    return a;
  }
  function group(word, items, make) {
    var span = el("span");
    span.append(el("span", "fnd-k", word));
    var first = items.slice(0, SHOW), rest = items.slice(SHOW);
    first.forEach(function (x, i) { if (i) span.append(", "); span.append(make(x)); });
    if (rest.length) {
      var more = el("span"); more.hidden = true;
      rest.forEach(function (x) { more.append(", "); more.append(make(x)); });
      var b = el("button", "fnd-more", "and " + rest.length + " more");
      b.type = "button";
      b.setAttribute("aria-expanded", "false");
      b.addEventListener("click", function () {
        var open = more.hidden;
        more.hidden = !open;
        b.setAttribute("aria-expanded", String(open));
        b.textContent = open ? "fewer" : "and " + rest.length + " more";
        if (open) more.querySelector("a").focus();
      });
      span.append(more, " ", b);
    }
    return span;
  }
  function evidence(f) {
    var e = f.evidence, p = el("p", "fnd-ev");
    if (e.kb.length) p.append(group("Knowledge base", e.kb, function (s) { return link(s, "Opens the knowledge base entry " + s); }));
    if (e.tasks.length) p.append(group(e.tasks.length === 1 ? "Task" : "Tasks", e.tasks, function (s) { return link(s, "Opens the task " + s + " in its sheet, over this page"); }));
    if (e.triage.length) p.append(group("Triage", e.triage, function (n) { return link("#" + n, "Opens triage item #" + n); }));
    if (e.requests.length) p.append(group(e.requests.length === 1 ? "Request" : "Requests", e.requests, function (n) { return link("#" + n, "Opens request #" + n + " in Requests"); }));
    if (e.squads.length) p.append(group(e.squads.length === 1 ? "Squad" : "Squads", e.squads, function (s) { return link(s, "Opens the " + s + " squad's board"); }));
    return p;
  }

  // ------------------------------------------------------------ actions
  function actionButton(f, claimId, label) {
    var b = el("button", null, label || f.action.label);
    b.type = "button";
    b.setAttribute("aria-describedby", claimId);
    b.addEventListener("click", function () {
      toast(f.action.kind === "file_task"
        ? "Opens New task, filled in: " + f.action.title
        : "Opens Ask the PM, filled in: " + f.action.question);
    });
    return b;
  }
  function followup(f, claimId) {
    var u = f.followup, box = document.createDocumentFragment(), p = el("p", "fnd-done");
    if (u.kind === "task") {
      var a = link(u.slug, "Opens the task " + u.slug);
      a.className = "mono";
      if (u.status === "done") {
        p.append(a, " was done on " + day(u.done) + ", and this still shows.");
        box.append(p);
        var act = el("div", "fnd-act");
        act.append(actionButton(f, claimId, "File another task"));
        return [box, act];
      }
      var st = STATUS[u.status], b = el("span", "badge", st[0]);
      b.dataset.tone = st[1];
      p.append("Filed as ", a, " on " + day(u.created) + ".", b);
      box.append(p);
      return [box, null];
    }
    var r = link("request #" + u.id, "Opens request #" + u.id + " in Requests");
    if (u.status === "answered") {
      p.append("The PM answered ", r, " on " + day(u.replied) + ":");
      var q = el("blockquote", "fnd-reply", u.reply);
      box.append(p, q);
    } else {
      p.append("You asked the PM on " + day(u.created) + " (", r, "); waiting for a reply.");
      box.append(p);
    }
    return [box, null];
  }

  // ------------------------------------------------------------ a finding
  function finding(f) {
    var li = el("li", "fnd");
    li.dataset.severity = f.severity;
    if (f.on || (f.evidence.trail && f.evidence.trail.on)) li.dataset.on = f.on || f.evidence.trail.on;
    var parts = split(f), claimId = "fnd-claim-" + (++uid);
    var claim = el("p", "fnd-claim"); claim.id = claimId;
    if (f.severity === "high") claim.append(el("span", "fnd-sr", li.dataset.on === "you" ? "Waiting on you: " : "Wrong now: "));
    claim.append(el("strong", null, parts[0]), el("span", "fnd-detail", parts[1]));
    li.append(claim);
    var tr = trace(f);
    if (tr) {
      var box = el("div", "fnd-trace");
      box.setAttribute("role", "img");
      box.setAttribute("aria-label", tr[2]);
      var cap = el("span", "trace-cap", tr[1]); cap.setAttribute("aria-hidden", "true");
      box.append(tr[0], cap);
      li.append(box);
    }
    var foot = el("div", "fnd-foot");
    foot.append(evidence(f));
    if (f.followup) {
      var got = followup(f, claimId);
      foot.append(got[0]);
      if (got[1]) foot.append(got[1]);
    } else {
      var act = el("div", "fnd-act");
      act.append(actionButton(f, claimId));
      foot.append(act);
    }
    li.append(foot);
    return li;
  }

  // ------------------------------------------------------------ the page
  var NEXT = { sprint: ["3", "Look at the last 3 sprints"], "3": ["all", "Look at all sprints"] };
  var QTITLES = { wrong: "What keeps going wrong", stuck: "Where the work gets stuck", cost: "What it cost" };

  function render(opts) {
    var d = MOCK.states[opts.state](opts.window), root = document.getElementById("insights-view");
    root.textContent = "";
    var head = el("div", "fnd-head"), titles = el("div");
    var h = el("h2", null, "Insights"); h.id = "insights-title"; h.tabIndex = -1;
    var n = d.findings.length;
    var sub = el("p", "fnd-sub", n ? plural(n, "thing") + " worth a look in " + d.window.label + "." : "");
    titles.append(h);
    if (n) titles.append(sub);
    var win = el("div", "segmented fnd-window");
    win.setAttribute("role", "group");
    win.setAttribute("aria-label", "Time window");
    [["sprint", "This sprint"], ["3", "Last 3 sprints"], ["all", "All sprints"]].forEach(function (w) {
      var b = el("button", null, w[1]); b.type = "button";
      b.setAttribute("aria-pressed", String(w[0] === opts.window));
      b.addEventListener("click", function () { setHash({ window: w[0] }); });
      win.append(b);
    });
    head.append(titles, win);
    root.append(head);

    var notesBy = {};
    d.notes.forEach(function (x) { (notesBy[x.question] = notesBy[x.question] || []).push(x.text); });

    if (!n) {
      var line = el("p", "fnd-none", "Nothing stands out in " + d.window.label + ".");
      if (NEXT[opts.window]) {
        var b = el("button", null, NEXT[opts.window][1]); b.type = "button";
        b.addEventListener("click", function () { setHash({ window: NEXT[opts.window][0] }); });
        line.append(b);
      }
      root.append(line);
      if (d.notes.length) {
        var nn = el("div", "fnd-none-notes");
        d.notes.forEach(function (x) { nn.append(el("p", null, x.text)); });
        root.append(nn);
      }
      return;
    }

    d.questions.forEach(function (q) {
      var sec = el("section", "fnd-q"), hid = "fnd-q-" + q.id;
      sec.setAttribute("aria-labelledby", hid);
      var h3 = el("h3", null, q.title); h3.id = hid;
      var wrap = el("div", "fnd-panel");
      var ol = el("ol", "fnd-list");
      ol.dataset.traces = opts.traces;
      q.findings.forEach(function (f) { ol.append(finding(f)); });
      wrap.append(ol);
      // A note about this question (what could not be grouped or compared)
      // closes its panel, small: it informs, it is not a finding.
      (notesBy[q.id] || []).forEach(function (t) { wrap.append(el("p", "fnd-note", t)); });
      sec.append(h3, wrap);
      root.append(sec);
    });

    // The questions with nothing to say: one quiet closing line, with the
    // notes that explain why a question could not be looked at fully.
    var shown = d.questions.map(function (q) { return q.id; });
    var quiet = ["wrong", "stuck", "cost"].filter(function (q) { return shown.indexOf(q) < 0; });
    if (quiet.length) {
      var rest = el("div", "fnd-rest"), inner = el("div");
      var plain = quiet.filter(function (q) { return !notesBy[q]; });
      if (plain.length) {
        var names = plain.map(function (q, i) { return i ? lower(QTITLES[q]) : QTITLES[q]; });
        inner.append(el("p", null, andList(names) + ": nothing stands out."));
      }
      quiet.filter(function (q) { return notesBy[q]; }).forEach(function (q) {
        inner.append(el("p", null, QTITLES[q] + ": nothing stands out. " + notesBy[q].join(" ")));
      });
      rest.append(inner);
      root.append(rest);
    }
  }

  // ------------------------------------------------------------ mock frame
  var toastTimer = null;
  function toast(text) {
    var t = document.getElementById("mock-toast");
    t.textContent = text; t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, 3200);
  }
  function readHash() {
    var o = { state: "today", window: "3", mode: "system", traces: "on", bare: "" };
    location.hash.replace(/^#/, "").split("&").forEach(function (kv) {
      var p = kv.split("="); if (p[0] && p[1] != null) o[p[0]] = decodeURIComponent(p[1]);
    });
    if (!MOCK.states[o.state]) o.state = "today";
    if (!MOCK.windows[o.window]) o.window = "3";
    return o;
  }
  function setHash(change) {
    var o = readHash();
    for (var k in change) o[k] = change[k];
    location.hash = ["state", "window", "mode", "traces", "bare"].filter(function (k) { return o[k]; }).map(function (k) { return k + "=" + o[k]; }).join("&");
  }
  function applyMode(mode) {
    var r = document.documentElement;
    if (mode === "light" || mode === "dark") r.setAttribute("data-theme", mode); else r.removeAttribute("data-theme");
    document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-theme-choice") === (mode === "light" || mode === "dark" ? mode : "system")));
    });
  }
  // The header: the board's real markup at 1440 (desktop) or 390 (phone),
  // captured from /insights; the phone one is used at 640 px and less.
  var PHONE = window.matchMedia("(max-width: 640px)"), headerKind = null;
  function mountHeader() {
    var kind = PHONE.matches ? "phone" : "desk";
    if (kind === headerKind) return;
    headerKind = kind;
    var old = document.querySelector("header.top");
    var node = document.getElementById("header-" + kind).content.firstElementChild.cloneNode(true);
    if (old) old.replaceWith(node); else document.getElementById("mock-bar").after(node);
    document.documentElement.style.setProperty("--top-h", kind === "phone" ? "57px" : "45px");
    node.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.addEventListener("click", function () { setHash({ mode: b.getAttribute("data-theme-choice") }); });
    });
    var combo = node.querySelector("#project-combo");
    if (combo) combo.value = "servicepm";
    node.querySelectorAll("a").forEach(function (a) { a.addEventListener("click", function (e) { e.preventDefault(); }); });
    applyMode(readHash().mode);
  }
  function update() {
    var o = readHash();
    document.getElementById("mock-bar").hidden = !!o.bare;
    applyMode(o.mode);
    ["state", "mode", "traces"].forEach(function (k) {
      var s = document.getElementById("mock-" + k); if (s) s.value = o[k];
    });
    render(o);
  }
  document.addEventListener("DOMContentLoaded", function () {
    mountHeader();
    PHONE.addEventListener("change", mountHeader);
    ["state", "mode", "traces"].forEach(function (k) {
      document.getElementById("mock-" + k).addEventListener("change", function (e) { var c = {}; c[k] = e.target.value; setHash(c); });
    });
    window.addEventListener("hashchange", update);
    update();
  });
})();
