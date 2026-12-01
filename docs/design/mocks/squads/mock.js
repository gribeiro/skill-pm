// The Squads mock (docs/design/squads.md): the list and a squad's page,
// drawn from data.js with the words of the note's copy table. A static
// mock: buttons say what they would do (a toast), Stop and Archive open
// their confirm in place, Resume and Start show the "Starting" state.
// Hash: #view=list|squad|empty|archived &squad=NAME &mode=light|dark
//       &confirm=stop:NAME|archive:NAME &bare=1
(function () {
  "use strict";
  var M = window.MOCK, S = M.sprint;
  // A stable order, by name: rows never move under the pointer when a
  // state changes on a poll (squads.md 3.2).
  M.squads.sort(function (a, b) { return a.name < b.name ? -1 : 1; });

  // ------------------------------------------------------------ helpers
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function btn(text, cls, fn) {
    var b = el("button", cls, text);
    b.type = "button";
    if (fn) b.addEventListener("click", fn);
    return b;
  }
  function and(list) {
    if (list.length < 2) return list.join("");
    return list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function money(v, exact) {
    if (v == null) return "";
    return "$" + (exact || v < 10 ? v.toFixed(2) : Math.round(v).toLocaleString("en"));
  }
  function total(s) { return s.backlog + s.progress + s.review + s.blocked + s.done; }
  var timer = null;
  function toast(text) {
    var t = document.getElementById("mock-toast");
    t.textContent = text;
    t.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(function () { t.hidden = true; }, 3600);
  }
  // Task titles as the board's task links (they open the task's sheet).
  function tasks(parts, titles) {
    titles.forEach(function (t, i) {
      if (i) parts.push(i === titles.length - 1 ? " and " : ", ");
      parts.push(btn(t, "link task-link", function () { toast("Opens the task: " + t); }));
    });
    return parts;
  }

  // ------------------------------------------------------------ the state
  // One place decides what a squad's lead state is and what it offers
  // (squads.md section 4). In the build: squad-state.js, from the row's
  // lead.state and squad-thread-data.js questionFor().
  var WORD = {
    you: "Waiting for you", ended_early: "Ended early", max_turns: "Hit its turn limit",
    budget: "Hit its budget", error: "Stopped by an error", unreachable: "Can't be woken",
    has_work: "Has work again", running: "Running", waking: "Waking up", starting: "Starting",
    stopping: "Stopping", unknown: "Can't check now", not_started: "Not started",
    stopped: "Stopped", archived: "Archived"
  };
  var TONE = {
    you: "you", ended_early: "danger", max_turns: "danger", budget: "danger", error: "danger",
    unreachable: "danger", has_work: "amber", running: "accent", waking: "progress",
    starting: "progress", stopping: "progress", unknown: "neutral", not_started: "neutral",
    stopped: "neutral", archived: "neutral"
  };
  // The rows that ask you to act get the 3 px rule (the needs-you card's).
  var ACT = { you: 1, ended_early: 1, max_turns: 1, budget: 1, error: 1, unreachable: 1, has_work: 1 };

  function stateOf(sq) {
    if (sq.archivedAgo) return "archived";
    if (sq.question) return "you";
    return sq.lead.state;
  }

  function since(sq, key) {
    var l = sq.lead || {};
    if (key === "archived") return "Archived " + sq.archivedAgo;
    if (key === "you") return "for " + sq.question.asked;
    if (key === "running" || key === "unknown") return "for " + l.since;
    if (key === "not_started" || !l.since) return "";
    return l.since + " ago";
  }

  // The sentence under the name: what the lead does or needs, in words.
  function say(sq, key, page) {
    var p = [], n = sq.now.length, r = sq.ready.length;
    if (key === "you") {
      p.push("The lead asks: ", el("q", null, sq.question.text), " Answering wakes it up.");
    } else if (key === "ended_early") {
      p.push("The lead stopped while " + plural(n, "task was", "tasks were") + " in progress: ");
      tasks(p, sq.now);
      p.push(". Their workers were probably cut off. Resume tells the lead to look for unsaved work and restart them.");
    } else if (key === "has_work") {
      p.push("The lead is stopped and " + plural(r, "task is", "tasks are") + " ready: ");
      tasks(p, sq.ready);
      p.push(".");
    } else if (key === "running") {
      if (n) { p.push("Working on "); tasks(p, sq.now); p.push("."); }
      else p.push("Running, between tasks.");
    } else if (key === "starting") {
      p.push("The lead is starting. It reads the goal, its tasks and your messages first.");
    } else if (key === "stopping") {
      p.push("The lead and its workers are stopping.");
    } else if (key === "unknown") {
      p.push("The computer is too busy to tell whether the lead is running (last known: " + sq.lead.was +
             "). Nothing to do: this page checks again by itself.");
    } else if (key === "not_started") {
      p.push("The lead has never run. ");
      if (r) { p.push(plural(r, "task is", "tasks are") + " ready: "); tasks(p, sq.ready); p.push(". "); }
      p.push("Start it when you want the squad to work.");
    } else if (key === "stopped") {
      if (sq.finished) p.push("Finished its tasks " + sq.finished + ". ");
      p.push("Nothing to do: no task of " + S + " is ready. Writing to the squad wakes the lead.");
    } else if (key === "archived") {
      p.push("Its tasks, runs and thread stay readable. Its lead isn't started or woken until you restore it.");
    }
    return p;
  }

  // The one action of the state (or none), and whether Stop shows.
  function action(sq, key) {
    if (key === "you") return { label: "Answer", primary: true, does: "Opens the thread at the lead's question." };
    if (ACT[key] && key !== "unreachable") return { label: "Resume", primary: true, run: true };
    if (key === "unreachable") return { label: "See why", does: "Opens the thread at the notice that says why." };
    if (key === "not_started") return { label: "Start", run: true };
    if (key === "archived") return { label: "Restore", does: "Restores the squad (pm squad restore)." };
    return null;
  }
  function canStop(sq, key) {
    return key === "running" || (key === "you" && sq.lead.state === "running");
  }

  // ------------------------------------------------------------ pieces
  function badge(key, sinceText) {
    var box = el("div", "sq-state");
    var b = el("span", "badge sq-word", WORD[key]);
    b.dataset.tone = TONE[key];
    if (key === "running") b.dataset.live = "";
    box.append(b);
    if (sinceText) box.append(el("span", "sq-since", sinceText));
    return box;
  }

  function sprintBox(sq) {
    var box = el("div", "sq-sprint"), s = sq.sprint, t = total(s);
    if (!t) {
      box.append(el("span", "sq-sprint-none", "No tasks in " + S));
      return box;
    }
    box.append(el("span", "sq-sprint-label", S));
    var band = el("div", "sq-band");
    band.setAttribute("role", "img");
    var parts = [s.done + " of " + t + " done"];
    if (s.progress) parts.push(s.progress + " in progress");
    if (s.review) parts.push(s.review + " in review");
    if (s.blocked) parts.push(s.blocked + " blocked");
    if (s.backlog) parts.push(s.backlog + " not started");
    band.setAttribute("aria-label", S + ": " + parts.join(", "));
    ["backlog", "progress", "review", "blocked", "done"].forEach(function (k) {
      if (!s[k]) return;
      var seg = el("span", "sq-seg");
      seg.dataset.lane = k;
      seg.style.flexGrow = s[k];
      band.append(seg);
    });
    box.append(band, el("span", "sq-sprint-text", s.done + " of " + t + " done"));
    return box;
  }

  function meta(sq, page) {
    var line = el("p", "sq-meta meta-line");
    function fact(text, cls) {
      if (line.childNodes.length) line.append(el("span", "sr-only", ", "));
      line.append(el("span", cls || null, text));
    }
    if (sq.needsYou) {
      if (line.childNodes.length) line.append(el("span", "sr-only", ", "));
      var a = el("a", "sq-needs", plural(sq.needsYou, "task needs you", "tasks need you"));
      a.href = "#";
      a.addEventListener("click", function (e) { e.preventDefault(); toast("Opens the squad's board with Needs you on."); });
      line.append(a);
    }
    if (sq.escalations) fact(plural(sq.escalations, "task waits", "tasks wait") + " on the PM", "sq-esc");
    if (sq.archivedAgo) { fact(money(sq.spend.cost) + " spent in all"); return line; }
    if (sq.lastActive) fact("Last active " + sq.lastActive);
    else if (sq.lead) fact("Never run");
    if (sq.spend) {
      if (page) {
        fact(money(sq.spend.cost, true) + " so far over " + plural(sq.spend.runs, "run", "runs"));
        fact(sq.spend.turns.toLocaleString("en") + " turns");
        if (sq.spend.run != null) fact("this run " + money(sq.spend.run, true) + " of its " + money(sq.spend.budget, true) + " budget");
        else if (sq.spend.budget) fact("budget " + money(sq.spend.budget) + " a run");
        if (sq.spend.denials) fact(plural(sq.spend.denials, "command", "commands") + " refused");
      } else fact(money(sq.spend.cost) + " so far");
    }
    return line;
  }

  function messages(sq, key) {
    var b = btn("", "sq-btn " + (key === "page" ? "sq-crumb-btn" : "sq-card-btn"), function () {
      toast("Opens the thread with squad " + sq.name + " (the side sheet, as today).");
    });
    b.dataset.squad = sq.name;
    b.setAttribute("aria-haspopup", "dialog");
    b.append(el("span", "sq-btn-word", "Messages"));
    if (sq.unread) {
      var c = el("span", "count", sq.unread + " new");
      c.dataset.tone = "accent";
      b.append(c);
    }
    b.setAttribute("aria-label", "Messages with squad " + sq.name + (sq.unread ? ", " + sq.unread + " new" : "") +
      (sq.archivedAgo ? " (archived: read only)" : ""));
    return b;
  }

  function acts(sq, key, where) {
    var box = el("div", "sq-acts"), a = action(sq, key);
    if (a) {
      var b = btn(a.label, (a.primary ? "primary" : "") + " sq-act", function () {
        if (a.run) {
          sq.lead = { state: "starting", since: "a moment" };
          sq.question = null;
          toast((a.label === "Start" ? "Starting" : "Resuming") + " the lead of squad " + sq.name + ".");
          render(readHash());
          setTimeout(function () { sq.lead = { state: "running", since: "1 min" }; render(readHash()); }, 2600);
        } else toast(a.does);
      });
      b.setAttribute("aria-label", a.label + " squad " + sq.name);
      box.append(b);
    }
    box.append(messages(sq, where));
    if (canStop(sq, key)) {
      var s = btn("Stop", "quiet sq-stop", function () { setHash({ confirm: "stop:" + sq.name }); });
      s.setAttribute("aria-label", "Stop the lead of squad " + sq.name);
      s.setAttribute("aria-expanded", String(readHash().confirm === "stop:" + sq.name));
      box.append(s);
    }
    if (key !== "archived") {
      var x = btn("Archive", "quiet sq-arch-btn", function () { setHash({ confirm: "archive:" + sq.name }); });
      x.setAttribute("aria-label", "Archive squad " + sq.name);
      x.setAttribute("aria-expanded", String(readHash().confirm === "archive:" + sq.name));
      box.append(x);
    }
    return box;
  }

  // The in-place confirm (the archive confirm's look, css/860-squad-archive.css).
  function confirmBox(sq, kind) {
    var box = el("div", "sq-arch-confirm sq-confirm");
    box.setAttribute("role", "group");
    var msg = el("p", "sq-arch-msg"), list = el("ul", "sq-arch-items"), after = el("p", "sq-arch-after");
    msg.id = "sq-confirm-msg";
    msg.tabIndex = -1;
    box.setAttribute("aria-labelledby", msg.id);
    var go;
    if (kind === "stop") {
      box.dataset.state = "open";
      msg.textContent = "Stop the lead of squad " + sq.name + "?";
      var li = el("li");
      if (sq.now.length) {
        li.append("It is working on " + plural(sq.now.length, "task", "tasks") + ": " + and(sq.now) +
                  ". Their workers stop too, and work they haven't committed is lost.");
        after.textContent = "The tasks stay In progress. Resume starts the lead again and tells it to pick them up.";
      } else {
        li.append("Nothing is in progress, so no work is lost.");
        after.textContent = "Resume, or a message to the squad, starts it again.";
      }
      list.append(li);
      go = "Stop the lead";
    } else {
      msg.textContent = "Archive squad " + sq.name + "?";
      after.textContent = "It leaves the Squads list and filters. Its tasks, runs and thread stay readable. You can restore it.";
      go = "Archive";
    }
    var row = el("div", "sq-arch-acts");
    row.append(btn("Cancel", null, function () { setHash({ confirm: "" }); }),
               btn(go, "primary", function () {
                 setHash({ confirm: "" });
                 toast(kind === "stop" ? "Stopped the lead of squad " + sq.name + "." : "Archived squad " + sq.name + ". Undo");
               }));
    box.append(msg);
    if (list.childNodes.length) box.append(list);
    box.append(after, row);
    return box;
  }

  // ------------------------------------------------------------ the list
  function row(sq) {
    var key = stateOf(sq), r = el("article", "squad-card sq-row" + (sq.archivedAgo ? " sq-archived" : ""));
    r.dataset.squad = sq.name;
    r.dataset.state = key;
    if (ACT[key]) r.dataset.act = "";
    var id = "sq-name-" + sq.name;
    r.setAttribute("aria-labelledby", id);
    var h = el("h3", "sq-name"), a = el("a", null, sq.name);
    a.id = id;
    a.href = "#view=squad&squad=" + sq.name;
    h.append(a);
    var s = el("p", "sq-say"), sid = "sq-say-" + sq.name;
    s.id = sid;
    s.append.apply(s, say(sq, key));
    r.setAttribute("aria-describedby", "sq-word-" + sq.name + " " + sid);
    var b = badge(key, since(sq, key));
    b.querySelector(".sq-word").id = "sq-word-" + sq.name;
    r.append(h, b, el("p", "sq-goal", sq.goal), s, meta(sq), sprintBox(sq), acts(sq, key, "row"));
    var c = readHash().confirm;
    if (c === "stop:" + sq.name) r.append(confirmBox(sq, "stop"));
    if (c === "archive:" + sq.name) r.append(confirmBox(sq, "archive"));
    return r;
  }

  function supervisorRow() {
    var sv = M.supervisor, r = el("article", "squad-card sq-row supervisor");
    r.dataset.squad = "(supervisor)";
    var h = el("h3", "sq-name"), a = el("a", null, sv.name);
    a.href = "#";
    a.addEventListener("click", function (e) { e.preventDefault(); toast("Opens the board of tasks outside every squad."); });
    h.append(a);
    var st = el("div", "sq-state");
    st.append(el("span", "sq-run-by", "Run by the PM"));
    r.append(h, st, el("p", "sq-goal", sv.goal), meta(sv), sprintBox(sv));
    return r;
  }

  function headSentence(list) {
    var groups = { you: [], resume: [], rest: {} };
    list.forEach(function (sq) {
      var k = stateOf(sq);
      if (k === "you") groups.you.push(sq.name);
      else if (ACT[k]) groups.resume.push(sq.name);
      else groups.rest[k] = (groups.rest[k] || 0) + 1;
    });
    var first = [];
    if (groups.you.length) first.push(and(groups.you) + (groups.you.length === 1 ? " is" : " are") + " waiting for you");
    if (groups.resume.length) first.push(and(groups.resume) + (groups.resume.length === 1 ? " needs" : " need") + " a resume");
    var restWords = { running: "running", starting: "starting", waking: "waking up", stopping: "stopping",
                      not_started: "not started", stopped: "stopped with nothing to do", unknown: "can't be checked right now" };
    var rest = [];
    ["running", "starting", "waking", "stopping", "not_started", "stopped", "unknown"].forEach(function (k) {
      if (groups.rest[k]) rest.push(groups.rest[k] + " " + restWords[k]);
    });
    var n = rest.reduce(function (a, s) { return a + parseInt(s, 10); }, 0);
    if (!first.length) return "Nothing needs you. " + plural(list.length, "squad", "squads") + ": " + rest.join(", ") + ".";
    return first.join("; ") + "." + (n ? " The other " + n + ": " + rest.join(", ") + "." : "");
  }

  function head(title, sub, withArchived) {
    var h = el("div", "page-head"), t = el("div", "page-head-titles"), h2 = el("h2", null, title);
    h2.id = "squads-title";
    t.append(h2, el("p", "page-head-sub", sub));
    h.append(t);
    if (withArchived) {
      var acts = el("div", "page-head-acts sq-arch-line"), lab = el("label", "sq-arch-toggle"), cb = el("input");
      cb.type = "checkbox";
      cb.checked = readHash().view === "archived";
      cb.addEventListener("change", function () { setHash({ view: cb.checked ? "archived" : "list", confirm: "" }); });
      lab.append(cb, "Show archived");
      acts.append(el("span", "sq-arch-count", plural(M.archived.length, "archived squad", "archived squads") +
                      (cb.checked ? "" : " not shown")), lab);
      h.append(acts);
    }
    return h;
  }

  function listView(view) {
    var sec = el("section", "page sq-page");
    sec.id = "squads-view";
    sec.setAttribute("aria-labelledby", "squads-title");
    if (view === "empty") {
      sec.append(head("Squads", ""), emptyBox());
      return sec;
    }
    sec.append(head("Squads", headSentence(M.squads), true));
    var list = el("div", "sq-list");
    list.id = "squads-grid";
    M.squads.forEach(function (sq) { list.append(row(sq)); });
    list.append(supervisorRow());
    sec.append(list);
    if (view === "archived") {
      var h3 = el("h3", "sq-group", "Archived");
      var al = el("div", "sq-list");
      M.archived.forEach(function (sq) { al.append(row(sq)); });
      sec.append(h3, al);
    }
    return sec;
  }

  function emptyBox() {
    var e = el("div", "empty sq-empty");
    e.append(el("h3", null, "No squads yet"));
    e.append(el("p", null, "A squad is a team with its own lead that works on one big goal while the PM runs the rest. " +
                           "The PM proposes squads when a goal is big enough to split off."));
    var p = el("p");
    p.append(btn("Ask the PM about squads", "primary", function () { toast("Opens Ask the PM with: Should part of this project be a squad?"); }));
    e.append(p);
    var c = el("p", "sq-empty-cmd");
    c.append("Or from a terminal: ", el("code", null, "pm squad add NAME --goal … --scope GLOB"));
    e.append(c);
    return e;
  }

  // ------------------------------------------------------------ the squad's page
  function squadView(name) {
    var sq = M.squads.filter(function (s) { return s.name === name; })[0] || M.squads[2];
    var key = stateOf(sq), sec = el("section", "page sq-squad-page");
    sec.setAttribute("aria-labelledby", "crumb-name");
    var crumb = el("div", "crumb sq-crumb");
    crumb.id = "crumb";
    var back = el("a", null, "Squads");
    back.href = "#view=list";
    var nm = el("b", null, sq.name);
    nm.id = "crumb-name";
    var b = el("span", "badge sq-word", WORD[key]);
    b.dataset.tone = TONE[key];
    if (key === "running") b.dataset.live = "";
    crumb.append(back, el("span", "sq-sep", "/"), nm, b, acts(sq, key, "page"));
    var goal = el("p", "sq-page-goal", sq.goal);
    var panel = el("div", "sq-lead");
    if (ACT[key]) panel.dataset.act = "";
    panel.dataset.state = key;
    var s = el("p", "sq-say");
    s.append.apply(s, say(sq, key, true));
    var since1 = since(sq, key);
    var top = el("p", "sq-lead-head");
    top.append(el("span", "sq-lead-label", "Lead"));
    var lw = { running: "running " + since1, unknown: "not checked " + since1, you: "waiting " + since1,
               not_started: "never run" }[key] || (sq.lead && sq.lead.since ? "stopped " + sq.lead.since + " ago" : "");
    if (lw) top.append(el("span", "sq-since", lw));
    panel.append(top, s, meta(sq, true));
    var c = readHash().confirm;
    if (c === "stop:" + sq.name) panel.append(confirmBox(sq, "stop"));
    if (c === "archive:" + sq.name) panel.append(confirmBox(sq, "archive"));
    var board = el("div", "sq-board-placeholder");
    board.append(el("p", null, "The squad's board, unchanged: its sprint strip (" + sprintLine(sq) + "), Needs you and the lanes."));
    sec.append(crumb, goal, panel, board);
    return sec;
  }
  function sprintLine(sq) {
    var t = total(sq.sprint);
    return t ? sq.sprint.done + " of " + t + " done in " + S : "no tasks in " + S;
  }

  // ------------------------------------------------------------ frame
  function readHash() {
    var o = { view: "list", squad: "qa", mode: "system", confirm: "", bare: "" };
    location.hash.replace(/^#/, "").split("&").forEach(function (kv) {
      var p = kv.split("=");
      if (p[0] && p[1] != null) o[p[0]] = decodeURIComponent(p[1]);
    });
    return o;
  }
  function setHash(c) {
    var o = readHash(), k;
    for (k in c) o[k] = c[k];
    location.hash = ["view", "squad", "mode", "confirm", "bare"].filter(function (k) { return o[k]; })
      .map(function (k) { return k + "=" + o[k]; }).join("&");
  }
  function applyMode(mode) {
    var r = document.documentElement;
    if (mode === "light" || mode === "dark") r.setAttribute("data-theme", mode); else r.removeAttribute("data-theme");
    document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-theme-choice") === (mode === "light" || mode === "dark" ? mode : "system")));
    });
  }
  var PHONE = window.matchMedia("(max-width: 640px)"), kind = null;
  function mountHeader() {
    var k = PHONE.matches ? "phone" : "desk";
    if (k === kind) return;
    kind = k;
    var old = document.querySelector("header.top");
    var node = document.getElementById("header-" + k).content.firstElementChild.cloneNode(true);
    if (old) old.replaceWith(node); else document.getElementById("mock-bar").after(node);
    node.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.addEventListener("click", function () { setHash({ mode: b.getAttribute("data-theme-choice") }); });
    });
    var combo = node.querySelector("#project-combo");
    if (combo) combo.value = M.project;
    node.querySelectorAll("a").forEach(function (a) { a.addEventListener("click", function (e) { e.preventDefault(); }); });
    applyMode(readHash().mode);
  }
  function render(o) {
    var main = document.getElementById("mock-main");
    var keep = document.activeElement && document.activeElement.id;
    document.documentElement.classList.toggle("view-squads", o.view !== "squad");
    main.replaceChildren(o.view === "squad" ? squadView(o.squad) : listView(o.view));
    var sc = document.getElementById("squad-combo"), pc = document.getElementById("sprint-combo");
    if (sc) sc.value = o.view === "squad" ? o.squad : "All squads";
    if (pc) pc.value = S + " (active)";
    if (o.confirm) {
      var m = document.getElementById("sq-confirm-msg");
      if (m) m.focus({ preventScroll: true });
    } else if (keep && document.getElementById(keep)) document.getElementById(keep).focus({ preventScroll: true });
  }
  function update() {
    var o = readHash();
    document.getElementById("mock-bar").hidden = !!o.bare;
    applyMode(o.mode);
    document.getElementById("mock-view").value = o.view;
    document.getElementById("mock-mode").value = o.mode;
    render(o);
  }
  document.addEventListener("DOMContentLoaded", function () {
    mountHeader();
    PHONE.addEventListener("change", mountHeader);
    document.getElementById("mock-view").addEventListener("change", function (e) { setHash({ view: e.target.value, confirm: "" }); });
    document.getElementById("mock-mode").addEventListener("change", function (e) { setHash({ mode: e.target.value }); });
    window.addEventListener("hashchange", update);
    update();
  });
})();
