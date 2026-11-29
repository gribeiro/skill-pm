// Mock data for the Insights mock (docs/design/insights.md). Each state is a
// payload of GET /api/insights/findings as it is today (pmtool/findings.py),
// plus the three additions the design asks for, marked "PROPOSED":
//   evidence.trail   the evidence in order, for the trace
//   followup         what was done about a finding (a task filed, a question asked)
//   note objects     {question, text} instead of a bare string
// "today" is the engine's real output for servicepm on 28 Nov 2026
// (sentences, evidence, actions, notes, window: unchanged). Its trails are
// illustrative: they match each entry's counts and latest outcome, but the
// order of the earlier attempts is not in today's payload.
/* eslint-disable */
var MOCK = (function () {
  var WIN3 = { kind: "3", label: "the last 3 sprints (Sprint 16 to Sprint 18)", phrase: "in the last 3 sprints (Sprint 16 to Sprint 18)", sprints: ["Sprint 16", "Sprint 17", "Sprint 18"] };
  var WINS = {
    sprint: { kind: "sprint", label: "Sprint 18", phrase: "in Sprint 18", sprints: ["Sprint 18"] },
    "3": WIN3,
    all: { kind: "all", label: "all sprints", phrase: "in all sprints", sprints: [] }
  };
  function ev(o) {
    var e = { tasks: [], kb: [], triage: [], requests: [], squads: [], sprints: [], counts: {} };
    for (var k in o) e[k] = o[k];
    return e;
  }
  function outcomes(list, dates) {
    return { kind: "attempts", items: list.split(" ").map(function (s, i) {
      return { outcome: { W: "worked", F: "failed", M: "mixed", P: "pending" }[s], at: dates ? dates[i] : null };
    }) };
  }

  // ---------------------------------------------------------------- today
  var today = [
    { id: "came_back:board-requests-hidden-from-pm", kind: "came_back", question: "wrong", severity: "high", rank: 1,
      sentence: "The problem “Board requests hidden from the PM by a list filter” has needed 5 attempts (2 failed, 2 worked); the latest, on 28 Nov, failed: “pm request wait and needs_pm were meant to cover approved roadmap goals through a hook”.",
      evidence: ev({ kb: ["board-requests-hidden-from-pm"], tasks: ["cli-fixes-s12", "request-wait-causes", "the-pm-can-miss-board-requests-the-assistant-alr", "board-request-assistant", "pm-reads-requests-sooner"],
        counts: { attempts: 5, failed: 2, latest: "failed", mixed: 0 }, trail: outcomes("W F W P F") }),
      action: { kind: "file_task", label: "File a task", title: "Find a lasting fix for: Board requests hidden from the PM by a list filter", priority: "P1" } },
    { id: "came_back:header-overflow-untested-widths", kind: "came_back", question: "wrong", severity: "medium", rank: 2,
      sentence: "The problem “Board header overflows at widths nobody measured” has needed 9 attempts (3 failed, 1 mixed, 5 worked); the latest, on 28 Nov, only partly worked: “plugin-pages.js treats the Squads summary line as the row's filler (may wrap to two lines…”.",
      evidence: ev({ kb: ["header-overflow-untested-widths"], tasks: ["board-fixes-s13", "board-leftovers-4", "header-tablet-widths", "kb-board-page", "knowledge-link-disappears-on-squads", "qa-fixes-s11-a", "design-touch-header", "board-leftovers-6", "theme-shots-qa", "fix-s15-test-infra"],
        counts: { attempts: 9, failed: 3, latest: "mixed", mixed: 1 }, trail: outcomes("W F W F W W F W M") }),
      action: { kind: "file_task", label: "File a task", title: "Find a lasting fix for: Board header overflows at widths nobody measured", priority: "P1" } },
    { id: "came_back:secret-masking-forms-keep-slipping", kind: "came_back", question: "wrong", severity: "medium", rank: 3,
      sentence: "The problem “Secret masking: QA finds new forms that slip past it, pass after pass” has needed 7 attempts (1 failed, 5 mixed, 1 worked); the latest, on 28 Nov, worked: “Round 7: mask by position. After a secret's name a value of 12+ chars is masked unless it…”.",
      evidence: ev({ kb: ["secret-masking-forms-keep-slipping"], tasks: ["mask-agent-text-on-board", "mask-gaps-s11", "mask-gaps-s12", "mask-gaps-s13", "mask-gaps-s14", "fix-s15-masking"],
        counts: { attempts: 7, failed: 1, latest: "worked", mixed: 5 }, trail: outcomes("M F M M M M W") }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "“Secret masking: QA finds new forms that slip past it, pass after pass” has needed 7 attempts. Is the latest fix holding, or does it need a different approach?" } },
    { id: "came_back:secret-over-masking", kind: "came_back", question: "wrong", severity: "medium", rank: 4,
      sentence: "The problem “Secret masking destroys ordinary values (over-masking)” has needed 7 attempts (1 failed, 3 mixed, 3 worked); the latest, on 28 Nov, worked: “pm notes names it made itself (usage_mask.own) and cli._fail keeps exactly those readable…”.",
      evidence: ev({ kb: ["secret-over-masking"], tasks: ["mask-agent-text-on-board", "mask-gaps-s11", "mask-gaps-s12", "mask-gaps-s13", "mask-gaps-s14", "fix-s15-masking", "leftovers-s15-fix-round"],
        counts: { attempts: 7, failed: 1, latest: "worked", mixed: 3 }, trail: outcomes("W M F M W M W") }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "“Secret masking destroys ordinary values (over-masking)” has needed 7 attempts. Is the latest fix holding, or does it need a different approach?" } },
    { id: "came_back:flaky-serve-tests-port-and-identity", kind: "came_back", question: "wrong", severity: "medium", rank: 5,
      sentence: "The problem “pm serve tests flake under parallel load: port and process-identity races” has needed 8 attempts (1 failed, 7 worked); the latest, on 28 Nov, worked: “Fixed three flakes at the cause: feed rows drawn before the Knowledge plugin page was add…”.",
      evidence: ev({ kb: ["flaky-serve-tests-port-and-identity"], tasks: ["flaky-tests-2", "merge-shows-flaky", "conflict-free-lists", "flaky-serve-stale-restart", "leftovers-s15-c", "fix-s15-test-infra"],
        counts: { attempts: 8, failed: 1, latest: "worked", mixed: 0 }, trail: outcomes("W W F W W W W W") }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "“pm serve tests flake under parallel load: port and process-identity races” has needed 8 attempts. Is the latest fix holding, or does it need a different approach?" } }
  ];
  var todayNotes = [{ question: "wrong", text: "16 QA bugs have no label, parent task or related task to group them by area." }];

  // ---------------------------------------------------------------- rich
  // Every kind the engine has, in its own words (docs/insights.md), on this
  // project's names.
  var rich = [
    today[0],
    { id: "flaky_test:tests.test_serve.EnsureTest.test_port_reused", kind: "flaky_test", question: "wrong", severity: "high",
      sentence: "The test tests.test_serve.EnsureTest.test_port_reused flaked again after flaky-serve-stale-restart fixed it on 24 Nov; it has flaked 5 times in all, last on 28 Nov.",
      evidence: ev({ tasks: ["flaky-serve-stale-restart", "flaky-tests-2"], triage: [41, 58], counts: { seen: 5, last_seen: "2026-11-28" },
        trail: { kind: "sightings", items: ["2026-11-16", "2026-11-19", "2026-11-21", "2026-11-26", "2026-11-28"], fixed: { at: "2026-11-24", task: "flaky-serve-stale-restart" }, from: "2026-11-14", to: "2026-11-29" } }),
      action: { kind: "file_task", label: "File a task", title: "Flaky test tests.test_serve.EnsureTest.test_port_reused is back after flaky-serve-stale-restart" } },
    { id: "bug_area:label:header", kind: "bug_area", question: "wrong", severity: "medium",
      sentence: "QA found 4 bugs labelled header in the last 3 sprints (Sprint 16 to Sprint 18); 2 are still open: qa-bug-header-1280-wrap and qa-bug-favs-row-overlap.",
      evidence: ev({ tasks: ["qa-bug-header-1024-counts", "qa-bug-squads-summary-dot", "qa-bug-header-1280-wrap", "qa-bug-favs-row-overlap"], counts: { bugs: 4, open: 2, p0: 0 },
        trail: { kind: "bugs", items: [{ open: false }, { open: false }, { open: true }, { open: true }] } }),
      action: { kind: "file_task", label: "File a task", title: "Look for one cause behind the 4 QA bugs labelled header" } },
    { id: "sent_back:header-tablet-widths", kind: "sent_back", question: "wrong", severity: "medium",
      sentence: "The task header-tablet-widths needed 4 worker runs (3 failed); the last reason it was sent back: “Tests fail at 768 px: the Filters band covers the search row”.",
      evidence: ev({ tasks: ["header-tablet-widths"], sprints: ["Sprint 18"], counts: { runs: 4, failed: 3, abandoned: 0 },
        trail: { kind: "runs", items: ["failed", "failed", "failed", "running"] } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "The task header-tablet-widths has needed 4 worker runs. What keeps it from passing review?" } },
    { id: "sent_back:kb-board-page", kind: "sent_back", question: "wrong", severity: "low",
      sentence: "The task kb-board-page needed 3 worker runs (2 failed); the last reason it was sent back: “The entry page loses its scroll position after a poll”.",
      evidence: ev({ tasks: ["kb-board-page"], sprints: ["Sprint 17"], counts: { runs: 3, failed: 2, abandoned: 0 },
        trail: { kind: "runs", items: ["failed", "failed", "ok"] } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "The task kb-board-page needed 3 worker runs before it passed. Should its brief or template change so the next one passes sooner?" } },
    { id: "stuck_task:you:review", kind: "stuck_task", question: "stuck", severity: "high", on: "you",
      sentence: "The task roadmap-docs-e2e has been in review for 2 days, waiting on you; a task usually spends about 3 hours in review.",
      evidence: ev({ tasks: ["roadmap-docs-e2e"], counts: { tasks: 1, longest: 172800, usual: 10800, status: "review" },
        trail: { kind: "wait", now: 172800, usual: 10800, on: "you" } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "What do you need from me to move roadmap-docs-e2e along?" } },
    { id: "stuck_request:requests", kind: "stuck_request", question: "stuck", severity: "high",
      sentence: "Request #31 (“Can Insights say what each squad cost this sprint?”) has waited 6 hours for the PM; the PM usually replies within 20 minutes.",
      evidence: ev({ requests: [31], counts: { requests: 1, longest: 21600, usual: 1200 },
        trail: { kind: "wait", now: 21600, usual: 1200, on: "pm" } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "Request #31 has waited 6 hours for a reply. Can you answer it first?" } },
    { id: "lead_stopped:qa", kind: "lead_stopped", question: "stuck", severity: "medium",
      sentence: "The qa squad's lead hit the turn cap 3 times in the last 3 sprints (Sprint 16 to Sprint 18).",
      evidence: ev({ squads: ["qa"], counts: { stops: 3, max_turns: 3, in_progress: 0 },
        trail: { kind: "stops", items: ["2026-11-18", "2026-11-23", "2026-11-27"] } }),
      action: { kind: "file_task", label: "File a task", title: "Find out why the qa squad's lead keeps stopping early" } },
    { id: "sprint_time:Sprint 18", kind: "sprint_time", question: "cost", severity: "medium",
      sentence: "Sprint 18 has used 31 hours of worker time so far, against about 9 hours in a usual sprint; design-pass-plan, squad-msg-board and roadmap-store took 12 hours of it.",
      evidence: ev({ tasks: ["design-pass-plan", "squad-msg-board", "roadmap-store"], sprints: ["Sprint 18"], counts: { value: 111600, usual: 32400, history: 15 },
        trail: { kind: "amount", now: 111600, usual: 32400, unit: "seconds" } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "Sprint 18 used 31 hours of worker time, against about 9 hours in a usual sprint. What made it cost more, and was it worth it?" } },
    { id: "squad_money:web:Sprint 17", kind: "squad_money", question: "cost", severity: "medium",
      sentence: "The web squad has used $14 in Sprint 17, against about $3.10 in its usual sprint.",
      evidence: ev({ squads: ["web"], tasks: ["board-pipeline", "inbox-triage-kb"], sprints: ["Sprint 17"], counts: { value: 14.2, usual: 3.1, history: 9 },
        trail: { kind: "amount", now: 14.2, usual: 3.1, unit: "usd" } }),
      action: { kind: "ask_pm", label: "Ask the PM", question: "The web squad used $14 in Sprint 17, against about $3.10 in its usual sprint. What made it cost more?" } }
  ];
  var richNotes = [{ question: "wrong", text: "3 QA bugs have no label, parent task or related task to group them by area." }];

  // ---------------------------------------------------------------- acted
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  var acted = today.map(clone);
  acted[0].followup = { kind: "task", slug: "lasting-fix-board-requests-hidden", status: "backlog", created: "2026-11-29" };
  acted[1].followup = { kind: "task", slug: "header-overflow-sweep", status: "done", created: "2026-11-24", done: "2026-11-28" };
  acted[2].followup = { kind: "request", id: 52, status: "waiting", created: "2026-11-29" };
  acted[3].followup = { kind: "request", id: 49, status: "answered", created: "2026-11-28", replied: "2026-11-28",
    reply: "Round 7 is holding: no masking bug in the last two QA passes, and the over-masking cases from Sprint 15 stay readable. I'd leave it and look again after the next QA pass." };

  function group(list) {
    var titles = { wrong: "What keeps going wrong", stuck: "Where the work gets stuck", cost: "What it cost" };
    var qs = [];
    ["wrong", "stuck", "cost"].forEach(function (q) {
      var mine = list.filter(function (f) { return f.question === q; });
      if (mine.length) qs.push({ id: q, title: titles[q], findings: mine });
    });
    return qs;
  }
  function payload(list, notes, win) {
    return { project: "servicepm", generated: "2026-11-29T00:35:42Z", window: win || WIN3, questions: group(list), findings: list, notes: notes || [] };
  }
  return {
    windows: WINS,
    states: {
      today: function (w) { return payload(today, todayNotes, WINS[w]); },
      rich: function (w) { return payload(rich, richNotes, WINS[w]); },
      none: function (w) { return payload([], [{ question: "stuck", text: "Too little history to say whether a request has waited too long: the PM has replied to fewer than 5." }], WINS[w] || WIN3); },
      acted: function (w) { return payload(acted, todayNotes, WINS[w]); }
    }
  };
})();
